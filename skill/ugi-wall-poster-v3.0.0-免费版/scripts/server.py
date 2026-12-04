#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UGI Font 本地 API 服务（标准库，仅监听回环地址）。

启动时在后台线程固定做两件事：下载 UGI-API 云端字体清单、构建 tag-pools。
字库只有云端一份（本地图像字库已移除）。界面轮询 /api/catalog-status 直到 ``ready``。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
UI_DIR = SKILL_DIR / "ui"
ASSETS_DIR = SKILL_DIR / "assets"
DOC_DIR = SKILL_DIR / "doc"
CONFIG_PATH = SKILL_DIR / "config.json"
sys.path.insert(0, str(HERE))

import catalog  # noqa: E402
import api_registry  # noqa: E402
import font_spec  # noqa: E402
import identity  # noqa: E402
import ugi_api  # noqa: E402
import ugi_commands  # noqa: E402
import render_engine  # noqa: E402
import smart_tag  # noqa: E402
import truetype_api  # noqa: E402
import usage  # noqa: E402
from tag_pools import pools_from_config, split_tags, input_tags  # noqa: E402
from ugi_core import (  # noqa: E402
    FONT_MODE_LABELS, FONT_MODES, PILLOW_HINT, PILLOW_OK, display_font_name,
    effective_key, ensure_dirs, license_info, load_config, public_config,
    safe_filename, save_config,
)

LOCK = threading.RLock()
CANCEL = threading.Event()   # 结束：提前终止任务
PAUSE = threading.Event()    # 中断/继续：暂停时不推进新图片
TASK = {"seq": 0}            # 任务代次：旧线程看到代次变了就自我作废，绝不覆盖新任务
MAX_BODY = 30 * 1024 * 1024
VERSION = "3.0.0"

STATE: dict = {
    "status": "idle", "done": 0, "total": 0, "percent": 0, "current": "",
    "paused": False, "stopping": False,
    "logs": [], "results": [], "errors": [], "skipped": [], "failed_fonts": [],
    "output_dir": "",
    "started_at": None, "finished_at": None, "last_error": "", "auth_error": "", "elapsed": 0,
    "runtime": {}, "usage": {},
}

MIME = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8", ".png": "image/png",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
    ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".pdf": "application/pdf", ".ttf": "font/ttf", ".otf": "font/otf",
}


class BadRequest(Exception):
    pass


class PayloadTooLarge(Exception):
    pass


def state_snapshot() -> dict:
    with LOCK:
        s = dict(STATE)
        s["logs"] = list(STATE["logs"][-300:])
        s["results"] = list(STATE["results"][-300:])
        s["errors"] = list(STATE["errors"][-60:])
        s["skipped"] = list(STATE["skipped"][-40:])
        s["failed_fonts"] = list(STATE.get("failed_fonts") or [])
    return s


def add_log(msg: str) -> None:
    with LOCK:
        STATE["logs"].append(f"{time.strftime('%H:%M:%S')}  {msg}")
        if len(STATE["logs"]) > 500:
            del STATE["logs"][:-400]


def start_worker(text: str, cfg: dict, render_opts: dict | None = None,
                 usage_tag: str | None = None) -> None:
    """render_opts 只作用于本次任务（如矩阵输出），不写回持久配置。

    ``usage_tag`` 非空时，任务结束时按**实际成功张数**计入本月用量
    （点「结束」中止也照已出图的张数计，不做回退）。

    任务代次 ``TASK["seq"]``：每次启动 +1，旧线程一旦发现代次变了就自我
    作废——既不会继续出图，也不会把新任务的状态/结果覆盖掉。
    """
    CANCEL.clear()
    PAUSE.clear()
    job_cfg = dict(cfg)
    if render_opts:
        job_cfg.update(render_opts)
    TASK["seq"] += 1
    my_seq = TASK["seq"]

    def superseded() -> bool:
        return TASK["seq"] != my_seq

    def should_stop() -> bool:
        return CANCEL.is_set() or superseded()

    with LOCK:
        STATE.update({"status": "running", "done": 0, "total": 0, "percent": 0,
                      "current": "", "paused": False, "stopping": False,
                      "logs": [], "results": [], "errors": [],
                      "skipped": [], "failed_fonts": [],
                      "output_dir": cfg.get("output_dir", ""), "started_at": time.time(),
                      "finished_at": None, "last_error": "", "auth_error": "",
                      "elapsed": 0, "runtime": {}})

    def progress(done, total, label):
        with LOCK:
            STATE["done"] = done
            STATE["total"] = total
            STATE["percent"] = round(done / max(1, total) * 100, 1)
            STATE["current"] = label

    def work():
        try:
            result = render_engine.batch_render(
                text, job_cfg, cfg["output_dir"], progress, add_log, should_stop,
                should_pause=PAUSE.is_set)
            # 先记账、后落状态：前端一看到「已结束 / 完成」就能读到刚更新的次数，
            # 不会出现「任务结束了但顶栏次数还是旧值」的竞态。
            us = None
            if usage_tag:
                try:
                    n = int(result.get("success") or 0)
                    us = usage.record(usage_tag, n)
                    add_log(f"本次计入 {n} 张，本月用量已更新："
                            f"{us.get('used', 0)}/{us.get('cap', 0)} 张")
                except Exception:  # noqa: BLE001 - 计数失败不影响出图结果
                    us = None
            if superseded():
                return
            with LOCK:
                STATE["status"] = "stopped" if result["stopped"] else ("done" if result["ok"] else "error")
                STATE["paused"] = False
                STATE["stopping"] = False
                STATE["results"] = result["results"]
                STATE["errors"] = result["errors"]
                STATE["skipped"] = result.get("skipped") or []
                STATE["failed_fonts"] = result.get("failed_fonts") or []
                STATE["auth_error"] = result.get("auth_error") or ""
                if result.get("auth_error"):
                    STATE["last_error"] = result["auth_error"]
                STATE["done"] = result["done"]
                STATE["total"] = result["total"]
                STATE["percent"] = round(result["done"] / max(1, result["total"]) * 100, 1)
                STATE["elapsed"] = result["elapsed"]
                STATE["output_dir"] = result["output_dir"]
                STATE["runtime"] = result.get("runtime", {})
                STATE["finished_at"] = time.time()
                if us:
                    STATE["usage"] = us
        except Exception as exc:  # noqa: BLE001
            add_log(f"错误：{exc}")
            if superseded():
                return
            with LOCK:
                STATE["status"] = "error"
                STATE["paused"] = False
                STATE["stopping"] = False
                STATE["last_error"] = str(exc)
                STATE["finished_at"] = time.time()

    threading.Thread(target=work, name="ugi-font-render", daemon=True).start()


