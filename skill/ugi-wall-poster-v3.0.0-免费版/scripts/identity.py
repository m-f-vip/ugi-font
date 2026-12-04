#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""身份与白名单（v2）。

两件事，一次说清：

1) **身份套装**：本地没有内置 id + key 时，启动自动调隐含 API ``/newid``
   领一套免费版测试账号（用户名 + 密码 + Key），写回 config.json 的
   ``identity`` 字段；有内置的就直接用，不联网。
   用户手动填了 ``identity.key`` 就视为「自己的 Key」，优先于内置。

2) **白名单**：默认用随包 ``assets/whitelist_usr.json``（免费版 = API 按次，
   全字库约 4700 套）。
   一旦有 Key，就从服务端拉这个 Key 对应的白名单覆盖本地文件——
   这样同一个人换套餐，不需要重装 skill，白名单跟着 Key 走。

两件事都以「不阻断启动」为前提：网络不通、服务端挂了、Key 失效，
都只是记一条 warning 然后继续用本地已有的东西。
"""
from __future__ import annotations

import json
import re
import secrets
import string
import time
import urllib.parse
from pathlib import Path

import ugi_api
from ugi_core import ASSETS_DIR, load_config, save_config, whitelist_path

WHITELIST_FILE = ASSETS_DIR / "whitelist_usr.json"
WHITELIST_DIR = ASSETS_DIR / "whitelist"
# 本地账号库：云端不支持 @command:newid 时，本地兜底生成的新人身份记在这里
NEWBIE_FILE = ASSETS_DIR / "newbie_users.json"
IDENTITY_FIELDS = ("id", "uid", "username", "password", "key", "product",
                   "level", "free_quota", "base_url", "source", "fetched_at")
SYNC_TTL = 6 * 3600          # 白名单 6 小时内不重复下载

# 套餐档位 → 随包白名单文件（服务端不通时的本地兜底）
LEVEL_FILES = {
    "api": "whitelist_api.json",   # API 按次（全字库 ~4700 套，服务端按次 Key）
    "ux": "whitelist_ux.json",     # UX 免费卡（默认，无 Key 时用，~26 套）
    "ua": "whitelist_ua.json",     # 个人
    "ub": "whitelist_ub.json",     # 企业
    "uc": "whitelist_uc.json",     # 旗舰
}
LEVEL_NAMES = {
    "ux": "UX 免费卡", "ua": "UA 月卡", "ub": "UB 月卡",
    "uc": "UC 旗舰版", "api": "API 按次",
}
_LEVEL_BY_PRODUCT = {
    "ux": "UX 免费卡", "ua": "UA 月卡", "ub": "UB 月卡",
    "uc": "UC 旗舰版", "api": "API 按次",
}


# --------------------------------------------------------------------- 身份

def get_identity(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    ident = dict(cfg.get("identity") or {})
    out = {k: ident.get(k, "") for k in IDENTITY_FIELDS}
    out["has_key"] = bool(str(out.get("key") or "").strip())
    return out


def save_identity(ident: dict, cfg: dict | None = None) -> dict:
    """把新身份写进 config.json（只覆盖 identity 段，其它字段原样保留）。"""
    cfg = load_config() if cfg is None else cfg
    clean = {k: ident.get(k, "") for k in IDENTITY_FIELDS}
    cfg["identity"] = clean
    # Key 同时写进 api.ugi_key，渲染通道直接可用，不用两处维护
    if clean.get("key"):
        cfg.setdefault("api", {})["ugi_key"] = clean["key"]
    save_config(cfg)
    return clean


def ensure(cfg: dict | None = None, force: bool = False, remark: str = "UGI Skill",
           auto_claim: bool = True) -> dict:
    """保证有一份可用身份。返回值里 ``ok=False`` 表示没拿到，但调用方可以继续离线跑。

    判定顺序：
      1. config.json 的 identity.key 有值 → 直接用（用户自己填的 Key 或上次领的）
      2. auto_claim=False（启动自动流程）且本地没有用户自己的 Key → 不去 /newid 领免费卡，
         直接进入「免费卡预览」态（无 key、显示 26、禁止生成）；只有用户显式点「生成新人 id」才领。
      3. 否则调 /newid 领一套并落盘（force / 后台按钮走这里）
    """
    cfg = load_config() if cfg is None else cfg
    ident = get_identity(cfg)
    if ident.get("has_key") and not force:
        return dict(ident, ok=True, action="reuse")
    if not auto_claim and not force and not ident.get("has_key"):
        return dict(ident, ok=False, action="preview",
                    error="未领取 Key：当前为免费卡预览（26 套，仅浏览，不能生成）。")

    try:
        bundle = ugi_api.newid(cfg, remark=remark)
    except ugi_api.ApiError as exc:
        return dict(ident, ok=False, action="failed", error=exc.msg)

    saved = save_identity({
        "id": bundle.get("id") or "",
        "uid": bundle.get("uid") or "",
        "username": bundle.get("username") or "",
        "password": bundle.get("password") or "",
        "key": bundle.get("key") or "",
        "product": bundle.get("product") or "",
        "level": bundle.get("level") or "",
        "free_quota": bundle.get("free_quota") or 0,
        "base_url": bundle.get("base_url") or "",
        "source": "newid",
        "fetched_at": int(time.time()),
    }, cfg)
    return dict(saved, ok=True, action="created",
                api_list=bundle.get("api_list") or [],
                api_base=bundle.get("api_base") or "")


def key_of(cfg: dict | None = None) -> str:
    """当前实际使用的 Key。与 ``ugi_core.effective_key`` 完全一致，
    保证「界面/白名单/额度」和「出图/闸门」用的是同一把 Key，不再出现
    「界面显示有效 Key、出图却 403 可用 0 套」的错位。
    """
    cfg = cfg or load_config()
    from ugi_core import effective_key
    return effective_key(cfg)


# --------------------------------------------------------------------- 白名单

def load_whitelist(path: Path | None = None) -> list[str]:
    p = Path(path or WHITELIST_FILE)
    try:
        raw = p.read_text(encoding="utf-8-sig")
    except OSError:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    items = []
    if isinstance(data, dict):
        for k in ("mtag_list", "mtags", "list"):
            if isinstance(data.get(k), list):
                items = data[k]
                break
    elif isinstance(data, list):
        items = data
    else:
        items = [ln.strip().strip('",') for ln in raw.splitlines()
                 if ln.strip() and not ln.strip().startswith(("#", "//"))]
    out: list[str] = []
    for it in items:
        v = str(it).strip().lower()
        if v and v not in out:
            out.append(v)
    return out


def save_whitelist(items: list[str], meta: dict | None = None, path: Path | None = None) -> Path:
    """原子写白名单文件，并**保留原文件的 JSON 结构**。

    为什么先读原文件：``assets/whitelist_usr.json`` 是别人也会读的文件
    （随包的分档白名单也是同一个结构）。直接重写会把原文件里额外带的
    字段冲掉，别的工具一读就坏。所以先读旧结构，只更新该更新的字段，
    再 .tmp → replace 原子替换——写一半被断电也不会留下半截 JSON。
    """
    p = Path(path or WHITELIST_FILE)
    p.parent.mkdir(parents=True, exist_ok=True)
    old: dict = {}
    try:
        loaded = json.loads(p.read_text(encoding="utf-8-sig"))
        if isinstance(loaded, dict):
            old = loaded
    except (OSError, ValueError):
        old = {}
    payload = dict(old)          # 原有字段（含额外字段）全部保留
    payload["name"] = (meta or {}).get("name") or old.get("name") or "当前 Key 白名单"
    payload["mtag_list"] = list(items)
    payload["remark"] = (meta or {}).get("remark") or old.get("remark") or f"{len(items)} 套字体 · 由服务端下发"
    payload["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return p


# --------------------------------------------------------------------- 档位识别

def level_from_text(value: str) -> str:
    """从任意文本（level 字段 / 套餐名）认出档位代码。

    服务端给 ``level`` 时直接用；只给套餐名（如「UC 旗舰版」）时按名字认。
    """
    s = str(value or "").strip().lower()
    if not s:
        return ""
    if s in LEVEL_FILES:
        return s
    for code, name in _LEVEL_BY_PRODUCT.items():
        if s == name.lower() or s.startswith(code):
            return code
    for code, name in _LEVEL_BY_PRODUCT.items():
        if name.lower() in s or code in s:
            return code
    return ""


def level_from_payload(payload: dict | None) -> str:
    """从服务端返回体里认档位：``level`` 优先，其次 ``product``。"""
    if not isinstance(payload, dict):
        return ""
    for k in ("level", "product", "product_name", "tier", "sku"):
        v = level_from_text(payload.get(k) or "")
        if v:
            return v
    return ""


def tags_from_payload(payload: dict | None) -> list[str]:
    """从服务端返回体里掏 mtag 白名单（各种外壳都认）。"""
    if not isinstance(payload, dict):
        return []
    inner = payload.get("data")
    if isinstance(inner, dict):
        payload = inner
    for k in ("mtags", "mtag_list", "list", "items", "whitelist", "fonts"):
        v = payload.get(k)
        if isinstance(v, list):
            return ugi_api._tags_from({k: v})
    return ugi_api._tags_from(payload)


def detect_level(cfg: dict | None, key: str = "") -> str:
    """本地判断一个 Key 属于哪一档（服务端不通时的兜底）。

    判据从强到弱：
      1. 这个 Key 就是当前身份里的那个 Key → 用 config.json 里记的 level
      2. 无 Key / 内置免费前缀（``ufree-`` 等）/ 未识别的 Key → **UX 免费卡**（26 套预览），
         与服务端 ``_anonymous_context``（tag='ux'）口径一致；错误 / 无效 Key 也走这里，
         本地无法确认其授权时宁可显示免费卡，也不要显示一大片出不了图的字体。
      3. 已确认过的付费档位（记录在 identity.level）按记录返回（如 api / uc …）。
    """
    cfg = cfg or load_config()
    k = str(key or "").strip()
    ident = dict(cfg.get("identity") or {})
    state = dict(cfg.get("white_list") or {})
    known = {str(ident.get("key") or "").strip(), str(state.get("key") or "").strip()}
    if k and k in known:
        lv = level_from_text(ident.get("level") or "")
        if lv:
            return lv
    if not k or k.lower().startswith(("ufree-", "ugfree-", "free-", "trial-")):
        return "ux"          # 免费卡（默认），与服务端无 Key 一致
    return "ux"              # 未识别 / 错误 Key：本地按免费卡预览，需有效 Key 才展开


def local_whitelist_for_level(level: str) -> list[str]:
    """读随包的分档白名单（免费 ux / 个人 ua / 企业 ub / 旗舰 uc / api）。

    默认档（空）与免费档（``ux``）统一取 **UX 免费卡清单** ``whitelist_ux.json``（约 26 套），
    与服务端「无 Key = UX 免费卡」口径一致；只有明确是 API 按次 / 更高档位时才用对应清单。
    """
    lv = str(level or "").lower()
    if lv == "":
        lv = "ux"
    name = LEVEL_FILES.get(lv)
    if not name:
        return []
    p = whitelist_path(name)
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    items = data.get("mtag_list") if isinstance(data, dict) else data
    out: list[str] = []
    for it in (items or []):
        v = str(it).strip().lower()
        if v and v not in out:
            out.append(v)
    return out


def local_whitelist_for_key(cfg: dict | None, key: str, reason: str = "") -> dict:
    """云端不可用时的本地兜底：按档位取随包白名单。

    返回**扁平**结构（与云端返回体同形），方便上层直接透传。
    """
    level = detect_level(cfg, key)
    tags = local_whitelist_for_level(level)
    masked = ""
    try:
        import ugi_commands
        masked = ugi_commands.mask_key(key)
    except Exception:  # noqa: BLE001
        masked = ""
    return {
        "key_mask": masked,
        "level": level,
        "product": LEVEL_NAMES.get(level, level),
        "count": len(tags),
        "mtag_list": tags,
        "source": "local",
        "reason": reason,
    }


# --------------------------------------------------------------------- 新人账号（本地兜底）

def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def _write_json_atomic(path: Path, payload) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    return path


def _random_password(length: int = 12) -> str:
    """随机但**可读**的密码：大小写 + 数字，每类至少一个，其余随机。

    为什么不用纯随机串：这套账号是要给人手工抄到别的系统里登录的，
    ``x9#Kq`` 这种读起来费劲，纯 ``a-z0-9`` 又太弱。
    """
    length = max(8, int(length))
    lower = string.ascii_lowercase
    upper = string.ascii_uppercase
    digits = string.digits
    base = [secrets.choice(lower), secrets.choice(upper), secrets.choice(digits)]
    pool = lower + upper + digits
    base += [secrets.choice(pool) for _ in range(length - len(base))]
    secrets.SystemRandom().shuffle(base)
    return "".join(base)


def local_newid_bundle(cfg: dict | None = None, reason: str = "") -> dict:
    """本地兜底的新人 id 套装。

    云端没有 ``@command:newid``（或网络不通）时，本地生成一套可用身份：
      * 用户名 ``newbie_xxxx``，密码随机可读；
      * 免费版 Key（``ufree-`` 前缀，与云端免费卡同形）；
      * 授权范围取随包的 **API 按次白名单**（``assets/whitelist/whitelist_api.json``，
        全字库 ~4700 套）——免费版出厂就是全字库、按次计费。

    **已知限制**：这套 Key 只在本机有意义——云端没有对应的账号记录，
    拿它去调云端渲染仍会被服务端拒绝。要真正出图，还得用服务端发的真 Key。
    """
    cfg = cfg or load_config()
    username = "newbie_" + secrets.token_hex(3)
    password = _random_password()
    key = "ufree-" + secrets.token_hex(20)
    tags = local_whitelist_for_level("api")

    users = _read_json(NEWBIE_FILE, {})
    if not isinstance(users, dict):
        users = {}
    users[username] = {
        "username": username,
        "password": password,
        "key": key,
        "level": "api",
        "product": LEVEL_NAMES["api"],
        "whitelist_file": LEVEL_FILES["api"],
        "whitelist_count": len(tags),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "local",
    }
    _write_json_atomic(NEWBIE_FILE, users)

    masked = ""
    try:
        import ugi_commands
        masked = ugi_commands.mask_key(key)
    except Exception:  # noqa: BLE001
        masked = key[:6] + "…" + key[-4:]
    return {
        "id": "", "uid": "",
        "username": username, "password": password, "key": key,
        "level": "api", "product": LEVEL_NAMES["api"],
        "free_quota": 0,
        "source": "local",
        "key_mask": masked,
        "whitelist_count": len(tags),
        "reason": reason,
    }


# --------------------------------------------------------------------- 白名单下载

def download_whitelist(cfg: dict | None = None, key: str = "",
                       force: bool = False) -> dict:
    """按 Key 下载白名单并**原子更新** ``assets/whitelist_usr.json``。

    下载来源：云端 ``<base>@command:whitekey?k=<key>``（命令形式），
    云端原生 ``/whitekey?key=`` 次之；两者都不通时，按本地分档清单
    （``assets/whitelist/whitelist_{档}.json``）复制一份。

    档位优先用服务端返回的 ``level`` / ``product``；服务端没有才按本地
    记录（当前身份 / Key 前缀）判断。
    """
    cfg = load_config() if cfg is None else cfg
    k = str(key or "").strip()

    def _via(kk: str):
        """直接问服务端根路径 /whitekey 拿该 key 的**权威**授权（返回体含 mtags + level）。
        服务端 0 授权就返回 []，不用本地分档伪装。"""
        import ugi_api
        api = (cfg.get("api") or {})
        insecure = bool(api.get("ugi_insecure") or False)
        root = ugi_api.clean_base(str(api.get("base_url") or "")) or ugi_api.active_base(cfg)
        q = urllib.parse.urlencode({"key": kk}) if kk else ""
        url = f"{root}/whitekey" + (("?" + q) if q else "")
        try:
            raw = ugi_api.get_json(url, key=kk, timeout=12, insecure=insecure)
        except Exception:  # noqa: BLE001 - 网络/接口失败由上层兜底
            return [], ""
        if isinstance(raw, dict):
            data = raw.get("data") if isinstance(raw.get("data"), dict) else raw
        else:
            data = {}
        tags = tags_from_payload(raw)
        lvl = str((data or {}).get("level") or "")
        return tags, lvl

    tags: list[str] = []
    level = ""
    source = "local"
    error = ""
    try:
        tags, level = _via(k)
        if tags:
            source = "cloud"
        else:
            error = "服务端该 Key 无授权字体"
    except Exception as exc:  # noqa: BLE001 - 下载失败不该阻断启动
        error = f"白名单下载失败：{exc}"

    # 该 Key 在服务端 0 授权 / 无返回 → 下载「免费版(UX) 白名单」到本地（匿名 /whitekey 返 26）。
    if not tags:
        try:
            f_tags, f_level = _via("")
            if f_tags:
                tags, level, source = f_tags, (f_level or "ux"), "free"
                error = ""
        except Exception:  # noqa: BLE001
            pass

    # 仍取不到（离线）→ 随包分档清单兜底。
    if not tags:
        level = level or detect_level(cfg, k)
        tags = local_whitelist_for_level(level)
        source = "local"

    if not tags:
        return {"ok": False, "count": len(load_whitelist()), "source": "local",
                "level": level, "error": error or "没有可用的白名单来源"}

    p = save_whitelist(tags, {"name": "当前 Key 白名单",
                              "remark": f"{len(tags)} 套字体 · 档位 {level or 'api'}"})
    cfg["white_list"] = {"key": k, "count": len(tags), "synced_at": time.time(),
                         "file": str(p), "source": source, "level": level}
    save_config(cfg)
    return {"ok": True, "count": len(tags), "source": source, "level": level,
            "file": str(p)}


def sync_whitelist(cfg: dict | None = None, force: bool = False) -> dict:
    """用当前 Key 拉服务端白名单并覆盖本地文件。

    没有 Key、或服务端取不到时保持本地文件不动（返回 ok=False + error），
    这样离线 / 免费体验场景依然可用随包的免费档清单。
    """
    cfg = load_config() if cfg is None else cfg
    key = key_of(cfg)   # 空 Key 也照样去拉：服务端会按匿名免费卡返回 UX 白名单

    state = cfg.get("white_list") or {}
    if not WHITELIST_FILE.is_file():
        force = True          # 客户端没有白名单文件：无论如何先拉一份
    # 无 Key / 本地新人（ufree-）是 UX 免费卡：服务端按匿名返回 20/26 套免费白名单，
    # 与随包的全字库 4714 不同。这类身份**每次启动都强制重下**，
    # 否则 state.key=="" 会命中缓存、永远停留在过期的 4714（新人显示 bug 的根因）。
    newcomer = (not key) or str(key).lower().startswith("ufree-")
    if newcomer:
        force = True
    if (not force and state.get("key") == key
            and time.time() - float(state.get("synced_at") or 0) < SYNC_TTL):
        return {"ok": True, "count": int(state.get("count") or len(load_whitelist())),
                "source": "cache", "synced_at": state.get("synced_at")}

    # 白名单：优先从服务端下载（@command:whitekey → /whitekey → 本地分档），
    # 无论哪条路成功都要落盘，这样字库池与界面看到的都是同一份。
    res = download_whitelist(cfg, key=key, force=force)
    if not res.get("ok"):
        return {"ok": False, "count": len(load_whitelist()), "source": "local",
                "error": res.get("error") or "白名单下载失败"}
    return {"ok": True, "count": res.get("count"), "source": res.get("source"),
            "level": res.get("level", ""), "file": res.get("file", "")}


def apply_key(cfg: dict | None = None, key: str | None = None) -> dict:
    """改 Key 后把所有依赖它的东西一次性对齐。

    「相关部分」清单（少一样就会出现界面与出图不一致）：
      1. api.ugi_key / identity.key        当前 Key
      2. identity.username / product / free_quota   账号信息（来自 /api/quota）
      3. 额度缓存                          作废，避免还显示上一个账号的次数
      4. assets/whitelist_usr.json         按新 Key 重下
      5. 字库池 + work_fonts               重建，并把选不中的字体换成可用的
    """
    cfg = load_config() if cfg is None else cfg
    steps: list[dict] = []
    if key is not None:
        k = str(key).strip()
        cfg.setdefault("api", {})["ugi_key"] = k
        ident = cfg.setdefault("identity", {})
        ident["key"] = k
        ident["source"] = "manual" if k else ""
        save_config(cfg)
        steps.append({"name": "写入 Key", "ok": True, "detail": (k[-6:] or "空")})

    k = key_of(cfg)

    # 2) 账号信息（顺带把档位 level 记下来：本地兜底定档要用）
    if k:
        try:
            q = ugi_api.quota(cfg, key=k)
            cur = dict(cfg.get("identity") or {})
            lv = level_from_text(q.get("level") or "") or level_from_text(q.get("product") or "")
            cur.update({"key": k,
                        "username": q.get("username") or cur.get("username") or "",
                        "product": q.get("product") or "",
                        "level": lv or cur.get("level") or "",
                        "free_quota": q.get("free_quota") or 0})
            save_identity(cur, cfg)
            steps.append({"name": "账号信息", "ok": True,
                          "detail": f"{q.get('username')} · {q.get('product')}"})
        except ugi_api.ApiError as exc:
            steps.append({"name": "账号信息", "ok": False, "detail": exc.msg})
    else:
        steps.append({"name": "账号信息", "ok": True, "detail": "匿名（无 Key）"})

    # 3) 额度缓存
    try:
        import usage as _usage
        _usage.invalidate_cache()
        steps.append({"name": "额度缓存", "ok": True, "detail": "已作废"})
    except Exception as exc:  # noqa: BLE001
        steps.append({"name": "额度缓存", "ok": False, "detail": str(exc)[:80]})

    # 4) 白名单
    wl = sync_whitelist(load_config(), force=True)
    steps.append({"name": "白名单", "ok": bool(wl.get("ok")),
                  "detail": f"{wl.get('count')} 套（{wl.get('source')}）"
                            if wl.get("ok") else str(wl.get("error"))})
    return {"ok": all(s["ok"] for s in steps), "key_tail": k[-6:],
            "steps": steps, "whitelist": wl}


def clear_key(cfg: dict | None = None, reissue: bool = True) -> dict:
    """清空当前 Key，并把依赖它的东西一起复位。

    「删 Key」不是只删一个字符串：identity.key、api.ugi_key、白名单缓存、
    字库池都要跟着变，否则界面显示一套、出图用另一套。
    清完若 reissue=True 且本地没有可用身份，就按「新人套装」逻辑重新领一套。
    """
    cfg = load_config() if cfg is None else cfg
    api = cfg.setdefault("api", {})
    api["ugi_key"] = ""
    ident = cfg.setdefault("identity", {})
    for k in ("key", "id", "uid", "username", "password", "product", "level",
              "free_quota", "source", "fetched_at", "base_url"):
        ident[k] = "" if k not in ("fetched_at", "free_quota") else 0
    cfg["white_list"] = {"key": "", "count": 0, "synced_at": 0, "file": "", "source": "bundled"}
    save_config(cfg)

    result = {"ok": True, "reissued": False, "identity": {}, "whitelist": {}}
    if reissue:
        res = bootstrap(load_config(), force_new=True)
        result["identity"] = res.get("identity") or {}
        result["whitelist"] = res.get("whitelist") or {}
        result["reissued"] = bool((res.get("identity") or {}).get("ok"))
    return result


def bootstrap(cfg: dict | None = None, force_new: bool = False,
              auto_claim: bool = True) -> dict:
    """启动时调一次：确保身份 → 用服务端账号信息校正 → 按 Key 同步白名单。

    第三步是有必要的：用户可能直接粘了一个现成的 Key（比如自己的服务端 Key），
    这时本地 identity 里的用户名/套餐还是上一次的，界面会显示错档位。
    以服务端返回的 username / product 为准回填，两边就一致了。
    """
    cfg = load_config() if cfg is None else cfg
    ident = ensure(cfg, force=force_new, auto_claim=auto_claim)
    cfg = load_config()

    if key_of(cfg):
        try:
            q = ugi_api.quota(cfg, key=key_of(cfg))
            if q.get("username"):
                cur = dict(cfg.get("identity") or {})
                changed = (cur.get("username") != q["username"]
                           or cur.get("product") != (q.get("product") or ""))
                cur.update({
                    "username": q["username"],
                    "product": q.get("product") or "",
                    "free_quota": q.get("free_quota") or 0,
                })
                if changed:
                    cur["source"] = cur.get("source") or "server"
                    save_identity(cur, cfg)
                    cfg = load_config()
                    ident = get_identity(cfg)
        except ugi_api.ApiError:
            pass

    wl = sync_whitelist(cfg)
    return {"identity": ident, "whitelist": wl}
