#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UGI Font 白名单字库目录（v4：纯云字库）。

启动初始化：
  1. 下载 UGI-API 云端字体清单（带当前 Key，决定能看多少款）；
  2. 读取 mtag 授权清单（zw35mtag*.zip，兼容 dat / pkl / json）；
  3. 白名单 = 服务端下发（whitelist_usr.json）或随包 mtag；字库池 = 白名单 ∩ 云字库。

本地图像字库（D:\\ugi-fonts）已彻底移除：所有字体都走云端渲染，
离线时只保留内置离线清单（5 款）兜底，不再扫本地目录。

云端 /api/listfonts 只返回字体名（``ttf`` 是字体名列表的字段名，不是格式），
不提供任何格式 / 目录字段；界面只显示字体名本体，不猜后缀。
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path

from ugi_core import display_font_name, load_mtag_raw, norm_font_id, resolve_tagfile, whitelist_path
from truetype_api import DEFAULT_LISTFONTS, FALLBACK_FONTS, fetch_fonts

def _ux_whitelist_names() -> list[str]:
    """读随包 UX 免费卡白名单（whitelist_ux.json，约 26 套），返回归一化 id。"""
    try:
        p = whitelist_path("whitelist_ux.json")
        data = __import__("json").loads(p.read_text(encoding="utf-8-sig"))
        items = data.get("mtag_list") if isinstance(data, dict) else data
        return [k for k in dict.fromkeys(norm_font_id(str(x)) for x in (items or [])) if k]
    except Exception:  # noqa: BLE001
        return []


def _is_newcomer(cfg: dict) -> bool:
    """只有「完全没有 Key」才算新人（26 套只读预览）。

    不再用 key 前缀 / level 判断免费与否：Key 字符串前缀（`ufree-` 等）与账号档位无关，
    真实情况是把 ua/ub/uc 包月账号的发到 `ufree-` 开头的 key 上也会被误判成新人、
    把 2011 套砍成 8。有 Key 就交给服务端按账号返回真实授权（/whitekey / listfonts 的数量）。
    """
    from ugi_core import effective_key
    return not effective_key(cfg)


# 「字体家族名称」：font-pool 默认只显示 / 搜索这一层，不展开具体字体文件。
_STYLE_SUFFIX = re.compile(
    r"(?i)[ _\-](bold|italic|regular|light|medium|heavy|black|thin|bd|bi|it|rg|"
    r"oblique|semibold|demibold|condensed|narrow|normal|mt|ps|std|ui)$")


def font_family(rec: dict) -> str:
    """Derive a readable family name from a catalogue record."""
    base = str(rec.get("stem") or rec.get("name") or rec.get("value") or "")
    base = base.replace("\\", "/").split("/")[-1]
    base = re.sub(r"\.(ttf|otf|ttc)$", "", base, flags=re.I)
    base = re.sub(r"[_\-]\d{2,4}[A-Za-z]?$", "", base)
    for _ in range(2):
        base = _STYLE_SUFFIX.sub("", base).strip(" _-")
    return base or str(rec.get("name") or rec.get("value") or "字体")


CACHE: dict = {
    "ready": False, "running": False, "ts": 0.0, "elapsed": 0.0,
    "cloud": {}, "merged": [], "groups": {}, "notes": [],
    "tag_coverage": 0, "font_tags": {}, "tag_pool": [],
    "whitelist_total": 0, "whitelist_reachable": 0, "usable_fonts": 0,
    "local_reachable": 0, "cloud_reachable": 0,
    "mtag_file": "", "mtag_fonts": 0,
}
LOCK = threading.RLock()

_EXT_RE = re.compile(r"\.(ttf|otf|ttc|zip)$", re.I)


def font_ext(rec: dict) -> str:
    """字库记录的格式后缀；云端清单不给格式时返回空串。

    /api/listfonts 的 ``ttf`` 是「字体名列表」的字段名，不是文件格式，
    绝不能据此给每条记录补 ``.ttf``。只有名字自带后缀时才认。
    """
    ext = str(rec.get("ext") or "").strip().lower().lstrip(".")
    if ext in ("ttf", "otf", "ttc", "zip"):
        return ext
    value = str(rec.get("value") or rec.get("stem") or rec.get("name") or "")
    m = _EXT_RE.search(value)
    return m.group(1).lower() if m else ""