def _font_search(cfg: dict, words, limit: int = 300, tag_only: bool = False) -> dict:
    """字库池搜索：先按「字体名称」匹配，名称不命中的关键词再走矢量搜索。

    矢量搜索 = tag 池语义匹配（场景词别名 / 子串 / 同系列扩展），
    多关键词恒为 OR：任一关键词命中即入选，命中越多排序越前。
    """
    rows = catalog.get_catalog().get("merged") or []
    words = [str(w).strip() for w in (words or []) if str(w).strip()]
    limit = max(1, min(600, int(limit or 300)))
    pools = pools_from_config(cfg)
    hits: list[dict] = []
    out: list[str] = []
    seen: set[str] = set()
    tag_total = 0

    def take(records, cap: int) -> int:
        n = 0
        for r in records:
            if len(out) >= limit or n >= cap:
                break
            v = str(r.get("value") or r.get("name") or "").strip()
            if not v or v in seen:
                continue
            seen.add(v)
            out.append(v)
            n += 1
        return n

    # 每个词都留出名额：否则第一个词吃满 limit，后面的词会显示 0 命中
    per_word = max(12, limit // max(1, len(words)))
    for w in words:
        low = w.lower()
        if not tag_only:
            named = [r for r in rows
                     if low in str(r.get("name") or "").lower()
                     or low in str(r.get("value") or "").lower()
                     or low in str(r.get("family") or "").lower()
                     or low in str(r.get("stem") or "").lower()]
            if named:
                n = take(named, limit)
                hits.append({"word": w, "mode": "name", "count": n})
                continue
        if len(w) < 2:
            hits.append({"word": w, "mode": "tag", "count": 0})
            continue
        m: dict = {}
        try:
            m = pools.match(w, top_n=max(limit * 2, 80))
            # 无任何 tag 命中时不要回退「按目录顺序补满」：搜索无结果就该是空
            recs = ([] if not m.get("candidates") else
                    pools.resolve_to_available(m.get("fonts") or [], rows,
                                               limit=limit, tags=w))
        except Exception:  # noqa: BLE001 - tag 池异常不该让搜索整体失败
            recs = []
        n = take(recs, per_word)
        tag_total += n
        hits.append({"word": w, "mode": "tag", "count": n,
                     "matched": [str(x.get("tag") or "") for x in
                                 (m.get("matched_tags") or [])][:5]})
    return {"words": hits, "values": out, "count": len(out), "tag_hits": tag_total}


def _asset_info(file: Path, count: int = 0, url: str = "") -> dict:
    return {"path": str(file), "exists": file.is_file(),
            "size_kb": round(file.stat().st_size / 1024, 1) if file.is_file() else 0,
            "count": count, "url": url}


def _flat(query: dict) -> dict:
    """parse_qs 的结果（值是列表）拍平成 {参数名: 第一个值}。"""
    out: dict = {}
    for k, v in (query or {}).items():
        if isinstance(v, (list, tuple)):
            out[k] = str(v[0]) if v else ""
        else:
            out[k] = str(v)
    return out


def _want_tags(query: dict) -> bool:
    """是否要带上 tag 数据（``?tags=1``）。

    字库池的 tag 数据有 3MB 出头（4711 款字体 × 40 来个标签），默认全量返回
    会把字体列表接口拖慢；前端「智能 tag」面板按需拉一次即可，所以做成开关。
    """
    v = str(_flat(query).get("tags") or "").strip().lower()
    return v in ("1", "true", "yes", "on")


def _command_response(cfg: dict, name: str, params: dict,
                      cloud_only: bool = False) -> tuple[dict, int]:
    """三个隐含命令的统一出口。

    ``/@command:xxx`` 与 ``/api/command/xxx`` 走同一条路，避免两套实现
    走偏。返回体统一 ``{ok, code, msg, data}``：code 与 msg 对齐云端那套
    壳（``{"code":0,"msg":"ok","data":...}``），前端一处解析即可。

    ``cloud_only=True``：只转发云端的命令形式，云端不支持就返回 502，
    不做本地降级——用来确认「云端到底支不支持 @command:xxx」。
    """
    p = _flat(params)
    key = str(p.get("k") or p.get("key") or "").strip()
    base = str(p.get("base") or "").strip()
    try:
        res = ugi_commands.run(
            name, cfg, key=key, base=base,
            remark=str(p.get("remark") or ""),
            invite=str(p.get("invite") or p.get("inv") or ""),
            cloud_only=cloud_only)
    except Exception as exc:  # noqa: BLE001 - 命令失败也要有结构化返回
        return {"ok": False, "code": 500, "msg": str(exc), "error": str(exc)}, 500
    if not res.get("ok"):
        return res, (502 if cloud_only else 400)
    return res, 200


def _hidden_admin_snapshot(cfg: dict) -> dict:
    """超级后台「隐含 api」页的数据快照。

    只在 ``#admin`` 页面展示：普通用户界面不出现任何入口，也不出现在
    「API 说明」里。三个命令都是服务端能力，本地只负责调用与展示。
    """
    api = cfg.get("api") or {}
    base = (ugi_api.clean_base(str(api.get("base_url") or ""))
            or ugi_api.active_base(cfg) or "")
    ident = identity.get_identity(cfg)
    key = str(ident.get("key") or "")
    wl = identity.load_whitelist()
    cat = catalog.get_catalog()
    mtag_path = str(cat.get("mtag_file") or "")
    if not mtag_path:
        cand = sorted(ASSETS_DIR.glob("zw35mtag*.zip"))
        mtag_path = str(cand[0]) if cand else ""
    logo = ASSETS_DIR / "ugi-logo-512.jpg"
    mtag = Path(mtag_path) if mtag_path else ASSETS_DIR / "zw35mtag5k.zip"

    # 三个隐含命令：统一形式 ``<base-url>@command:xxx``。
    # 地址里只带 Key 的**打码形式**，绝不回显完整 Key。
    masked = ugi_commands.mask_key(key)
    apis = [
        {"name": "newid", "title": "新人 ID 套装", "method": "GET|POST",
         "url": ugi_commands.command_url(base, "newid"), "hidden": True,
         "params": ["remark=备注（可空）", "inv=邀请码（可空）"],
         "desc": "新建一套新人 id 套装：免费版测试账号 + 密码 + 免费版测试 Key。"
                 "密码只在创建时返回一次，返回后请立即复制。"
                 "云端支持就用云端的，云端不支持时本地生成一套可用的新人身份。"},
        {"name": "apilist", "title": "API 清单", "method": "GET",
         "url": ugi_commands.command_url(base, "apilist"), "hidden": True,
         "params": ["无"],
         "desc": "当前 API 清单与参数：优先取云端 /apilist，再补一份从本地代码"
                 "（ugi_api.py / truetype_api.py / usage.py）核对过的登记表。"},
        {"name": "whitekey", "title": "Key 白名单", "method": "GET",
         "url": ugi_commands.command_url(base, "whitekey")
                + (f"?k={masked}" if masked else "?k=<key>"),
         "hidden": True, "params": ["k=要查的 Key（不传则用当前 Key）"],
         "desc": "根据 Key 返回该账号可用的 mtag 白名单与套餐档位；"
                 "返回里只给打码后的 Key，云端不可用时按本地分档清单兜底。"},
    ]
    return {
        "base_url": base,
        "identity": {k: v for k, v in ident.items()},
        "apis": apis,
        "assets": {
            "logo": _asset_info(logo, url="/assets/ugi-logo-512.jpg"),
            "mtag": _asset_info(mtag, count=int(cat.get("mtag_fonts") or 0),
                                url=f"/assets/{mtag.name}"),
            "whitelist": _asset_info(identity.WHITELIST_FILE, count=len(wl),
                                     url="/assets/whitelist_usr.json"),
        },
        "formats": (cat.get("cloud") or {}).get("formats") or {},
        "whitelist_count": len(wl),
        "key_tail": key[-6:],
    }


def _rebuild_pool(cfg: dict | None = None) -> dict:
    """按当前白名单重建字库池，并把选不中的 work-fonts 换成可用的（写盘）。"""
    cfg = load_config(CONFIG_PATH) if cfg is None else cfg
    try:
        catalog.prepare_catalog(cfg, force=True)
        fresh = load_config(CONFIG_PATH)
        before = list(fresh.get("work_fonts") or fresh.get("selected_fonts") or [])
        kept = catalog.ensure_work_fonts(before)
        if kept and kept != before:
            fresh["work_fonts"] = kept
            fresh["selected_fonts"] = list(kept)
            save_config(fresh, CONFIG_PATH)
        st = catalog.status()
        add_log(f"字库池已重建：{st.get('usable_fonts', 0)} 款可用"
                + (f"（原 {len(before)} 款已按白名单替换为 {len(kept)} 款）" if kept != before else ""))
        return {"usable": st.get("usable_fonts", 0), "work_fonts": kept}
    except Exception as exc:  # noqa: BLE001
        add_log(f"字库池重建失败：{exc}")
        return {"usable": 0, "work_fonts": [], "error": str(exc)}


def _run_selftest(cfg: dict) -> list[dict]:
    """集成测试：入口探活 → 白名单 → 额度 → 渲染一页，逐步给耗时与结论。

    每一步都独立 try，任何一步失败都不影响后面的步骤跑；
    渲染那步会真实扣 1 次额度，所以界面上写明「扣 1 次」。
    """
    out: list[dict] = []
    dbg: dict[str, list[str]] = {"lines": []}   # 全部步骤的 debug 明细（命令 + 原始响应）

    def _d(line: str) -> None:
        dbg["lines"].append(line)

    def step(key: str, name: str, fn) -> None:
        t0 = time.time()
        try:
            detail = fn()
            _d(f"[{name}] {detail}")
            out.append({"key": key, "name": name, "ok": True,
                        "ms": int((time.time() - t0) * 1000), "detail": detail,
                        "debug": "\n".join(dbg["lines"])})
        except Exception as exc:  # noqa: BLE001
            body = getattr(exc, "body", "") or ""
            _d(f"[{name}] 失败：{exc}")
            if body:
                _d("ERR  " + body)
            out.append({"key": key, "name": name, "ok": False,
                        "ms": int((time.time() - t0) * 1000),
                        "detail": str(exc)[:300],
                        "debug": "\n".join(dbg["lines"])})

    def _api_cmd(font: str = "zw") -> str:
        """debug 用：这条命令带完整 Key，可直接复制到浏览器复现。"""
        api = cfg.get("api") or {}
        from urllib.parse import urlencode
        ep = str(api.get("ugi_endpoint") or ugi_api.api_root(ugi_api.active_base(cfg)) + "/ugi")
        q = urlencode({
            "f": font, "t": "测", "o": str(api.get("ugi_output_format") or "file"),
            "g": int(cfg.get("char_gap") or 0), "k": identity.key_of(cfg)}, encoding="utf-8")
        return f"{ep}?{q}"

    base_ok = {"ok": False}

    def _base() -> str:
        _d("GET  " + ugi_api.api_root(ugi_api.active_base(cfg)) + "/health（入口探测）")
        info = ugi_api.probe(cfg, force=True)
        if not info.get("ok"):
            raise RuntimeError("；".join(info.get("errors") or ["全部入口不可用"]))
        base_ok["ok"] = True
        return f"{info['base_url']}（第 {info.get('tried', 1)} 个入口通）"
    step("base", "入口探活", _base)

    if not base_ok["ok"]:
        # 入口都连不上，后面三步必然同样超时，直接标跳过，别让人干等 40 秒
        for key, name in (("whitekey", "白名单"), ("quota", "额度"),
                          ("render", "渲染 1 字（扣 1 次）")):
            out.append({"key": key, "name": name, "ok": False, "ms": 0,
                        "detail": "跳过：入口不可用，先修网络 / 换 base url"})
        return out

    def _tags() -> list[str]:
        return ugi_api.whitekey(cfg, key=identity.key_of(cfg))

    def _wl() -> str:
        key = identity.key_of(cfg)
        _d(f"GET  {ugi_api.active_base(cfg)}/whitekey?k={key}（Key 完整）")
        try:
            tags = _tags()
            return f"{len(tags)} 套可用（Key 尾号 {key[-6:] or '匿名'}）"
        except Exception as exc:  # noqa: BLE001
            # 出厂 / 未绑定 Key 时服务端会 401：此时用随包白名单，别把这一步判成失败
            local = identity.local_whitelist_for_level(identity.detect_level(cfg, key))
            if not local:
                raise
            _d(f"白名单云端不可用（{exc}），改用随包白名单 {len(local)} 套")
            return f"{len(local)} 套可用（随包白名单，未绑定 Key）"
    step("whitekey", "白名单", _wl)

    def _quota() -> str:
        key = identity.key_of(cfg)
        _d(f"GET  {ugi_api.api_root(ugi_api.active_base(cfg))}/quota（X-API-Key: {key}）")
        d = ugi_api.quota(cfg, key=key)
        remain = d.get("monthly_remaining")
        cap = d.get("monthly_limit")
        return (f"{d.get('username') or '匿名'} · {d.get('product') or '—'} · "
                f"剩余 {remain}/{cap} · 日上限 {d.get('daily_limit') or '—'}")
    step("quota", "额度", _quota)

    def _render() -> str:
        # 与实际出图走同一条路径：/ugi + 字库池里的真实字体名。
        # 旧版误用 /render（服务端无此路由，恒 404），导致测试必挂、
        # 但真实生成正常——测试和生成走了两条路。现已统一。
        rows = catalog.fonts_for("cloud")
        if not rows:
            catalog.prepare_catalog(cfg, allow_cloud=True)
            rows = catalog.fonts_for("cloud")
        if not rows:
            catalog.prepare_catalog(cfg, allow_cloud=False)
            rows = catalog.fonts_for("cloud")
        if not rows:
            raise RuntimeError("字库池为空，无法测试渲染")
        key = identity.key_of(cfg)
        # 匿名 / 免费卡（无 Key 或 ufree-）只能用 UX 免费档的 26 套；字库池首条
        # 可能是全字库补出来的字体，拿去测会 403「不在套餐范围」。与 /api/probe
        # 共用同一个实测匿名可渲染的字体，保证无 Key 时这一步也能真出图。
        anon = (not key) or str(key).lower().startswith("ufree-")
        font = ""
        if anon:
            # 先从云端匿名清单里挑 clay3 系（26 套免费卡里稳定可用），取不到用兜底名
            for r in rows:
                v = str(r.get("value") or r.get("name") or "").strip()
                if "clay3" in v.lower():
                    font = v
                    break
            font = font or "zw.clay3_002f"
        else:
            # 有 Key：优先用云端清单里真实存在的字体，避免白名单补出来的项不在套餐内
            real = [r for r in rows if str(r.get("source")) == "cloud"] or rows
            font = str(real[0].get("value") or real[0].get("name") or "").strip()
        if not font:
            raise RuntimeError("字库池里没有可用字体名")
        _d("API  " + _api_cmd(font))
        # 匿名/免费卡（含「有 Key 但服务端 0 授权、白名单已回退免费档」）必须按匿名出图，
        # 不能把那把 0 授权 Key 再传进去，否则服务端回 403「套餐可用 0 套」。
        free_fallback = str((cfg.get("white_list") or {}).get("source") or "") == "free"
        render_key = "" if (anon or free_fallback) else key
        mask = truetype_api.render_mask(
            ugi_api.api_root(ugi_api.active_base(cfg)) + "/ugi", "测", font, cfg,
            render_key, explicit=bool(anon or free_fallback))
        return f"font={font} · {mask.width}×{mask.height} · 走 /ugi（与正常出图同路）"
    step("render", "渲染 1 字（扣 1 次）", _render)
    return out


def startup_tasks(cfg: dict) -> None:
    """启动三件事：本地白名单先出目录 → 后台领身份 → 按 Key 重建白名单。

    顺序是刻意的：先用随包白名单把界面填满（秒开），身份与白名单同步放后台，
    网络慢或服务端不通都不会卡住启动。
    """
    try:
        pools_from_config(cfg).load()
    except Exception as exc:  # noqa: BLE001
        add_log(f"tag-pools 载入失败：{exc}")
    # 先只读本地白名单把目录建起来（毫秒级，界面立刻能开），
    # 云端字库清单与白名单同步放到后台线程里做。
    catalog.prepare_catalog(cfg, force=True, allow_cloud=False)
    _before = list(cfg.get("work_fonts") or cfg.get("selected_fonts") or [])
    _wf = catalog.ensure_work_fonts(_before)
    if _wf and _wf != _before:
        cfg["work_fonts"] = _wf
        cfg["selected_fonts"] = list(_wf)
        try:
            save_config(cfg, CONFIG_PATH)
            add_log(f"当前选择字体已对齐白名单：{len(_wf)} 款（原 {len(_before)} 款不可用）")
        except Exception as exc:  # noqa: BLE001
            add_log(f"当前选择字体写盘失败：{exc}")

    def _boot() -> None:
        # 入口自愈：配置里的 base 不通、别的通，就切过去并写盘。
        # 内网穿透掉线是常态，让人手改配置不现实。
        try:
            rows = ugi_api.probe_all(cfg, timeout=4.0)
            good = [r for r in rows if r["ok"]]
            cur = ugi_api.clean_base(str((cfg.get("api") or {}).get("base_url") or ""))
            cur_ok = any(r["url"] == cur and r["ok"] for r in rows)
            if good and not cur_ok:
                ugi_api.adopt_base(cfg, good[0]["url"])
                save_config(cfg, CONFIG_PATH)
                add_log(f"入口自动切换：{cur or '(未配置)'} → {good[0]['url']}"
                        f"（{good[0]['ms']}ms）")
            elif not good:
                add_log("入口探测：当前全部不可用，保留配置不改")
        except Exception as exc:  # noqa: BLE001
            add_log(f"入口探测异常：{exc}")

        try:
            res = identity.bootstrap(cfg, auto_claim=False)
            ident, wl = res.get("identity") or {}, res.get("whitelist") or {}
            if ident.get("ok"):
                act = "沿用本地身份" if ident.get("action") == "reuse" else "已领取新人套装"
                add_log(f"{act}：{ident.get('username') or '匿名'}"
                        f"（Key 尾号 {str(ident.get('key') or '')[-6:] or '无'}）")
            else:
                if ident.get("action") == "preview":
                    add_log("免费卡预览模式：无有效 Key，显示 26 套，但禁止生成（请到 z-w.vip 注册领卡 / 开通商用）。")
                else:
                    add_log(f"身份未就绪：{ident.get('error')}；进入免费卡预览（禁止生成）")
            if wl.get("ok"):
                add_log(f"白名单同步完成：{wl.get('count')} 套（{wl.get('source')}）")
            else:
                add_log(f"白名单沿用本地：{wl.get('error')}")
            # 无论白名单是否更新，都带着云端清单重建一次目录（可用字体总数才算得准）
            catalog.prepare_catalog(cfg, force=True)
        except Exception as exc:  # noqa: BLE001
            add_log(f"身份 / 白名单初始化失败：{exc}")
        st = catalog.status()
        add_log(f"运行时准备完成：白名单 {st.get('whitelist_total', 0)} 套 / 可达 "
                f"{st.get('whitelist_reachable', 0)} 套")

    threading.Thread(target=_boot, name="ugi-identity", daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    server_version = "UGIFont/2.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------------- helpers
    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)

    def _bytes(self, data: bytes, ctype: str, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY + 1024 * 1024:
            remaining = length
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            self.close_connection = True
            raise PayloadTooLarge("请求体超过 30MB 限制")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise BadRequest(f"JSON 解析失败: {exc}") from exc

    def _static(self, rel: str, root: Path):
        rel = (rel or "").lstrip("/")
        from urllib.parse import unquote
        target = (root / unquote(rel)).resolve()
        if not target.is_relative_to(root.resolve()) or not target.is_file():
            self._json({"ok": False, "error": "文件不存在"}, 404)
            return
        self._bytes(target.read_bytes(), MIME.get(target.suffix.lower(), "application/octet-stream"))

    # ------------------------------------------------------------- GET
    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        try:
            cfg = load_config(CONFIG_PATH)
            if path in ("/", "/index.html"):
                self._static("index.html", UI_DIR)
            elif path.startswith("/ui/"):
                self._static(path[4:], UI_DIR)
            elif path.startswith("/assets/"):
                self._static(path[8:], ASSETS_DIR)
            elif path == "/favicon.ico":
                self._static("logo.jpg", UI_DIR)
            elif path == "/api/health":
                product = usage.detect_product(cfg)
                utag = usage.default_tag_from_config(cfg)
                utier = usage.get_tier(utag)
                self._json({"ok": True, "service": "ugi-font", "edition": utag,
                            "edition_name": utier.get("display_name") or utier.get("name"),
                            "product": product,
                            "version": VERSION, "pillow_ok": PILLOW_OK,
                            "hint": "" if PILLOW_OK else PILLOW_HINT,
                            "python": sys.version.split()[0], "skill_dir": str(SKILL_DIR),
                            "license": license_info(cfg["api"].get("ugi_key"))})
            elif path == "/api/config":
                self._json({"ok": True, "config": public_config(cfg),
                            "dirs": ensure_dirs(cfg),
                            "license": license_info(cfg["api"].get("ugi_key")),
                            "catalog": catalog.status(),
                            "tag_pools": pools_from_config(cfg).stats(),
                            "font_spec": font_spec.stats(),
                            "usage": usage.status(usage.default_tag_from_config(cfg)),
                            "enums": {"font_modes": list(FONT_MODES),
                                      "font_mode_labels": FONT_MODE_LABELS}})
            elif path == "/api/catalog-status":
                st = catalog.status()
                # 显示口径：字库池已按档位收敛（免费卡=UX 白名单 ~26 套，开通档=真实全量），
                # 顶栏 pill 直接显示可用字体总数，保证「池 = 白名单 = 顶栏」一致。
                st["display_fonts"] = int(st.get("usable_fonts") or 0)
                self._json({"ok": True, **st})
            elif path == "/api/catalog":
                force = q.get("refresh", [""])[0] in ("1", "true", "yes")
                cloud = q.get("cloud", [""])[0]
                if cloud in ("0", "false", "no"):
                    allow = False
                elif cloud in ("1", "true", "yes"):
                    allow = True          # 手动刷新强制拉云端，不受 auto_fetch_cloud 影响
                else:
                    allow = None
                if force:
                    catalog.prepare_catalog(cfg, force=True, allow_cloud=allow, background=True)
                snap = dict(catalog.get_catalog())
                # tag 数据体量大，默认不发；?tags=1 才带上（前端 tag 面板按需拉）
                if not _want_tags(q):
                    snap.pop("font_tags", None)
                    snap.pop("tag_pool", None)
                self._json({"ok": True, **snap})
            elif path == "/api/fonts":
                # 单一字库池：白名单 ∩ 云端可达，不再有本地 / 云通道之分。
                # 字体名一律**去掉目录前缀**（ugi-fonts/zw.XXX → zw.XXX），
                # 前端显示与后端返回因此一致。
                rows = catalog.fonts_for("cloud")
                if not rows:
                    catalog.prepare_catalog(cfg, allow_cloud=False)
                    rows = catalog.fonts_for("cloud")
                rows = [dict(r, name=display_font_name(r.get("name") or r.get("value") or ""),
                             value=display_font_name(r.get("value") or ""),
                             stem=display_font_name(r.get("stem") or r.get("value") or ""))
                        for r in rows]
                cat = catalog.get_catalog()
                # 字库池的 tag 列表随字体清单一起返回（前端「智能 tag」面板要用）：
                # font_tags = 每个字体的 tag 集合；tag_pool = 去重后的 tag 池（带计数）。
                # 数据有 3MB 出头，默认不随字体列表一起发（前端 ?tags=1 按需拉）。
                payload = {"ok": True, "count": len(rows), "fonts": rows,
                           "tag_coverage": cat.get("tag_coverage", 0),
                           "font_tagged": len(cat.get("font_tags") or {}),
                           "tag_pool_size": len(cat.get("tag_pool") or [])}
                if _want_tags(q):
                    payload["font_tags"] = cat.get("font_tags") or {}
                    payload["tag_pool"] = cat.get("tag_pool") or []
                self._json(payload)
            elif path.startswith("/@command:"):
                # 隐含命令：/<@command:newid|apilist|whitekey>
                name = path[len("/@command:"):].strip().lower()
                res, code = _command_response(cfg, name, q)
                self._json(res, code)
            elif path == "/api/command/proxy":
                # 把「<base-url>@command:xxx」这种拼法**原样**转发给云端：
                # 先把基址与命令拆开，再只请求云端的命令形式。
                # 云端不支持就返回 502 + 明确错误码，绝不静默降级到别的实现。
                # （必须排在 /api/command/ 前缀路由之前，否则会被它吃掉。）
                raw = str(_flat(q).get("url") or "").strip()
                base, cmd = ugi_commands.split_command_url(raw)
                if not cmd:
                    self._json({"ok": False, "code": 400,
                                "msg": "请给出 <base-url>@command:xxx 形式的地址",
                                "error": "地址里没有 @command: 命令"},
                               400)
                    return
                res, code = _command_response(cfg, cmd,
                                             {"base": base, **_flat(q)},
                                             cloud_only=True)
                self._json({"ok": res.get("ok"), "code": res.get("code"),
                            "msg": res.get("msg"), "error": res.get("error"),
                            "data": res.get("data"),
                            "requested": ugi_commands.command_url(base, cmd)},
                           code)
            elif path.startswith("/api/command/"):
                # 同一个命令的等价写法：/api/command/<name>
                name = path[len("/api/command/"):].strip().lower()
                res, code = _command_response(cfg, name, q)
                self._json(res, code)
            elif path == "/api/command":
                self._json({"ok": True, "commands": list(ugi_commands.COMMANDS),
                            "base_url": ugi_api.clean_base(
                                str((cfg.get("api") or {}).get("base_url") or "")),
                            "forms": {c: ugi_commands.command_url(
                                ugi_api.clean_base(
                                    str((cfg.get("api") or {}).get("base_url") or "")),
                                c) for c in ugi_commands.COMMANDS}})
            elif path == "/api/tag-presets":
                self._json({"ok": True, "presets": smart_tag.tag_presets()})
            elif path == "/api/tag-pools":
                pools = pools_from_config(cfg)
                cat = catalog.get_catalog()
                # 智能 tag 面板要的两份数据：**字库池里的** tag 集合（按字体）
                # 与去重后的 tag 池（带计数）。体量大，默认不随基础统计一起发，
                # 面板用 ?tags=1 按需拉一次。
                payload = {"ok": True, **pools.stats(), "cloud": pools.tag_cloud(200),
                           "dimensions": pools.dimensions,
                           "font_tagged": len(cat.get("font_tags") or {}),
                           "pool_count": len(cat.get("tag_pool") or [])}
                if _want_tags(q):
                    payload["font_tags"] = cat.get("font_tags") or {}
                    payload["pool"] = cat.get("tag_pool") or []
                self._json(payload)
            elif path == "/api/tags":
                pools = pools_from_config(cfg)
                self._json({"ok": True,
                            "suggestions": pools.suggest(q.get("q", [""])[0],
                                                         int(q.get("limit", ["14"])[0] or 14))})
            elif path == "/api/hot-lines":
                from ugi_core import load_hot_lines
                lines = load_hot_lines()
                self._json({"ok": True, "name": "内置语句池",
                            "lines": lines, "count": len(lines)})
            elif path == "/api/segment":
                text = q.get("text", [""])[0]
                import quick_cut
                tokens = quick_cut.cut(text)
                self._json({"ok": True, "text": text, "tokens": tokens,
                            "segment": " / ".join(tokens),
                            "engine": quick_cut.engine()})
            elif path == "/api/smart-tag":
                text = q.get("text", [""])[0]
                topk = int(q.get("topk", ["6"])[0] or 6)
                follow = q.get("follow", ["1"])[0] not in ("0", "false", "no")
                raw_tokens = q.get("tokens", [""])[0]
                tokens = ([x.strip() for x in raw_tokens
                           .replace("，", "/").replace(",", "/").replace("、", "/").split("/")
                           if x.strip()] if raw_tokens else None)
                self._json({"ok": True,
                            **smart_tag.tags_for_text(text, topk, follow, tokens)})
            elif path == "/api/font-spec":
                # 只读已缓存基准；传 paths 时补测这几个字体。云端无本机字体文件，
                # 没有全量重建入口，基准在各字体首次出图时自动建。
                paths = [p for p in q.get("paths", [""])[0].split(",") if p.strip()]
                rows = font_spec.rows(paths or None, int(cfg.get("font_index", 0)))
                self._json({"ok": True, **font_spec.stats(), "rows": rows})
            elif path == "/api/license":
                self._json({"ok": True, **license_info(cfg["api"].get("ugi_key"))})
            elif path == "/api/bases":
                try:
                    tout = float(q.get("timeout", ["4"])[0] or 4)
                except ValueError:
                    tout = 4.0
                rows = ugi_api.probe_all(cfg, timeout=max(1.5, min(12.0, tout)))
                cur = ugi_api.clean_base(str((cfg.get("api") or {}).get("base_url") or ""))
                self._json({"ok": True, "bases": rows, "current": cur,
                            "suggest": next((r["url"] for r in rows if r["ok"]), "")})
            elif path == "/api/standards":
                try:
                    tout = float(q.get("timeout", ["4"])[0] or 4)
                except ValueError:
                    tout = 4.0
                rows = ugi_api.probe_standards(cfg, timeout=max(1.5, min(12.0, tout)))
                cur = str((cfg.get("api") or {}).get("ugi_standard_url") or "").strip()
                self._json({"ok": True, "sites": rows, "current": cur,
                            "suggest": next((r["url"] for r in rows if r["ok"]), "")})
            elif path == "/api/apis":
                try:
                    info = ugi_api.apilist(cfg)
                except Exception as exc:  # noqa: BLE001
                    info = {"apis": ugi_api.BUILTIN_APIS, "error": str(exc),
                            "base_url": ugi_api.active_base(cfg)}
                self._json({"ok": True, **info})
            elif path == "/api/selftest":
                self._json({"ok": True, "checks": _run_selftest(cfg)})
            elif path == "/api/identity":
                ident = identity.get_identity(cfg)
                safe = {k: v for k, v in ident.items() if k not in ("password",)}
                if ident.get("password"):
                    safe["password_masked"] = "已保存（首次领取时可见，如需重领请调 /api/identity/newid）"
                self._json({"ok": True, "identity": safe,
                            "white_list": cfg.get("white_list") or {},
                            "key_tail": str(ident.get("key") or "")[-6:]})
            elif path == "/api/identity/apply-key":
                new_key = (q.get("key", [""])[0] or "").strip()
                res = identity.apply_key(cfg, key=new_key or None)
                threading.Thread(target=_rebuild_pool, name="ugi-pool", daemon=True).start()
                fresh = load_config(CONFIG_PATH)
                self._json({
                    "ok": bool(res.get("ok")), "key_tail": res.get("key_tail", ""),
                    "steps": res.get("steps") or [],
                    "identity": {k: v for k, v in identity.get_identity(fresh).items()
                                 if k != "password"},
                    "white_list": fresh.get("white_list") or {},
                })
            elif path == "/api/identity/clear-key":
                res = identity.clear_key(cfg, reissue=True)
                catalog.prepare_catalog(cfg, force=True, background=True)
                self._json({"ok": True, **res})
            elif path == "/api/identity/new-user":
                # 参数 tab「生成新人 id」：领一套新人套装 → 自动设置为当前 Key → 重下白名单 → 重建字库池
                try:
                    b = (ugi_api.clean_base(str((cfg.get("api") or {}).get("base_url") or ""))
                         or ugi_api.active_base(cfg))
                    res = ugi_commands.run("newid", cfg, key="", base=b,
                                           remark="参数 tab · 生成新人 id")
                    data = res.get("data") or {}
                    if not data.get("key"):
                        raise RuntimeError(data.get("msg") or "云端未返回新人 Key，请稍后再试")
                    cur = dict(cfg.get("identity") or {})
                    for f in identity.IDENTITY_FIELDS:
                        if data.get(f) not in (None, ""):
                            cur[f] = data.get(f)
                    cur["source"] = "newid" if data.get("source") == "cloud" else "local"
                    cur["fetched_at"] = int(time.time())
                    identity.save_identity(cur, cfg)
                    applied = identity.apply_key(load_config(CONFIG_PATH), key=data.get("key"))
                    catalog.prepare_catalog(load_config(CONFIG_PATH), force=True, background=True)
                    fresh = load_config(CONFIG_PATH)
                    self._json({"ok": bool(applied.get("ok")),
                                "key_tail": str(data.get("key") or "")[-6:],
                                "username": cur.get("username") or "",
                                "steps": applied.get("steps") or [],
                                "white_list": fresh.get("white_list") or {}})
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "error": str(exc)[:300]})
            elif path == "/api/identity/sync":
                # GET 也支持：new 走 query（如 ?new=1）。POST 是文档里的主用法，见 do_POST。
                res = identity.bootstrap(cfg, force_new=str(_flat(q).get("new", "")).lower()
                                         in ("1", "true", "yes"))
                catalog.prepare_catalog(cfg, force=True, background=True)
                self._json({"ok": bool((res.get("identity") or {}).get("ok")),
                            **res})
            elif path == "/api/identity/apilist":
                try:
                    self._json({"ok": True, **ugi_api.apilist(cfg)})
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "error": str(exc)}, 502)
            elif path == "/api/admin/hidden":
                # 超级后台 · 隐含 api：只有 #admin 页面会调它，普通界面无入口
                self._json({"ok": True, **_hidden_admin_snapshot(cfg)})
            elif path == "/api/admin/api-check":
                # 后台 API Check tab：全量清单（云端 API + 本机 API + CLI + 参数）
                self._json({"ok": True, **api_registry.full_inventory(cfg)})
            elif path == "/api/usage":
                tag = usage.default_tag_from_config(cfg)
                # 允许 GET 带 cycle= 周期头做一次轻量同步（平台透传场景）
                marker = (q or {}).get("cycle", [""])[0]
                synced = usage.sync_cycle(tag, marker) if marker else None
                self._json({"ok": True, **usage.status(tag), "sync": synced})
            elif path == "/api/state":
                self._json({"ok": True, **state_snapshot()})
            elif path == "/api/check":
                self._json({"ok": PILLOW_OK, "config": public_config(cfg),
                            "dirs": ensure_dirs(cfg), "catalog": catalog.status(),
                            "tag_pools": pools_from_config(cfg).stats(),
                            "font_spec": font_spec.stats(),
                            "hint": "" if PILLOW_OK else PILLOW_HINT})
            elif path == "/api/docs":
                name = safe_filename(q.get("name", ["user-guide"])[0], 60)
                doc = DOC_DIR / f"{name}.md"
                if not doc.is_file():
                    doc = DOC_DIR / "README.md"
                self._json({"ok": doc.is_file(), "name": doc.name,
                            "markdown": doc.read_text(encoding="utf-8") if doc.is_file() else ""})
            elif path == "/api/preview":
                f = Path(q.get("file", [""])[0]).resolve()
                root = Path(str(cfg.get("output_dir") or "")).resolve()
                if not f.is_relative_to(root) or not f.is_file() or f.suffix.lower() != ".png":
                    self._json({"ok": False, "error": "图片不在输出目录内"}, 403)
                    return
                self._bytes(f.read_bytes(), "image/png")
            elif path == "/api/open-folder":
                target = Path(str(cfg.get("output_dir") or SKILL_DIR))
                target.mkdir(parents=True, exist_ok=True)
                if sys.platform == "win32":
                    os.startfile(str(target))  # noqa: S606
                elif sys.platform == "darwin":
                    os.system(f'open "{target}"')
                else:
                    os.system(f'xdg-open "{target}"')
                self._json({"ok": True, "path": str(target)})
            elif path == "/api/stop":
                # 兼容 GET：历史前端 api('/api/stop') 不带 body 会发 GET，
                # 落到 404 时 CANCEL 永不置位，表现就是"点结束停不下来"。
                # 与 POST 版本同一逻辑，双保险。
                CANCEL.set()
                PAUSE.clear()
                with LOCK:
                    STATE["paused"] = False
                    running = STATE["status"] == "running"
                    if running:
                        STATE["stopping"] = True
                add_log("已请求结束当前任务（GET 兼容）" if running else "当前没有运行中的任务")
                utag = usage.default_tag_from_config(cfg)
                self._json({"ok": True, "stopping": running,
                            "status": STATE["status"],
                            "usage": usage.status(utag, allow_network=False)})
            else:
                self._json({"ok": False, "error": f"未知接口: {path}"}, 404)
        except (BadRequest, truetype_api.UgiApiError) as exc:
            self._json({"ok": False, "error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            self._json({"ok": False, "error": str(exc)}, 500)

    # ------------------------------------------------------------- POST
    def do_POST(self):  # noqa: N802
        path = urlparse(self.path).path
        try:
            body = self._body()
            cfg = load_config(CONFIG_PATH)
            if path == "/api/config":
                incoming = body.get("config") if isinstance(body.get("config"), dict) else body
                for k, v in incoming.items():
                    if k not in cfg or v is None:
                        continue
                    if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                        cfg[k].update(v)
                    else:
                        cfg[k] = v
                cfg["api"].pop("ugi_direction", None)
                cfg.pop("specified_tag", None)      # 「指定 tag」已移除，保存时一并清除
                # 用户改过文本框才视为 custom；否则启动时仍自动载入内置语句池
                if "text" in incoming:
                    from ugi_core import load_hot_lines
                    same = str(incoming.get("text") or "").strip() == "\n".join(load_hot_lines())
                    cfg["text_source"] = "builtin" if same else "custom"
                # work-fonts 与 selected_fonts 始终是同一份当前选择字体
                wf = [str(x) for x in (cfg.get("work_fonts") or []) if str(x).strip()]
                sf = [str(x) for x in (cfg.get("selected_fonts") or []) if str(x).strip()]
                cfg["work_fonts"] = wf or sf
                cfg["selected_fonts"] = list(cfg["work_fonts"])
                # 用户在「API 设置」里手填 / 清空 Key 时，同步到 identity.key：
                # 两处不一致会让「界面改了但出图还用旧 Key」变成玄学问题。
                _k = str((cfg.get("api") or {}).get("ugi_key") or "").strip()
                _old_k = str((cfg.get("identity") or {}).get("key") or "").strip()
                if _k and _k != _old_k:
                    ident = cfg.setdefault("identity", {})
                    ident["key"] = _k
                    ident["source"] = "manual"
                elif not _k and _old_k:
                    # 界面上把 Key 清空不动 identity：浏览器里一个过期的空表单
                    # 就能把已领到的 Key 抹掉，代价太大。真要换/清，用 /api/identity。
                    cfg.get("api", {})["ugi_key"] = _old_k
                    add_log("Key 字段被清空，已保留当前身份（如需更换请填新 Key）")
                # 候选入口永远包含内置三个：界面上只存了一个也不该把其余入口丢掉
                cfg.setdefault("api", {})["base_urls"] = "\n".join(
                    ugi_api.merge_bases((cfg.get("api") or {}).get("base_urls")))
                cfg["api"]["standard_urls"] = "\n".join(
                    ugi_api.merge_standards(cfg["api"].get("standard_urls")
                                            or cfg["api"].get("ugi_standard_url")))
                # Key 历史：界面下拉用，最多留 8 条，最新在前
                _kh = [str(x).strip() for x in (cfg["api"].get("key_history") or [])
                       if str(x).strip()]
                _cur = str(cfg["api"].get("ugi_key") or "").strip()
                if _cur:
                    _kh = [k for k in _kh if k != _cur]
                    _kh.insert(0, _cur)
                cfg["api"]["key_history"] = _kh[:8]
                save_config(cfg, CONFIG_PATH)
                if _k != _old_k:
                    # 换 Key：账号信息 / 额度缓存 / 白名单 / 字库池 / 当前选择字体，一次对齐。
                    # 放后台线程做（要联网），界面先返回，稍后 /api/state 里能看到日志。
                    def _resync() -> None:
                        try:
                            res = identity.apply_key(load_config())
                            detail = "；".join(
                                f"{st['name']}={st['detail']}" for st in res.get("steps") or [])
                            add_log(f"Key 已切换：{detail}")
                        except Exception as exc:  # noqa: BLE001
                            add_log(f"换 Key 同步失败：{exc}")
                        _rebuild_pool()
                    threading.Thread(target=_resync, name="ugi-apply-key", daemon=True).start()
                cfg = load_config(CONFIG_PATH)   # 回读，响应与磁盘严格一致
                self._json({"ok": True, "config": public_config(cfg),
                            "dirs": ensure_dirs(cfg, create=True),
                            "license": license_info(cfg["api"].get("ugi_key")),
                            "font_spec": font_spec.stats(),
                            "note": "已写入 config.json；端口改动需重启服务"})
            elif path == "/api/catalog":
                allow = body.get("cloud", cfg["api"].get("auto_fetch_cloud", True))
                result = catalog.prepare_catalog(cfg, force=True, allow_cloud=bool(allow),
                                                 background=True)
                self._json({"ok": True, **result})
            elif path == "/api/usage/reset":
                # 计数器整体重置：次数与时间同属 assets/zwcnt.pkl，一次落盘清零。
                # 与 /api/reset（只清任务进度、不动用量）严格区分。
                tag = usage.resolve_tag(body.get("tag") or usage.default_tag_from_config(cfg))
                hard = str(body.get("hard", "")).lower() in ("1", "true", "yes")
                st = usage.reset(tag, hard=hard)
                add_log(f"用量计数器已重置：{tag} → 0/{st.get('cap')} 张"
                        f"（次数与首次/末次时间一并清零{'，含周期标识' if hard else ''}）")
                self._json({"ok": True, "hard": hard, **st})
            elif path == "/api/admin/api-check/verify":
                # 后台 API Check「全部验证」：逐条生成完整命令并真实执行（有副作用项跳过）
                self._json({"ok": True, **api_registry.verify_all(cfg)})
            elif path == "/api/admin/api-check/verify-one":
                # 单行「验证」按钮：真实执行这一条（含副作用项，由用户显式触发）
                group = str(body.get("group") or "").strip()
                name = str(body.get("name") or "").strip()
                item = next((x for x in api_registry.full_inventory(cfg)["items"]
                             if x.get("group") == group and x.get("name") == name), None)
                if not item:
                    self._json({"ok": False, "error": "清单项不存在"}, 404)
                else:
                    self._json({"ok": True,
                                **api_registry.verify_one(item, cfg, allow_side_effects=True)})
            elif path == "/api/admin/hidden-api":
                # 隐含 api 的「测试」按钮：真实调用一次命令，原样回显结果。
                # 三个命令都走 ugi_commands（云端优先 + 本地兜底），
                # 与 GET /@command:xxx 是同一套实现，不会两处走偏。
                name = str(body.get("name") or "").strip().lower()
                base = str(body.get("base") or "").strip()
                key = str(body.get("key") or identity.key_of(cfg) or "").strip()
                t0 = time.time()
                cmd = {"api-url-new": "newid", "api-list": "apilist",
                       "api-whitekey": "whitekey"}.get(name, name)
                if cmd not in ugi_commands.COMMANDS:
                    raise BadRequest(f"未知隐含 api：{name}")
                b = (ugi_api.clean_base(base) or ugi_api.clean_base(
                    str((cfg.get("api") or {}).get("base_url") or "")) or ugi_api.active_base(cfg))
                res = ugi_commands.run(
                    cmd, cfg, key=key, base=b,
                    remark=str(body.get("remark") or "UGI 超级后台 · 隐含api 测试"),
                    invite=str(body.get("invite") or ""))
                data = res.get("data") or {}
                applied = False
                if cmd == "newid" and str(body.get("apply", "")).lower() in ("1", "true", "yes"):
                    cur = dict(cfg.get("identity") or {})
                    for f in identity.IDENTITY_FIELDS:
                        if data.get(f) not in (None, ""):
                            cur[f] = data.get(f)
                    cur["source"] = "newid" if data.get("source") == "cloud" else "local"
                    cur["fetched_at"] = int(time.time())
                    cur["base_url"] = data.get("base_url") or b
                    identity.save_identity(cur, cfg)
                    r2 = identity.apply_key(load_config(CONFIG_PATH), key=data.get("key"))
                    applied = bool(r2.get("ok"))
                    add_log(f"超级后台：已套用新人套装 {data.get('username') or ''}"
                            f"（{data.get('product') or '免费版'}），"
                            f"白名单 {r2.get('whitelist', {}).get('count', 0)} 套")
                    threading.Thread(target=_rebuild_pool, name="ugi-pool", daemon=True).start()
                self._json({"ok": True, "name": name,
                            "url": ugi_commands.command_url(b, cmd),
                            "ms": int((time.time() - t0) * 1000),
                            "applied": applied, "data": data})
            elif path == "/api/usage/sync":
                # 平台/服务端下发「周期标识」的入口。
                # 标识变化 => 新周期 => 计数器清零 + 重新激活；不感知支付动作、
                # 不判断是否到期（授权租期与到期关停由平台负责）。
                tag = usage.resolve_tag(body.get("tag") or usage.default_tag_from_config(cfg))
                marker = (body.get("cycle") or body.get("cycle_end")
                          or body.get("cycle_id") or body.get("CycleEndTime"))
                force = str(body.get("force", "")).lower() in ("1", "true", "yes")
                res = usage.reactivate(tag) if (force and not marker) else \
                    usage.sync_cycle(tag, marker, force=force)
                if res.get("changed"):
                    add_log(f"检测到新包月周期（{res['reason']}）：用量计数器已重置")
                self._json({"ok": True, **res})
            elif path == "/api/work-fonts":
                # tag 串统一空格分隔；多 tag 恒为 OR（任一命中即入选）
                tags = " ".join(split_tags([
                    input_tags(body.get("tags") or cfg.get("smart_tag") or "")]))
                top_n = max(1, min(200, int(body.get("top_n") or cfg.get("tag_top_n") or 5)))
                available = catalog.get_catalog().get("merged") or []
                # 与 smart_tag 策略共用同一挑选口径，界面所见即出图所用
                ranked = render_engine.rank_fonts_by_tag(cfg, tags, available, top_n)
                vals = [str(r.get("value") or r.get("name") or "") for r in ranked]
                vals = [v for v in vals if v][:top_n]
                self._json({"ok": True, "tags": tags,
                            "work_fonts": vals, "count": len(vals),
                            "records": ranked[:top_n]})
            elif path == "/api/font-search":
                # 字库池搜索：名称优先，名称不命中的词再走 tag 矢量搜索
                raw = body.get("words")
                if isinstance(raw, str):
                    raw = split_tags(raw)
                words = [str(x).strip() for x in (raw or []) if str(x).strip()]
                if not words:
                    words = split_tags(body.get("q") or "")
                self._json({"ok": True, **_font_search(
                    cfg, words,
                    limit=int(body.get("limit") or 300),
                    tag_only=bool(body.get("tag_only")))})
            elif path == "/api/segment":
                text = str(body.get("text") or "")
                import quick_cut
                tokens = quick_cut.cut(text)
                self._json({"ok": True, "text": text, "tokens": tokens,
                            "segment": " / ".join(tokens), "engine": quick_cut.engine()})
            elif path == "/api/smart-tag":
                text = str(body.get("text") or "")
                topk = int(body.get("topk") or 6)
                follow = bool(body.get("follow", True))
                raw = body.get("tokens")
                tokens = None
                if isinstance(raw, list):
                    tokens = [str(x).strip() for x in raw if str(x).strip()]
                elif isinstance(raw, str) and raw.strip():
                    tokens = [x.strip() for x in raw
                              .replace("，", "/").replace(",", "/").replace("、", "/").split("/")
                              if x.strip()]
                self._json({"ok": True,
                            **smart_tag.tags_for_text(text, topk, follow, tokens)})
            elif path == "/api/tag-match":
                pools = pools_from_config(cfg)
                top_n = int(body.get("top_n") or cfg.get("tag_top_n") or 5)
                result = pools.match(body.get("tags") or "", top_n=top_n)
                available = catalog.get_catalog().get("merged") or []
                result["ranked"] = pools.rank_available(body.get("tags") or "", available, top_n)
                result["work_fonts"] = [str(r.get("value") or r.get("name") or "")
                                        for r in result["ranked"]][:top_n]
                self._json({"ok": True, **result})
            elif path == "/api/font-spec":
                index = int(body.get("font_index") or cfg.get("font_index") or 0)
                paths = [str(p) for p in (body.get("paths") or []) if str(p).strip()]
                created = font_spec.ensure(paths, index) if paths else []
                self._json({"ok": True, **font_spec.stats(), "created": len(created),
                            "rows": font_spec.rows(paths or None, index)})
            elif path == "/api/probe":
                ep = str(body.get("endpoint") or cfg["api"].get("ugi_endpoint")
                         or truetype_api.DEFAULT_ENDPOINT)
                font = str(body.get("font") or "")
                text = str(body.get("text") or "中华大字库")
                key = str(body.get("key") or cfg["api"].get("ugi_key") or "")
                if not font:
                    # 无 Key / 新人（ufree-）是 UX 免费卡，只能用 26 套白名单字体；
                    # 从全量字库池取第一个会 403 —— 必须取 UX 档的字体。
                    _anon = (not key) or str(key).lower().startswith("ufree-")
                    if _anon:
                        # 无 Key 是 UX 免费卡，只能用 26 套白名单字体。从服务端匿名白名单
                        # （根路径 /whitekey，非 /api/whitekey）取真实可用的字体名；
                        # 失败时用随包 UX 清单里的云形态字体兜底（经实测匿名可渲染）。
                        font = "zw.clay3_002f"
                        try:
                            _base = str((cfg.get("api") or {}).get("base_url") or "http://z-w.vip/api")
                            _wk = _base.rsplit("/api", 1)[0] + "/whitekey"
                            _raw = urllib.request.urlopen(_wk, timeout=8).read()
                            _d = json.loads(_raw.decode("utf-8", "replace"))
                            _mtags = ((_d.get("data") or {}).get("mtags") or [])
                            if _mtags:
                                font = str(_mtags[0]).strip().lower()
                        except Exception:  # noqa: BLE001
                            pass
                    else:
                        cloud = catalog.fonts_for("cloud")
                        font = cloud[0]["value"] if cloud else truetype_api.DEFAULT_FONT
                try:
                    raw, info = truetype_api.render_one(
                        ep, text, font,
                        size=int(body.get("size") or cfg.get("font_size") or 160),
                        fg=str(cfg["api"].get("ugi_fg") or "FFFFFF"),
                        bg=str(cfg["api"].get("ugi_bg") or "000000"),
                        output_format=str(cfg["api"].get("ugi_output_format") or "file"),
                        key=key,
                        timeout=float(body.get("timeout") or cfg["api"].get("ugi_timeout") or 40),
                        insecure=bool(cfg["api"].get("ugi_insecure")))
                    mask, spec = truetype_api.to_white_mask(raw)
                    self._json({"ok": True, **spec, "font": font, "direction": "ltr",
                                "endpoint": ep, "text": text, "info": info,
                                "preview": "data:image/png;base64," + base64.b64encode(mask).decode("ascii"),
                                "note": "仅测试连通与字形，未写入任何文件"})
                except Exception as exc:  # noqa: BLE001 - 失败也要回 ok:false + 中文原因
                    self._json({"ok": False, "error": str(exc)[:300],
                                "endpoint": ep, "font": font, "text": text})
            elif path == "/api/render":
                with LOCK:
                    running = STATE["status"] == "running"
                    stopping = bool(STATE.get("stopping"))
                    # 任务真正在跑且用户没点「结束」才拒绝；已点「结束」（stopping）
                    # 时不再 409——旧任务可能正卡在一次慢/挂起的云端请求里，
                    # 一直拒绝会让「结束后再点生成」永远无效。这里直接让新任务
                    # 接管：start_worker 会把 TASK["seq"] +1、清 CANCEL/PAUSE，
                    # 旧线程下一次 should_stop 命中 superseded 自我作废，
                    # 并在 work() 的 `if superseded(): return` 里不覆盖新任务状态。
                    if running and not stopping:
                        self._json({"ok": False,
                                    "error": "已有任务正在运行，请先点「结束」再生成"}, 409)
                        return
                    if stopping:
                        add_log("上一个任务正在收尾，新任务直接接管（旧线程自动作废）")
                # 免费卡（无 Key / ufree- 等免费前缀）= 只读预览：26 套可看、不可出图；
                # 即使服务端本可免费匿名出图，也按要求在 skill 侧硬拦。只有有效免费卡 / 开通档 Key 才生成。
                # 只有「完全无 Key」才硬拦（26 套只读预览）。有 Key 一律放行去试，
                # 是否有效 / 有额度 / 有授权字体都由服务端判定（401 无效 / 403 可用0套 /
                # 429 额度上限 → 前端归为 auth_error，明确中文，不再按 key 前缀猜免费/开通）。
                if not effective_key(cfg):
                    _msg = ("当前没有 Key：可浏览 26 套免费卡做预览，但需填入有效 Key 才能生成。"
                            "请在「API 设置 → 授权 Key」填入有效 Key。")
                    add_log("生成被拒：" + _msg)
                    self._json({"ok": False, "error": _msg}, 403)
                    return
                # 额度与租期都由服务端判定：扣减、日上限、封禁都在服务端做，
                # 本地只取一份快照给界面显示。这里**不做预判**——
                # 预判会和真实额度打架（刚续费 / 刚换 Key / 多端并发时尤其明显）。
                utag = usage.default_tag_from_config(cfg)
                chk = usage.can_render(utag, allow_network=False)   # 热路径：不联网
                cycle_sync = None
                with LOCK:
                    STATE["usage"] = chk["status"]
                if chk["status"].get("level") in ("near", "over", "blocked"):
                    add_log(f"额度提醒：{chk['status'].get('message') or ''}")
                for k, v in (body.get("options") or {}).items():
                    if v is None or k not in cfg:
                        continue
                    if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                        cfg[k].update(v)
                    else:
                        cfg[k] = v
                text = str(body.get("text") if "text" in body else cfg.get("text") or "")
                matrix = str(body.get("render_matrix", "")).lower() in ("1", "true", "yes")
                if matrix:
                    # 生成口径固定：只出「当前文本行」× 字体策略给出的字体序列；
                    # 前端传的就是当前文本行，即使传入多行也只取首行，避免误出多组。
                    first_line = str(text or "").splitlines()
                    first_line = first_line[0] if first_line else ""
                    if not first_line.strip():
                        raise BadRequest("当前文本行为空：请在文本池里输入或选中一行")
                    text = first_line.strip()
                    cfg["output_modes"] = ["single"]
                from ugi_core import build_render_jobs, resolve_output_modes
                jobs = build_render_jobs(text, cfg)
                if not jobs:
                    raise BadRequest("文本框为空：请至少输入一行文字")
                if not PILLOW_OK:
                    raise BadRequest(PILLOW_HINT)
                ensure_dirs(cfg, create=True)
                total = len(jobs)
                font_note = ""
                if matrix:
                    from font_selector import FontSelector
                    records = catalog.get_catalog().get("merged") or []
                    sel = FontSelector(cfg, records, pools_from_config(cfg))
                    plan = render_engine.matrix_font_plan(
                        cfg, sel, "cloud", text)
                    count = len(plan["records"])
                    if not count:
                        raise BadRequest("当前选择字体为空或没有可用的字体文件，请先在字库池选择字体")
                    total = len(jobs) * count
                    font_note = plan.get("note", "")
                start_worker(text, cfg, render_opts={"render_matrix": True} if matrix else None,
                             usage_tag=utag)
                self._json({"ok": True, "status": "running", "total": total,
                            "output_dir": cfg["output_dir"],
                            "font_mode": cfg.get("font_mode"),
                            "font_mode_note": font_note,
                            "char_gap": cfg.get("char_gap"),
                            "work_fonts": len(cfg.get("work_fonts") or []),
                            "render_matrix": matrix, "mask_margin": cfg.get("mask_margin"),
                            "output_modes": resolve_output_modes(cfg),
                            "usage": chk["status"], "reminder": chk["status"].get("message", ""),
                            "cycle_sync": cycle_sync,
                            "groups": len({j["group"] for j in jobs})})
            elif path == "/api/pause":
                want = body.get("paused", True)
                want = bool(want) if not isinstance(want, str) else want not in ("0", "false", "no")
                with LOCK:
                    running = STATE["status"] == "running"
                    stopping = bool(STATE.get("stopping"))
                if not running:
                    self._json({"ok": False, "error": "当前没有正在运行的任务",
                                "status": STATE["status"], "paused": False}, 409)
                    return
                if stopping:
                    # 已经点过「结束」：不允许再暂停/继续，否则按钮状态会来回跳
                    self._json({"ok": False, "error": "任务正在结束，不能再中断/继续",
                                "status": "running", "paused": False}, 409)
                    return
                if want:
                    PAUSE.set()
                else:
                    PAUSE.clear()
                with LOCK:
                    STATE["paused"] = want
                add_log("已暂停任务（点「继续」可恢复）" if want else "已继续任务")
                self._json({"ok": True, "paused": want, "status": "running"})
            elif path == "/api/stop":
                CANCEL.set()
                PAUSE.clear()
                with LOCK:
                    STATE["paused"] = False
                    running = STATE["status"] == "running"
                    # 先把「正在结束」挂上：前端据此立刻把中断按钮复位，
                    # 不必等最后一张图（云端慢字体可能要几秒）跑完。
                    if running:
                        STATE["stopping"] = True
                add_log("已请求结束当前任务" if running else "当前没有运行中的任务")
                utag = usage.default_tag_from_config(cfg)
                self._json({"ok": True, "stopping": running,
                            "status": STATE["status"],
                            "usage": usage.status(utag, allow_network=False)})
            elif path == "/api/reset":
                CANCEL.set()
                PAUSE.clear()
                with LOCK:
                    STATE.update({"status": "idle", "done": 0, "total": 0, "percent": 0,
                                  "current": "", "paused": False, "stopping": False,
                                  "logs": [], "results": [],
                                  "errors": [], "failed_fonts": [],
                                  "last_error": "", "auth_error": "", "runtime": {}})
                self._json({"ok": True, "usage": usage.status(usage.default_tag_from_config(cfg))})
            elif path == "/api/identity/sync":
                # 文档主用法：POST（curl -X POST /api/identity/sync -d '{"new":true}'）。
                # GET 也支持（?new=1），见 do_GET。
                res = identity.bootstrap(cfg, force_new=bool(body.get("new")))
                catalog.prepare_catalog(cfg, force=True, background=True)
                self._json({"ok": bool((res.get("identity") or {}).get("ok")),
                            **res})
            elif path == "/api/factory-reset":
                # 恢复出厂模式：清身份 / Key / 白名单 / 工作区，回到免费版初始状态。                # 有二次确认（前端弹窗 + 这里再验 confirm 字段），执行前自动备份。
                if not bool(body.get("confirm")):
                    raise BadRequest("需要 confirm=true 才会执行初始化")
                CANCEL.set()
                PAUSE.clear()
                with LOCK:
                    STATE.update({"status": "idle", "done": 0, "total": 0, "percent": 0,
                                  "current": "", "paused": False, "stopping": False})
                import io as _io
                import contextlib as _ctx
                import factory_reset
                buf = _io.StringIO()
                with _ctx.redirect_stdout(buf):
                    code = factory_reset.reset(
                        keep_work=bool(body.get("keep_work")), yes=True)
                add_log("已恢复出厂模式：配置 / 白名单回到免费版，详见 factory_backup/")
                self._json({"ok": code == 0, "code": code,
                            "log": buf.getvalue()[-2000:],
                            "message": "已恢复出厂模式，建议重启 UGI-Font 使改动完全生效"})
            else:
                self._json({"ok": False, "error": f"未知接口: {path}"}, 404)
        except PayloadTooLarge as exc:
            self._json({"ok": False, "error": str(exc)}, 413)
        except BadRequest as exc:
            self._json({"ok": False, "error": str(exc)}, 400)
        except truetype_api.UgiApiError as exc:
            self._json({"ok": False, "error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            self._json({"ok": False, "error": str(exc)}, 500)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    global CONFIG_PATH
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    ap = argparse.ArgumentParser(description="UGI Font 本地 API 服务")
    ap.add_argument("--config", default=str(CONFIG_PATH))
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--open", action="store_true", dest="open_browser")
    ap.set_defaults(open_browser=False)
    args = ap.parse_args()
    # 自定义 --config 必须同时驱动启动与每个请求，否则 GET/POST /api/config 会读写默认文件
    CONFIG_PATH = Path(args.config).resolve()
    # 关键：identity 等模块里的 load_config()/save_config() 用的是 ugi_core 的默认路径，
    # 必须同步指到本次 --config，否则 /newid 领号、白名单同步会绕过隔离写到真实 config.json。
    import ugi_core
    ugi_core.DEFAULT_CONFIG_PATH = CONFIG_PATH

    cfg = load_config(CONFIG_PATH)
    host = args.host or cfg["api"].get("host", "127.0.0.1")
    port = args.port or int(cfg["api"].get("port", 8766))
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"[提示] 当前绑定 {host}，仅建议在受信任网络中使用")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.35)
        if probe.connect_ex(("127.0.0.1" if host == "localhost" else host, port)) == 0:
            print(f"[错误] 端口 {port} 已被占用。可改用 --port 8767")
            return 1
    ensure_dirs(cfg, create=True)
    url = f"http://{host}:{port}/"
    print("=" * 68)
    print("  UGI Font · 标题字 text-mask 生成器")
    print("=" * 68)
    print(f"  设置界面 : {url}")
    print(f"  本地 API : {url}api")
    print(f"  Key      : {cfg['api'].get('ugi_key')}  ({license_info(cfg['api'].get('ugi_key'))['label']})")
    print(f"  UGI-API  : {cfg['api'].get('ugi_endpoint')}")
    print(f"  输出目录 : {cfg['output_dir']}（平铺，不建子目录）")
    print(f"  字体策略 : {FONT_MODE_LABELS.get(cfg.get('font_mode'), cfg.get('font_mode'))}"
          f" · 留边 {cfg.get('mask_margin')}px")
    print(f"  Pillow   : {'已就绪' if PILLOW_OK else '未安装 → ' + PILLOW_HINT}")
    print("  启动任务：自动下载云端字体清单 + 构建本档 mtag 白名单…")
    print("=" * 68)
    threading.Thread(target=startup_tasks, args=(cfg,), name="ugi-startup", daemon=True).start()
    if args.open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv = Server((host, port), Handler)
        srv.serve_forever()
    except OSError as exc:
        print(f"[错误] 服务启动失败: {exc}")
        return 1
    except KeyboardInterrupt:
        print("\n服务已停止。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
