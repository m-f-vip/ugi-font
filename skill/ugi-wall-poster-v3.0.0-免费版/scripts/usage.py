#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""额度：**只读服务端**，本地不再计数（v2）。

旧版的 zwcnt.pkl（六档矩阵 + 已用次数 + 30 天周期倒计时）整块删掉了。
新服务的额度和扣减全在服务端：免费次数 → 订阅次数 → API 次数，
按行计次，月度与日上限都由服务端判定并落库。

这里保留与旧版同名的函数，是为了让 server.py / render_cli / paid_entry / check_env
一行都不用改——它们照旧调 usage.status() / usage.record()，只是数字来自服务端。

一个关键取舍：**本地不做拦截**。
  能不能出图由服务端返回 403/429 决定，本地预判只会和真实额度打架
  （用户刚续费、刚换 key、多端同时调用时尤其明显）。
  所以 can_render() 恒返回 allowed=True，把服务端的错误文案原样透给用户。
"""
from __future__ import annotations

import re
import time
from datetime import date, datetime
from pathlib import Path

import ugi_api
from ugi_core import BUILTIN_KEY, load_config

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
ASSETS = SKILL_DIR / "assets"
DEFAULT_CONFIG_TAG_FILE = ""

CACHE_TTL = 30.0          # 额度快照缓存，避免一次生成里每张图都问一遍
_CACHE: dict = {"key": "", "ts": 0.0, "data": {}}

# 档位矩阵：只用于离线兜底展示产品名与字库规模；价格 / 套餐以 http://z-w.vip 服务端为准，本地不再存价格
TIER_MATRIX: dict[str, dict] = {
    "ugi-free":     {"name": "ugi-free",     "display_name": "UGI 免费卡",     "library": 20,   "price": 0,   "unit_price": 0.0,    "monthly_cap": 100,  "position": "注册免费卡"},
    "ugi-font2":    {"name": "ugi-font2",    "display_name": "UGI 双字体验版", "library": 2,    "price": 0,   "unit_price": 0.0,    "monthly_cap": 10,   "position": "免费体验"},
    "ugi-font":     {"name": "ugi-font",     "display_name": "UGI 字库 100",   "library": 100,  "price": 0,   "unit_price": 0.0,    "monthly_cap": 100,  "position": "服务端按字体数档"},
    "ugi-font500":  {"name": "ugi-font500",  "display_name": "UGI 字库 500",   "library": 500,  "price": 0,   "unit_price": 0.0,    "monthly_cap": 500,  "position": "服务端按字体数档"},
    "ugi-font900":  {"name": "ugi-font900",  "display_name": "UGI 字库 900",   "library": 900,  "price": 0,   "unit_price": 0.0,    "monthly_cap": 1000, "position": "服务端按字体数档"},
    "ugi-font1700": {"name": "ugi-font1700", "display_name": "UGI 字库 1700",  "library": 1700, "price": 0,   "unit_price": 0.0,    "monthly_cap": 3000, "position": "服务端按字体数档"},
    "ugi-font5k":   {"name": "ugi-font5k",   "display_name": "UGI 字库 5000",  "library": 5000, "price": 0,   "unit_price": 0.0,    "monthly_cap": 8000, "position": "服务端按字体数档"},
    "ux":           {"name": "ux",           "display_name": "UX 免费卡",      "library": 20,   "price": 0,   "unit_price": 0.0,    "monthly_cap": 100,  "position": "免费卡"},
    "ua":           {"name": "ua",           "display_name": "UA 包月档",      "library": 500,  "price": 0,   "unit_price": 0.0,    "monthly_cap": 2000, "position": "服务端包月档"},
    "ub":           {"name": "ub",           "display_name": "UB 包月档",      "library": 1000, "price": 0,   "unit_price": 0.0,    "monthly_cap": 10000, "position": "服务端包月档"},
    "uc":           {"name": "uc",           "display_name": "UC 包月档",      "library": 1700, "price": 0,   "unit_price": 0.0,    "monthly_cap": 20000, "position": "服务端包月档"},
    "api":          {"name": "api",          "display_name": "API 按次",       "library": 5000, "price": 0,   "unit_price": 0.0,   "monthly_cap": 0,     "position": "服务端按次档"},
}
DEFAULT_TAG = "ugi-free"


# --------------------------------------------------------------------- 兼容外壳

def init_store(force: bool = False) -> dict:
    """旧版建 pkl 的入口。现在不落任何本地状态文件，只保证 assets 目录在。"""
    ASSETS.mkdir(parents=True, exist_ok=True)
    return {}


def month_key() -> str:
    return date.today().strftime("%Y-%m")


def days_left_in_month() -> int:
    today = date.today()
    nxt = (today.replace(year=today.year + 1, month=1, day=1)
           if today.month == 12 else today.replace(month=today.month + 1, day=1))
    return max(0, (nxt - today).days)


def parse_cycle_marker(value) -> tuple[str, float | None]:
    """保留解析能力（服务端若下发周期头，界面上仍能显示）。"""
    if value is None:
        return "", None
    raw = str(value).strip()
    if not raw:
        return "", None
    ts: float | None = None
    if re.fullmatch(r"\d{10,13}", raw):
        v = int(raw)
        ts = v / 1000.0 if v > 10 ** 11 else float(v)
    else:
        try:
            ts = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
        except ValueError:
            m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", raw)
            if m:
                try:
                    ts = datetime(int(m[1]), int(m[2]), int(m[3])).timestamp()
                except ValueError:
                    ts = None
    return raw, ts


# --------------------------------------------------------------------- 档位识别

def _count_fonts_in(raw: dict) -> int:
    """数 mtag 清单里的真实字体数（定档依据），按 id 去重。"""
    if not raw:
        return 0
    ids: set[str] = set()
    for body in raw.values():
        if isinstance(body, dict):
            real = body.get("id")
            if real:
                ids.add(str(real).strip().lower())
    if ids:
        return len(ids)
    pat = re.compile(r"_\d{2,4}[a-z]?$", re.I)
    n = sum(1 for k in raw if pat.search(str(k)) or str(k).lower().startswith("zw."))
    return n or len(raw)


def mtag_font_count(cfg: dict | None = None) -> int:
    """当前白名单里的字体数：优先数服务端下发的 whitelist_usr.json。"""
    try:
        import identity
        wl = identity.load_whitelist()
        if wl:
            return len(wl)
    except Exception:  # noqa: BLE001
        pass
    cfg = cfg or {}
    path = str(cfg.get("tag_file") or DEFAULT_CONFIG_TAG_FILE)
    try:
        from ugi_core import load_mtag_raw, resolve_tagfile
        return _count_fonts_in(load_mtag_raw(resolve_tagfile(path)))
    except Exception:  # noqa: BLE001
        return 0


_TIER_BY_COUNT = [
    ("ugi-font5k", 5000), ("ugi-font1700", 1700), ("ugi-font900", 900),
    ("ugi-font500", 500), ("ugi-font", 100), ("ugi-font2", 2), ("ugi-free", 20),
]


def _tier_for_count(n: int) -> str:
    return min(_TIER_BY_COUNT, key=lambda x: (abs(x[1] - n), -x[1]))[0]


_DETECT_CACHE: dict = {}


def detect_product(cfg: dict | None = None) -> dict:
    """按「当前白名单套数」判断在用哪一档，返回 SKU / 名称 / 规模（价格以服务端为准）。"""
    cfg = cfg or {}
    n = mtag_font_count(cfg)
    ident = (cfg.get("identity") or {})
    level = str(ident.get("level") or "").strip().lower()
    sku, source = "", "none"
    if level in TIER_MATRIX:
        sku, source = level, "identity"
    elif n > 0:
        sku, source = _tier_for_count(n), "whitelist"
    if not sku:
        sku, source = resolve_tag(cfg.get("product_tag")), "config"
    t = dict(TIER_MATRIX.get(sku) or TIER_MATRIX[DEFAULT_TAG])
    t.update({"sku": sku, "fonts": n, "font_count": n, "source": source,
              "product_name": ident.get("product") or t["display_name"]})
    return t


def infer_tier(cfg: dict | None = None) -> str:
    return detect_product(cfg)["sku"]


def resolve_tag(tag: str | None = None) -> str:
    raw = str(tag or "").strip().lower()
    if raw in TIER_MATRIX:
        return raw
    aliases = {"pro": "ugi-font", "free": "ugi-free", "buddy": "ugi-free",
               "ugi-buddy": "ugi-free"}
    return aliases.get(raw, DEFAULT_TAG)


def get_tier(tag: str | None = None) -> dict:
    return dict(TIER_MATRIX.get(resolve_tag(tag)) or TIER_MATRIX[DEFAULT_TAG])


def default_tag_from_config(cfg: dict | None = None) -> str:
    return detect_product(cfg)["sku"]


# --------------------------------------------------------------------- 服务端额度

def _effective_key(cfg: dict | None) -> str:
    cfg = load_config() if cfg is None else cfg
    try:
        import identity
        k = identity.key_of(cfg)
    except Exception:  # noqa: BLE001
        k = str((cfg.get("api") or {}).get("ugi_key") or "")
    return str(k or "").strip()


def invalidate_cache() -> None:
    """作废额度快照（换 Key 后必须调用，否则界面还在显示上一个账号的数字）。"""
    _CACHE.update({"key": "", "ts": 0.0, "data": {}})


def refresh(cfg: dict | None = None, force: bool = False) -> dict:
    """拿一次服务端额度并缓存 30 秒；失败返回空 dict（由 status 兜底）。"""
    key = _effective_key(cfg)
    now = time.time()
    if (not force and _CACHE["data"] and _CACHE["key"] == key
            and now - _CACHE["ts"] < CACHE_TTL):
        return dict(_CACHE["data"])
    # 空 Key 是合法状态：服务端按 UX 免费卡匿名试用，同样能查额度
    try:
        data = ugi_api.quota(cfg, key=key)
    except ugi_api.ApiError:
        return {}
    _CACHE.update({"key": key, "ts": now, "data": data})
    return dict(data)


def _registered_at(cfg: dict) -> float:
    """注册时刻：优先身份套装领取时间，其次是白名单首次同步时间。

    免费版的 30 天免费期从「注册」开始算，不是从首次出图、也不是自然月。
    """
    ident = cfg.get("identity") or {}
    try:
        ts = float(ident.get("fetched_at") or 0)
    except (TypeError, ValueError):
        ts = 0.0
    if ts:
        return ts
    try:
        return float((cfg.get("white_list") or {}).get("synced_at") or 0)
    except (TypeError, ValueError):
        return 0.0


def _offline_status(sku: str, tier: dict, err: str = "") -> dict:
    cap = int(tier.get("monthly_cap") or 0)
    return {
        "tag": sku,
        "tier": {"name": tier["name"], "display_name": tier["display_name"],
                 "library": int(tier.get("library") or 0), "price": tier.get("price", 0),
                 "unit_price": tier.get("unit_price", 0), "monthly_cap": cap,
                 "position": tier.get("position", "")},
        "month": month_key(), "used": 0, "cap": cap, "hard_cap": cap,
        "remaining": cap, "buffer_left": cap,
        "days_left": days_left_in_month(), "days_left_source": "offline",
        "period_start": None, "period_end": None, "period_days": days_left_in_month(),
        "first_ts": None, "last_active": None, "rolled": "",
        "cycle_id": "", "cycle_end": None, "cycle_expired": False, "cycle_seq": 0,
        "cycle_anchor": None, "reactivated_at": None, "cycle_source": "server",
        "over_limit": False, "near_limit": False, "level": "offline",
        "message": (err or "离线：额度以服务端为准，出图时由服务端判定"),
        "ok": True, "offline": True,
    }


def status(tag: str | None = None, allow_network: bool = True) -> dict:
    """额度快照（键名与旧版完全一致，界面/文档无需改动）。

    ``allow_network=False`` 时只用 30 秒缓存，绝不发请求——
    /api/render、/api/stop 这类热路径必须走这条，否则一次额度查询
    就能把「结束任务」的响应拖成十几秒，按钮看起来像卡死。
    """
    cfg = load_config()
    sku = resolve_tag(tag or default_tag_from_config(cfg))
    tier = dict(TIER_MATRIX.get(sku) or TIER_MATRIX[DEFAULT_TAG])
    data = refresh(cfg) if allow_network else dict(_CACHE.get("data") or {})

    if not data:
        return _offline_status(sku, tier)

    is_api = bool(data.get("api_mode"))
    cap = int(data.get("monthly_limit") or tier.get("monthly_cap") or 0)
    used = int(data.get("monthly_used") or 0)
    remaining = int(data.get("monthly_remaining") or max(0, cap - used))
    daily_limit = int(data.get("daily_limit") or 0)
    daily_used = int(data.get("daily_used") or 0)
    expire = int(data.get("sub_expire") or 0)
    now = time.time()

    reg = _registered_at(cfg)
    if is_api:
        # 按次计费没有订阅到期日，也没有 30 天免费期；不要拿注册日倒计时。
        _days_left = 0
        _days_src, _p_days = "api", 0
        _p_start, _p_end = None, None
    elif expire and expire > now:
        _days_left = max(1, int((expire - now) // 86400) + 1)
        _days_src, _p_days = "cycle", 30
        _p_start, _p_end = int(expire - 30 * 86400), expire
    elif reg:
        _days_left = max(0, 30 - int(max(0.0, now - reg) // 86400))
        _days_src, _p_days = "register", 30
        _p_start, _p_end = int(reg), int(reg + 30 * 86400)
    else:
        _days_left = days_left_in_month()
        _days_src, _p_days = "server", _days_left
        _p_start, _p_end = None, None

    warn = str(data.get("monthly_warning") or data.get("daily_warning") or "")
    if data.get("status") == "banned":
        level, msg = "blocked", "账号已被封禁，请联系服务端管理员"
    elif daily_limit and daily_used >= daily_limit:
        level, msg = "blocked", f"今日调用已达上限（{daily_used}/{daily_limit}），明日 0 点重置"
    elif cap and remaining <= 0:
        level, msg = "over", "本月额度已用尽，请到 z-w.vip 按字体数目 / 包月开通或改用其他 Key"
    elif warn:
        level, msg = "near", warn
    else:
        level, msg = "ok", ""

    return {
        "tag": sku,
        "tier": {"name": tier["name"], "display_name": data.get("product") or tier["display_name"],
                 "library": int(data.get("white_list_count") or tier.get("library") or 0),
                 "price": tier.get("price", 0),
                 "unit_price": tier.get("unit_price", 0), "monthly_cap": cap,
                 "position": tier.get("position", "")},
        "month": month_key(),
        "used": used, "cap": cap, "hard_cap": cap,
        "remaining": remaining, "buffer_left": remaining,
        # 剩余时间口径：
        #   有订阅到期日 → 按到期日倒计时，分母固定 30 天
        #   免费版        → 从注册日（领取套装那天）起算 30 天
        #   都没有        → 退回「本月剩余天数」
        "days_left": _days_left,
        "days_left_source": _days_src,
        "period_start": _p_start,
        "period_end": _p_end,
        "period_days": _p_days,
        "first_ts": None, "last_active": None, "rolled": "",
        "cycle_id": str(data.get("sub_expire") or ""),
        "cycle_end": expire or None,
        "cycle_expired": bool(expire) and expire <= now,
        "cycle_seq": 0, "cycle_anchor": None, "reactivated_at": None,
        "cycle_source": "server",
        "over_limit": level in ("over", "blocked"),
        "near_limit": level == "near",
        "level": level, "message": msg, "ok": True,
        # 服务端独有、界面可以直接用的字段
        "free_quota": int(data.get("free_quota") or 0),
        "count_quota": int(data.get("count_quota") or 0),
        "daily_limit": daily_limit, "daily_used": daily_used,
        "daily_remaining": max(0, daily_limit - daily_used) if daily_limit else None,
        "sub_active": bool(data.get("sub_active")),
        "api_mode": bool(data.get("api_mode")),
        "username": data.get("username") or "",
        "white_list_count": int(data.get("white_list_count") or 0),
        "server_status": data.get("status") or "active",
        "offline": False,
    }


def can_render(tag: str | None = None, allow_network: bool = True) -> dict:
    """恒放行：能不能出图由服务端判定，本地预判只会与真实额度打架。"""
    s = status(tag, allow_network=allow_network)
    return {"allowed": True, "status": s, "message": s.get("message", "")}


def record(tag: str | None = None, count: int = 1) -> dict:
    """服务端已按次扣减，本地只刷新一次快照，不做任何累加。"""
    return status(tag)


def reset(tag: str | None = None, hard: bool = False) -> dict:
    """额度清零属于服务端运维动作，技能侧不再持有可清的本地计数。"""
    return dict(status(tag), ok=False, reason="server_managed",
                message="额度由服务端管理，本地无计数可重置")


def sync_cycle(tag: str | None = None, marker=None, source: str = "server",
               force: bool = False) -> dict:
    """兼容旧调用：周期标识已由服务端维护，这里只回一句「无需同步」。"""
    mid, end = parse_cycle_marker(marker)
    s = status(tag)
    return {"ok": True, "changed": False, "reason": "server_managed",
            "tag": s["tag"], "cycle_id": mid or s.get("cycle_id", ""),
            "cycle_end": end or s.get("cycle_end"), "seq": 0, "status": s}


def reactivate(tag: str | None = None, marker=None, source: str = "local") -> dict:
    return dict(sync_cycle(tag, marker, source, force=True), reason="server_managed")


def detect_at(path: str) -> dict:
    """按指定 mtag 清单 / 目录定档：直接数文件里的字体，不读当前白名单。

    ``--detect <path>`` 与 ``--scan`` 用。当前白名单可能是别的 Key 拉下来的，
    用它定档会把「指定清单」误判成在用档次，所以这里绕开白名单直接数。
    """
    try:
        from ugi_core import load_mtag_raw, resolve_tagfile
        n = _count_fonts_in(load_mtag_raw(resolve_tagfile(path)))
    except Exception:  # noqa: BLE001
        n = 0
    sku = _tier_for_count(n) if n else resolve_tag(None)
    t = dict(TIER_MATRIX.get(sku) or TIER_MATRIX[DEFAULT_TAG])
    t.update({"sku": sku, "fonts": n, "font_count": n, "source": "path",
              "product_name": t["display_name"], "tag_file": str(path)})
    return t


def scan_dir(directory: str) -> list[dict]:
    """扫描目录下每个子目录/清单文件逐一定档（六档一次列全）。

    相对路径按 skill 根目录解析，与 ``resolve_tagfile`` 口径一致。
    """
    base = Path(directory)
    if not base.is_absolute():
        base = SKILL_DIR / base
    out: list[dict] = []
    if not base.is_dir():
        return out
    for child in sorted(base.iterdir(), key=lambda p: p.name):
        if child.is_dir() or child.suffix.lower() in (".zip", ".dat", ".pkl", ".json"):
            out.append(detect_at(str(child)))
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json

    ap = argparse.ArgumentParser(description="查看当前档位与服务端额度")
    ap.add_argument("--status", action="store_true", help="打印额度快照（默认行为）")
    ap.add_argument("--detect", nargs="?", const="", default=None, metavar="PATH",
                    help="打印档位识别结果；可跟一个 mtag 清单/目录路径（省略则用当前配置）")
    ap.add_argument("--scan", default=None, metavar="DIR",
                    help="扫描目录下各档 mtag 清单，一次列全落档结果")
    args = ap.parse_args(argv)
    if args.scan is not None:
        print(json.dumps(scan_dir(args.scan), ensure_ascii=False, indent=2))
        return 0
    if args.detect is not None:
        out = detect_at(args.detect) if args.detect else detect_product(load_config())
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps(status(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