def _cloud_records(meta: dict) -> list[dict]:
    """把云端字体清单转成本地字库记录。

    **只认云端**：本地图像字库目录（D:\\ugi-fonts）已彻底移除，不再扫描。
    记录里的 ``value`` / ``name`` 一律是**去掉目录前缀**的字体名本体
    （``ugi-fonts/zw.XXX`` → ``zw.XXX``），这样界面与后端显示一致。
    """
    out = []
    for f in meta.get("fonts") or []:
        value = str(f.get("value") or f.get("name") or "").strip()
        if not value:
            continue
        ext = font_ext(f)
        name = display_font_name(value)
        out.append({"value": name, "raw_value": value, "name": name,
                    "group": str(f.get("group") or "云端字库"), "source": "cloud",
                    "path": "", "stem": name, "size_mb": 0,
                    "ext": ext, "format": ext})
    return out


def _build(cfg: dict, allow_cloud: bool) -> dict:
    started = time.time()
    notes: list[str] = []

    api = cfg.get("api") or {}
    import identity
    import ugi_api
    try:
        remote_tags = identity.load_whitelist()
    except Exception:  # noqa: BLE001
        remote_tags = []
    expected_total = len(remote_tags) or int((cfg.get("white_list") or {}).get("count") or 0)

    url = str(api.get("ugi_listfonts") or DEFAULT_LISTFONTS).strip()
    base = ugi_api.clean_base(str(api.get("base_url") or "")) or ugi_api.active_base(cfg)
    if base and ugi_api.clean_base(url) != base:
        url = ugi_api.api_root(base) + "/listfonts"   # 跟随探活选中的新版入口
    url = url or DEFAULT_LISTFONTS
    cloud_meta: dict = {"ok": False, "fonts": [], "source": "未启用"}
    if allow_cloud:
        try:
            cloud_meta = fetch_fonts(
                url, timeout=float(api.get("cloud_timeout") or 10),
                key=str(api.get("ugi_key") or ""), refresh=True,
                insecure=bool(api.get("ugi_insecure") or False),
                expected_total=expected_total, cfg=cfg)
            notes.append(f"云端字库下载完成：{cloud_meta.get('total', 0)} 个字体 · 来源 {cloud_meta.get('source')}")
            if cloud_meta.get("warning"):
                notes.append(str(cloud_meta["warning"]))
            if not cloud_meta.get("key_used"):
                notes.append("云端接口未接受当前 Key，已自动以空 Key 重试")
        except Exception as exc:  # noqa: BLE001
            notes.append(f"云端字库下载失败：{exc}")
            cloud_meta = fetch_fonts(url, offline=True)
    else:
        cloud_meta = fetch_fonts(url, offline=True)
        notes.append("已跳过云端下载（auto_fetch_cloud=false），使用内置离线清单")

    cloud = _cloud_records(cloud_meta)
    cloud_names = {norm_font_id(r["value"]) for r in cloud}

    # ---- 白名单（mtag 授权清单，各档次差异化核心）----
    mtag_path = resolve_tagfile(cfg.get("tag_file"))
    mtag = load_mtag_raw(mtag_path)
    # 白名单以 mtag 为主名单：一条授权记录 = 一款字体。两处去重要同时做对：
    # 1) key 可能是别名（新格式里 zwdzj 的真身是 id=字王大藏经开源字库zwdzj01），
    #    必须按记录的 id 字段归一，否则别名与真身会被当成两款；
    # 2) 云端同一字体可能有多条路径（CLAY3_黏土体系列/zw.CLAY3_001J 与
    #    ugi-fonts/zw.clay3_001J），也要收敛成一条，否则数目虚高。
    def _mtag_id(k, body) -> str:
        if isinstance(body, dict):
            real = body.get("id")
            if real:
                return norm_font_id(real)
            if not body:
                return ""  # 空占位（如 zwfnt26mtag00: {}）不是字体
        return norm_font_id(k)

    mtag_keys = [k for k in dict.fromkeys(_mtag_id(k, v) for k, v in mtag.items()) if k]

    # ---- 白名单优先级：服务端下发 > 随包 mtag 清单 ----
    # 服务端下发的 assets/whitelist_usr.json 跟着 Key 走：用户换了套餐，
    # 只需重新同步白名单，不用换 skill 包。取不到时（离线 / 免费体验）才用随包清单。
    # source=free 表示「当前 Key 在服务端 0 授权，已回退到匿名免费卡白名单」——
    # 此时不能说「跟随当前 Key」，否则用户看到 26 套还以为 Key 有授权，
    # 出图时却因 Key 0 授权全失败。如实说明，并让出图走显式匿名（见 render_engine）。
    wl_source = str((cfg.get("white_list") or {}).get("source") or "")
    if remote_tags:
        mtag_keys = [k for k in dict.fromkeys(norm_font_id(x) for x in remote_tags) if k]
        if wl_source == "free":
            notes.append(f"白名单：当前 Key 在服务端 0 授权，已回退免费体验档 {len(mtag_keys)} 套"
                         "（出图走匿名通道）")
        else:
            notes.append(f"白名单：服务端下发 {len(mtag_keys)} 套（跟随当前 Key）")
        # 新人（无 Key / ux / ufree-）：服务端可能下发全量白名单，但 UX 免费卡实际
        # 只有 ~26 套。收敛到 UX 白名单，保证「字库池 = 白名单 = 顶栏显示」一致。
        if _is_newcomer(cfg):
            ux = set(_ux_whitelist_names())
            if ux:
                narrowed = [k for k in mtag_keys if k in ux]
                if narrowed:
                    mtag_keys = narrowed
                    notes.append(f"新人档（UX 免费卡）：字库池收敛到 {len(mtag_keys)} 套授权字体")
    else:
        notes.append(f"白名单：随包 mtag 清单 {len(mtag_keys)} 套")
        if _is_newcomer(cfg):
            ux = set(_ux_whitelist_names())
            if ux:
                narrowed = [k for k in mtag_keys if k in ux]
                if narrowed:
                    mtag_keys = narrowed
                    notes.append(f"新人档（UX 免费卡）：字库池收敛到 {len(mtag_keys)} 套授权字体")
    mtag_fonts = len(mtag_keys)
    whitelist_names = set(mtag_keys)

    # 云端记录按归一化 id 去重，每个 id 只留一条代表（优先纯 ASCII 的 ugi-fonts 路径，
    # 渲染取字更稳；中文家族路径只作兜底）。
    cloud_by_norm: dict[str, dict] = {}
    for r in cloud:
        k = norm_font_id(r["value"])
        if not k:
            continue
        old = cloud_by_norm.get(k)
        if old is None or str(r["value"]).isascii():
            cloud_by_norm[k] = r

    # ---- 字库池 = 白名单 ∩ 云字库（本地图像字库已移除，全部走云端）----
    # 只展示「当前 Key 授权里有、并且云端清单里确实存在」的字体。
    # 云端清单没下来（离线 / Key 无效）时池子会很小，这时用内置离线清单兜底，
    # 并在 notes 里说清楚，避免用户以为字体「丢了」。
    pool_ids: set[str] = {k for k in mtag_keys if k in cloud_by_norm}
    # 云端清单被 Key 卡住时（没 Key / 免费卡只回 26 套），字库池按**授权白名单**展示。
    # 白名单本身就是「这套 Key 可用的字体名清单」，不能因为云端清单窄就把 4700 套砍成 26 套——
    # 界面要看到的是「授权了多少套」，能不能出图由服务端按 Key 在渲染时校验。
    gated_pool = bool(mtag_keys) and len(pool_ids) < max(8, len(mtag_keys) // 2)
    if gated_pool:
        added = 0
        for k in mtag_keys:
            if k in cloud_by_norm:
                continue
            cloud_by_norm[k] = {"value": k, "name": k, "stem": k, "dir": "",
                                "group": "云端字库", "source": "whitelist"}
            added += 1
        if added:
            pool_ids = {k for k in mtag_keys if k in cloud_by_norm}
            if wl_source == "free":
                notes.append(
                    f"云端清单只回 {len(cloud)} 个，字库池按免费体验白名单展示 "
                    f"{len(pool_ids)} 套；出图走匿名通道（当前 Key 0 授权）。")
            else:
                notes.append(
                    f"云端清单受当前 Key 限制（只回 {len(cloud)} 个），字库池按授权白名单展示 "
                    f"{len(pool_ids)} 套；出图时服务端仍按 Key 校验。")
    if not pool_ids:
        notes.append("云端字体清单未就绪（离线或 Key 未生效），字库池只显示内置离线清单里命中的字体")

    merged: list[dict] = []
    seen_ids: set[str] = set()
    for k in mtag_keys:                       # 以 mtag 顺序驱动，保持档次内的稳定排序
        if k not in pool_ids or k in seen_ids:
            continue
        rec = cloud_by_norm.get(k)
        if rec:
            seen_ids.add(k)
            merged.append(dict(rec))

    reachable = merged
    for r in merged:
        r["family"] = font_family(r)
    # 「可用字体总数」= 白名单 ∩ 字库池：授权里有、而且池子里真能找到的才算。
    # 池子里没收录的授权字体只是账面上的，用户选了也出不来，不该算进总数。
    merged_ids = {norm_font_id(r.get("value") or "") for r in merged}
    usable = len({k for k in whitelist_names if k in merged_ids})
    groups: dict[str, int] = {}
    for r in merged:
        groups[r["group"]] = groups.get(r["group"], 0) + 1

    # ---- tag 面板数据 ----
    # 字库池的 tag 列表要**随字体清单一起返回**（前端「智能 tag」面板要用）：
    #   font_tags : 归一化字体 id -> 该字体的 tag 集合
    #   tag_pool  : 去重后的 tag 池（带计数），按命中数从多到少
    # 两个都只覆盖「白名单 ∩ 云字库」里真正可用的字体，避免把
    # 整个 5k 清单塞进接口。
    coverage = 0
    font_tags: dict[str, list[str]] = {}
    tag_pool: list[dict] = []
    try:
        from tag_pools import pools_from_config
        pools = pools_from_config(cfg)
        pools.load()
        known = set(pools.font_tags.keys())
        coverage = sum(1 for r in merged if norm_font_id(r["value"]) in known)
        counter: dict[str, int] = {}
        for r in merged:
            fid = norm_font_id(r["value"])
            tags = pools.tags_of(r["value"])
            if not tags:
                continue
            font_tags[fid] = tags
            for t in tags:
                counter[t] = counter.get(t, 0) + 1
        tag_pool = [{"tag": t, "count": c}
                    for t, c in sorted(counter.items(), key=lambda x: (-x[1], x[0]))]
    except Exception:  # noqa: BLE001 - tag 池异常不该让字库目录整个失败
        pass

    return {
        "ready": True, "running": False, "ts": time.time(),
        "elapsed": round(time.time() - started, 2),
        "cloud": {"ok": bool(cloud_meta.get("ok")), "total": len(cloud),
                  "source": cloud_meta.get("source", ""),
                  # 云端清单不提供格式，统计恒为空；不要拿字段名凑数。
                  "formats": cloud_meta.get("formats") or {},
                  "endpoint": cloud_meta.get("endpoint", url),
                  "groups": cloud_meta.get("groups", {}),
                  "warning": cloud_meta.get("warning", ""),
                  "key_used": bool(cloud_meta.get("key_used")),
                  "fallback_used": bool(cloud_meta.get("fallback_used")),
                  "endpoint_candidates": list(cloud_meta.get("endpoint_candidates") or []),
                  "expected_total": int(cloud_meta.get("expected_total") or expected_total)},
        "merged": merged, "groups": groups,
        "notes": notes, "tag_coverage": coverage,
        "font_tags": font_tags, "tag_pool": tag_pool,
        "totals": {"cloud": len(cloud_by_norm), "local": 0, "all": len(merged)},
        "whitelist_total": len(whitelist_names), "whitelist_reachable": len(reachable),
        "usable_fonts": usable,
        "local_reachable": 0,      # 本地字库已移除：恒为 0
        "cloud_reachable": len(merged),
        "mtag_file": str(mtag_path), "mtag_fonts": mtag_fonts,
    }


def prepare_catalog(cfg: dict, force: bool = False, allow_cloud: bool | None = None,
                    background: bool = False) -> dict:
    """Build (or return) the whitelist catalogue.

    ``background=True`` starts a daemon thread and immediately returns the
    current snapshot -- used by the server at startup so it never blocks.
    """
    with LOCK:
        if CACHE.get("ready") and not force:
            return dict(CACHE)
        if CACHE.get("running"):
            return dict(CACHE)
        CACHE["running"] = True
        CACHE["ready"] = False

    # v2：不再有「启动时自动下载」开关。默认就拉，规则由 server 启动流程控制：
    # 本地没有白名单、Key 变了、或换了 Key 有冲突时才强制刷新，其余走缓存。
    do_cloud = True if allow_cloud is None else bool(allow_cloud)

    def run():
        try:
            result = _build(cfg, do_cloud)
        except Exception as exc:  # noqa: BLE001
            result = {"ready": True, "running": False, "ts": time.time(),
                      "elapsed": 0, "cloud": {"ok": False, "total": 0, "source": ""},
                      "merged": [], "groups": {},
                      "notes": [f"目录构建失败：{exc}"], "tag_coverage": 0,
                      "font_tags": {}, "tag_pool": [],
                      "totals": {"cloud": 0, "local": 0, "all": 0},
                      "whitelist_total": 0, "whitelist_reachable": 0, "usable_fonts": 0,
                      "local_reachable": 0, "cloud_reachable": 0,
                      "mtag_file": "", "mtag_fonts": 0}
        with LOCK:
            CACHE.clear()
            CACHE.update(result)

    if background:
        threading.Thread(target=run, name="ugi-catalog", daemon=True).start()
        with LOCK:
            return dict(CACHE)
    run()
    with LOCK:
        return dict(CACHE)


def get_catalog() -> dict:
    with LOCK:
        return dict(CACHE)


def status() -> dict:
    with LOCK:
        return {
            "ready": bool(CACHE.get("ready")), "running": bool(CACHE.get("running")),
            "ts": CACHE.get("ts", 0), "elapsed": CACHE.get("elapsed", 0),
            "totals": CACHE.get("totals", {"cloud": 0, "local": 0, "all": 0}),
            "cloud": CACHE.get("cloud", {}),             "notes": CACHE.get("notes", []),
            "tag_coverage": CACHE.get("tag_coverage", 0),
            "tag_pool_size": len(CACHE.get("tag_pool") or []),
            "font_tagged": len(CACHE.get("font_tags") or {}),
            "whitelist_total": CACHE.get("whitelist_total", 0),
            "whitelist_reachable": CACHE.get("whitelist_reachable", 0),
            "usable_fonts": CACHE.get("usable_fonts", 0),
            "local_reachable": CACHE.get("local_reachable", 0),
            "cloud_reachable": CACHE.get("cloud_reachable", 0),
            "mtag_file": CACHE.get("mtag_file", ""),
            "mtag_fonts": CACHE.get("mtag_fonts", 0),
        }


def fonts_for(channel: str) -> list[dict]:
    """白名单字库不区分本地 / 云：返回当前档次的白名单字体。

    ``channel`` 参数保留以兼容旧调用，但新架构恒返回白名单（云端可达的授权字体）。
    """
    with LOCK:
        return list(CACHE.get("merged") or [])


def suggested_work_fonts(n: int = 5) -> list[str]:
    """白名单里取前 N 个作为「当前选择字体」的默认值。

    换 Key 之后白名单会变，用户原来选的字体可能整批失效；与其让他面对一个空列表
    （出图直接报「work-fonts 为空」），不如先给几个能用的，他再按 tag 同步或手动换。
    """
    with LOCK:
        recs = list(CACHE.get("merged") or [])
    out: list[str] = []
    for r in recs:
        v = str(r.get("value") or "").strip()
        if v and v not in out:
            out.append(v)
        if len(out) >= max(1, int(n)):
            break
    return out


def ensure_work_fonts(values, n: int = 5) -> list[str]:
    """把「当前选择字体」收敛到白名单内的可用值。

    换 Key / 换套餐后，用户原来选的字体可能整批不在新白名单里——此时列表看着还有内容，
    出图却一张都排不出来。这里先按白名单过滤，过滤完为空就退回 suggested_work_fonts()。
    """
    with LOCK:
        recs = list(CACHE.get("merged") or [])
    # 字库池里都是云端可用字体（本地字库已移除），按池内 id 收敛即可。
    ok = {norm_font_id(r.get("value") or "") for r in recs}
    keep = [str(v) for v in (values or []) if norm_font_id(v) in ok]
    return keep or suggested_work_fonts(n)
