#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UGI Font 渲染管线 —— 文本 → 字体方案（3 种策略）→ text-mask（1bit png）。

纯云端架构：字体全部来自 UGI-API 云字库（白名单 ∩ 可达清单），
mtag 负责定档与 tag 选字；所有字体统一经 /api/truetype 出图，产物为 1bit png。
"""
from __future__ import annotations

import os
import random
import time
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image

import catalog
import font_spec
import truetype_api
from font_selector import FontSelector
from smart_tag import tags_for_text
from tag_pools import input_tags, pools_from_config, split_tags
from ugi_core import (
    DEFAULT_CONFIG, FONT_MODES, OUTPUT_MODE_LABELS, PILLOW_OK,
    build_render_jobs, crop_to_ink, effective_key, join_lines,
    make_filename, norm_font_id, parse_text,
    resolve_output_modes, save_mask,
)


# --------------------------------------------------------------------------- runtime

def prepare_runtime(cfg: dict, force: bool = False) -> dict:
    """三步启动准备，全部离线容错。"""
    cat = catalog.prepare_catalog(cfg, force=force)
    pools = pools_from_config(cfg)
    pools.load()
    return {
        "catalog": cat,
        "catalog_status": catalog.status(),
        "tag_pools": pools.stats(),
        "pillow_ok": PILLOW_OK,
    }


# --------------------------------------------------------------------------- canvas

def _apply_canvas(img: Image.Image, cfg: dict) -> Image.Image:
    """云端回图已按墨迹裁好，这里套用与本地一致的留边规则（四边恒等 mask_margin）。"""
    edge = max(0, int(cfg.get("mask_margin", 3)))
    return crop_to_ink(img.convert("RGBA"), edge)


def optical_size(path: str, cfg: dict) -> int:
    """按字体基准的字面率做光学校正，让不同字体在同一字号下视觉一致。"""
    base = int(cfg.get("font_size", 160))
    if not cfg.get("optical_fit", True) or not path:
        return base
    try:
        scale = font_spec.optical_scale(path, int(cfg.get("font_index", 0)))
    except Exception:  # noqa: BLE001 - 基准失败不该阻断出图
        return base
    return max(1, int(round(base * max(1.0, min(1.2, scale)))))


def _cloud_mask(lines, pick, cfg, rng, key: str, should_stop=None) -> tuple[Image.Image, str, int]:
    # 出图跟着「字库清单实际选中的入口」走：主入口缩水切到备用后，
    # 渲染也走同一个新 API 站点，避免清单全量但仍打旧入口失败。
    endpoint = ""
    try:
        list_ep = str((catalog.get_catalog().get("cloud") or {}).get("endpoint") or "").rstrip("/")
        if list_ep.endswith("/listfonts"):
            endpoint = list_ep[: -len("/listfonts")] + "/ugi"
    except Exception:  # noqa: BLE001 - 目录未就绪时退回配置入口
        pass
    endpoint = endpoint or str(cfg.get("api", {}).get("ugi_endpoint") or truetype_api.DEFAULT_ENDPOINT)
    value = str(pick.get("font_value") or (pick["fonts"][0].get("value") if pick["fonts"] else ""))
    # 白名单回退到免费档（当前 Key 在服务端 0 授权）时，batch_render 已把 key 清空。
    # 这里必须按「显式匿名」出图，否则 render_mask 的 key or effective_key(cfg)
    # 会把那把 0 授权 Key 加回来，服务端回 403「套餐可用 0 套」——界面 26 套却全失败。
    free_fallback = str((cfg.get("white_list") or {}).get("source") or "") == "free"
    img = truetype_api.render_mask(endpoint, join_lines(lines), value, cfg, key,
                                   should_stop=should_stop, explicit=free_fallback)
    return _apply_canvas(img, cfg), value, int(cfg.get("font_size", 160))


def render_item(lines, pick, cfg, rng, key: str, should_stop=None) -> tuple[Image.Image, dict]:
    # 纯云端渲染：所有字体都通过 UGI-API 出图，本地字库已彻底移除。
    # 成功出图必定进入服务端 call_log。
    base, used, size = _cloud_mask(lines, pick, cfg, rng, key, should_stop=should_stop)
    source = "ugi-api"
    return base.convert("RGBA"), {"source": source, "font_used": used,
                                  "width": base.width, "height": base.height,
                                  "font_size": size,
                                  "optical": round(size / max(1, int(cfg.get("font_size", 160))), 3)}


# --------------------------------------------------------------------------- work fonts

def matrix_work_records(cfg: dict, selector: FontSelector, channel: str,
                        log=None, skipped: list | None = None) -> list[dict]:
    """矩阵输出真正可用的 work-font 记录。

    纯云端架构下所有字体都走 UGI-API，无需校验本地字体文件；
    直接返回当前选择的字体（接口参数 log / skipped / channel 保留兼容）。
    """
    return selector.work_pool(channel)


def rank_fonts_by_tag(cfg: dict, tags: str, available: list[dict],
                      top_n: int = 12) -> list[dict]:
    """按「智能tag + 指定tag」从白名单可达字体里挑 top_n 个。

    ``/api/work-fonts``（界面「当前选择字体」）与 ``smart_tag`` 策略共用这一
    个口径，保证界面看到的字体就是实际出图的字体。顺序：tag 索引精确命中 →
    同系列映射 → 按相关度补齐；tag 全未命中时也不空手，按目录顺序取前 N。
    """
    top_n = max(1, int(top_n or 5))
    if not available:
        return []
    tags = " ".join(split_tags([input_tags(tags or "")]))
    if not tags:
        return list(available[:top_n])
    pool = pools_from_config(cfg)
    out: list[dict] = []
    seen: set[tuple] = set()

    def add(rows) -> bool:
        for r in rows:
            key = (str(r.get("source") or ""), str(r.get("value") or ""))
            if key not in seen:
                seen.add(key)
                out.append(r)
            if len(out) >= top_n:
                return True
        return False

    try:
        matched = pool.match(tags, top_n=max(top_n * 4, 40))
        if add(pool.resolve_to_available(matched.get("fonts") or [], available,
                                         limit=top_n, tags=tags)):
            return out
        add(pool.rank_available(tags, available, len(available)))
    except Exception:  # noqa: BLE001 - tag 池异常不该阻断出图
        pass
    return (out or list(available[:top_n]))[:top_n]


def manual_font_ids(cfg: dict) -> set[str]:
    """字库池「手动加入」的字体 id —— 权限最高，任何自动同步 / 策略都不能剔除。

    同时保留原始 value 与归一化 id：配置里的字体名可能带路径 / 扩展名 /
    大小写差异，两种都收进来才能稳定命中。
    """
    out: set[str] = set()
    for v in (cfg.get("manual_fonts") or []):
        raw = str(v).strip()
        if not raw:
            continue
        out.add(raw)
        out.add(norm_font_id(raw))
    return out


def matrix_font_plan(cfg: dict, selector: FontSelector, channel: str,
                     text: str = "", log=None, skipped: list | None = None,
                     rng: random.Random | None = None) -> dict:
    """按「字体策略」把「当前选择字体」展开成本次要出的字体序列。

    v2 口径：生成恒为「当前文本行」× 字体序列，每个字体各 1 张 mask。
    三种策略都出「当前选择字体」全集，区别只在顺序与自动重算时机：

      smart_tag -- 默认。其余字体按「智能tag + 指定tag」相关度排序，切行时自动重算
      random    -- 其余字体随机打乱，每次生成顺序不同
      specified -- 全部保持当前顺序，不做自动重算

    **手动加入权限最高**：字库池「加入 →」的字体（``cfg.manual_fonts``）恒置顶、
    恒出图。以前 smart_tag 从整个白名单另挑一批、random 只抽 ``tag_top_n`` 个，
    手动加入的（尤其是与 tag 无关的）字体因此连出图都会被漏掉。

    返回 ``{"records", "mode", "note"}``；``records`` 为空时由上层报错。
    """
    rng = rng or random.Random()
    work = matrix_work_records(cfg, selector, channel, log, skipped)
    mode = str(cfg.get("font_mode") or "smart_tag")
    if mode not in FONT_MODES:
        mode = "smart_tag"
    if not work:
        return {"records": [], "mode": mode, "note": "当前选择字体为空"}
    try:
        top_n = max(1, int(cfg.get("tag_top_n") or 5))
    except (TypeError, ValueError):
        top_n = 12

    manual = manual_font_ids(cfg)

    def is_pinned(r: dict) -> bool:
        v = str(r.get("value") or "")
        return v in manual or norm_font_id(v) in manual

    pinned = [r for r in work if is_pinned(r)]
    rest = [r for r in work if not is_pinned(r)]
    pin_note = f"手动加入 {len(pinned)} 个优先保留" if pinned else "无手动加入"

    if mode == "specified":
        records = pinned + rest
        return {"records": records, "mode": mode,
                "note": f"指定：{len(records)} 个当前选择字体，每个各 1 张；{pin_note}"}

    if mode == "smart_tag":
        tags = " ".join(split_tags([input_tags(cfg.get("smart_tag") or "")]))
        if not tags:
            tags = str(text or "").strip()      # 没填 tag 时用当前文本行兜底
        # 与 /api/work-fonts 共用同一套挑选口径，但只用它给「非手动」字体排序，
        # 不再从白名单另挑一批，保证界面所见（含手动加入）即出图所用。
        full = list(catalog.get_catalog().get("merged") or work)
        ranked = rank_fonts_by_tag(cfg, tags, full, min(len(full) or top_n, 200))
        order = {norm_font_id(str(r.get("value") or "")): i
                 for i, r in enumerate(ranked)}
        rest_sorted = sorted(
            rest, key=lambda r: order.get(
                norm_font_id(str(r.get("value") or "")), 9999))
        records = pinned + rest_sorted
        return {"records": records, "mode": mode,
                "note": f"智能tag「{tags}」：{pin_note}，其余 {len(rest)} 个按 tag "
                        f"相关度排序，共 {len(records)} 张"}

    if mode == "random":
        records = pinned + rng.sample(rest, len(rest))
        return {"records": records, "mode": mode,
                "note": f"随机：{pin_note}，其余 {len(rest)} 个打乱顺序，共 {len(records)} 张"}

    # 未知策略已在上面归一到 smart_tag；这里兜底不丢字体
    return {"records": pinned + rest, "mode": mode,
            "note": f"{mode}：{len(work)} 个当前选择字体，每个各 1 张；{pin_note}"}

# --------------------------------------------------------------------------- batch

def _mask_key(key: str) -> str:
    k = str(key or "")
    if len(k) <= 10:
        return k or "-"
    # 只留 ASCII：这段会进 URL，中文标点 / 星号都会被百分号编码成一串乱码
    return k[:6] + "xxxx" + k[-4:]


def _api_command(pick: dict, text: str, cfg: dict, key: str, font_value: str) -> str:
    """debug 模式用：给出这一张图对应的 **ugi 命令行**（可复制复现）。

    按长期约定：日志里云端命令优先展示成 ugi 命令行（Key 打码），
    底层真实 curl/URL 仅作为 ``[实际请求]`` 附在下一行，接口地址不变。
    真实出图请求不经过这里（见 ugi_api / truetype_api），故改这里不影响渲染。
    """
    api = cfg.get("api") or {}
    ep = str(api.get("ugi_endpoint") or "")
    if not ep:
        return ""
    # 服务端 f 参数不带扩展名：zw.CLAY3_002F.zip -> zw.CLAY3_002F
    _fname = os.path.basename(str(font_value or "").replace("\\", "/"))
    _fname = os.path.splitext(_fname)[0] or str(pick.get("font_label") or "")
    fmt = str(api.get("ugi_output_format") or "file")

    def _sh(v):
        return '"' + str(v).replace('"', '\\"') + '"'

    # 主展示：ugi 命令，Key 打码
    parts = ["ugi render", "--text " + _sh(text), "--font " + _sh(_fname),
             "--format " + _sh(fmt)]
    if key:
        parts.append("--key " + _sh(_mask_key(key)))
    cmd = " ".join(parts)

    # 底层真实请求（完整 Key，URL 形式）——接口地址不变，仅供复制排查
    q = {"f": _fname, "t": text, "o": fmt,
         "g": int(cfg.get("char_gap") or 0), "k": str(key or "")}
    real = f"{ep}?{urlencode(q, safe='')}"
    return cmd + "\n  [实际请求] " + real


def _gap_sleep(seconds: float, should_stop=None) -> bool:
    """可打断的间隔睡眠：返回 False 表示期间收到了结束请求。

    直接 ``time.sleep(0.1)`` 会让「结束」最多晚 100ms，看起来像按钮没反应；
    这里切成 30ms 一片，逐片检查取消位。
    """
    end = time.time() + max(0.0, float(seconds or 0))
    while True:
        left = end - time.time()
        if left <= 0:
            return True
        if should_stop and should_stop():
            return False
        time.sleep(min(0.03, left))


def _classify_auth_error(exc) -> str:
    """把「Key 无效 / 没授权字体 / 额度上限」这类失败和真正的缺字区分开。

    返回：``"key_invalid"`` Key 无效 / 停用 / 封禁；``"empty_scope"`` 套餐可用 0 套；
    ``"quota"`` 今日/本月额度上限；``""`` 其它（含空白 mask 这种真缺字）。
    """
    m = str(getattr(exc, "args", "") or "") + " " + str(getattr(exc, "body", "") or "")
    if "HTTP 401" in m or "API Key 无效" in m or "已停用" in m or "已被封禁" in m or "账号不存在" in m:
        return "key_invalid"
    if "HTTP 403" in m and ("可用 0 套" in m or "没有可用的字体套餐" in m or "0 套可用" in m):
        return "empty_scope"
    if "HTTP 429" in m or "已达上限" in m or "额度不足" in m or "今日调用" in m:
        return "quota"
    return ""


def batch_render(text: str, cfg: dict, out_dir: str | Path | None = None,
                 progress=None, logger=None, should_stop=None,
                 should_pause=None) -> dict:
    groups = parse_text(text)
    jobs = build_render_jobs(text, cfg)
    if not jobs:
        raise ValueError("文本框为空：请至少输入一行文字")
    out_root = Path(out_dir or cfg.get("output_dir") or DEFAULT_CONFIG["output_dir"])
    out_root.mkdir(parents=True, exist_ok=True)
    started = time.time()
    results, errors, notes = [], [], []
    failed_fonts: list[str] = []      # 结构化：出图失败 / 缺字的字体 value，供前端给替换建议
    done = 0
    used_names: set[str] = set()
    stopped = False
    auth_error = ""
    rng = random.Random()

    def log(msg):
        if logger:
            logger(msg)

    runtime = prepare_runtime(cfg)
    if should_stop and should_stop():
        return {"ok": False, "total": 0, "done": 0, "success": 0, "failed": 0,
                "stopped": True, "elapsed": round(time.time() - started, 2),
                "output_dir": str(out_root), "results": [], "errors": [],
                "skipped": [], "failed_fonts": [], "notes": ["启动阶段已收到结束请求"],
                "runtime": {}}
    cs = runtime["catalog_status"]
    ps = runtime["tag_pools"]
    log(f"运行时准备：白名单字库 {cs.get('whitelist_reachable', 0)} 套"
        f"（授权 {cs.get('whitelist_total', 0)} 套）· "
        f"tag-pools {ps.get('fonts', 0)} 字体 / {ps.get('unique_tags', 0)} 标签")
    for n in cs.get("notes", []):
        log("目录 · " + n)
    if ps.get("error"):
        log("tag-pools 警告：" + ps["error"])

    pools = pools_from_config(cfg)
    records = catalog.get_catalog().get("merged") or []
    selector = FontSelector(cfg, records, pools)
    tags_info = tags_for_text(text, topk=6, follow=bool(cfg.get("auto_tag_follow", True)))
    log(f"智能tag（首行「{tags_info['first_line']}」）：{tags_info['smart_tag']} "
        f"· 引擎 {tags_info['engine']}")

    key = effective_key(cfg)
    # 免费版白名单（该 key 在服务端 0 授权、本地已下载 UX 26 套）→ 出图走匿名免费额度，
    # 对应「免费版/新人 key 可出 26 款，无需服务端改动」。有真实授权的 key 不受影响。
    if key and (cfg.get("white_list") or {}).get("source") == "free":
        key = ""
    channel = str(cfg.get("channel") or "cloud")
    matrix = bool(cfg.get("render_matrix"))
    skipped: list[str] = []
    work_records: list[dict] = []
    font_plan = {"mode": "smart_tag", "note": ""}
    if matrix:
        # 字体策略在这里真正参与决策：决定本次用哪些字体、出几张
        font_plan = matrix_font_plan(cfg, selector, channel, text, log, skipped, rng)
        work_records = font_plan["records"]
        if not work_records:
            raise ValueError("work-fonts 为空或没有可用的字体文件，请先在左侧选择字体")
    tasks = [(j, rec) for j in jobs for rec in (work_records or [None])]
    total = len(tasks)
    modes = resolve_output_modes(cfg)
    log(f"按组输出：{len(groups)} 组 × "
        + " / ".join(OUTPUT_MODE_LABELS.get(m, m) for m in modes)
        + f" = {len(jobs)} 个输出单元"
        + (f" × {len(work_records)} 个字体 = {total} 张" if work_records
           else f" = {total} 张"))
    log(f"字体策略：{font_plan['mode']} · {font_plan['note']} · 通道：{channel} · "
        f"字距 {cfg.get('char_gap', 0)}px · 留边 {cfg.get('mask_margin', 3)}px · 光学校正 "
        f"{'开' if cfg.get('optical_fit', True) else '关'}")
    log(f"开始批量生成：{total} 张 → {out_root}")

    # 单张图间隔（秒）：相邻两张图之间固定等待，避免同一时刻密集请求云端 / 密集落盘。
    try:
        img_gap = max(0.0, float(cfg.get("font_interval", 0.1) or 0))
    except (TypeError, ValueError):
        img_gap = 0.1

    for job_no, (job, forced_font) in enumerate(tasks):
        cur_font = ""
        idx, lines = job["group"], job["lines"]
        if should_stop and should_stop():
            stopped = True
            log("已收到结束请求，提前结束")
            break
        if should_pause and should_pause():
            log("任务已中断（暂停），等待继续…")
            while should_pause and should_pause():
                if should_stop and should_stop():
                    stopped = True
                    break
                time.sleep(0.15)
            if stopped:
                log("暂停中收到结束请求，提前结束")
                break
            if should_stop and should_stop():
                # 点「结束」会同时清掉暂停位，暂停循环会「正常」退出，
                # 所以这里要再判一次，否则会白多出一张图。
                stopped = True
                log("暂停中收到结束请求，提前结束")
                break
            log("任务已继续")
        # 第一张不等；之后每张之间固定 0.1s。间隔用切片睡眠，
        # 点「结束」最多等 30ms 就生效，不必等这一觉睡完。
        if job_no > 0 and img_gap > 0 and not _gap_sleep(img_gap, should_stop):
            stopped = True
            log("已收到结束请求，提前结束")
            break
        label = " / ".join(l.strip() for l in lines)
        line_smart = (tags_info["lines"][idx]["smart_tag"]
                      if idx < len(tags_info["lines"]) else tags_info["smart_tag"])
        try:
            if forced_font is not None:
                plan = {"mode": font_plan["mode"], "tags": [], "notes": [],
                        "label": font_plan["mode"]}
                pick = {
                    "fonts": [forced_font],
                    "font_label": str(forced_font.get("name") or forced_font.get("stem")
                                      or forced_font.get("value") or "—"),
                    "font_value": str(forced_font.get("value") or ""),
                    "source": forced_font.get("source", channel),
                }
            else:
                plan = selector.plan(label, idx, smart_tag=line_smart)
                pick = selector.pick(plan, idx)
            cur_font = str(pick.get("font_value") or pick.get("font_label") or "")
            api_cmd = ""
            if cfg.get("debug_api"):
                api_cmd = _api_command(pick, label, cfg, key, cur_font)
            base, meta = render_item(lines, pick, cfg, rng, key,
                                     should_stop=should_stop)
            # 云端请求在用户点「结束」的瞬间返回：此时 base 已有图，但不应再落盘。
            # 渲染后、落盘前再判一次，避免「点了结束还多出一张」的观感。
            if should_stop and should_stop():
                stopped = True
                log("已收到结束请求，本张不落盘")
                break
            api_local = meta.get("source") != "ugi-api"
            if cfg.get("debug_api") and api_cmd:
                log(f"API  {api_cmd}" + ("   (本地渲染)" if api_local else ""))
            # 云端缺字时可能返回全透明图（不报错、但一个字都没有）：
            # 视为缺字失败，不落盘，交给前端按 tag + 白名单推荐替换字体。
            if base.convert("RGBA").getchannel("A").getbbox() is None:
                raise ValueError("云端返回空白 mask：该字体缺字或无法渲染这段文字")

            name_cfg = dict(cfg)
            tpl = str(cfg.get("filename") or DEFAULT_CONFIG["filename"])
            if "{split}" not in tpl:
                tpl += "_{split}"
            name_cfg["filename"] = tpl
            name_cfg["_output_mode"] = job["mode"]
            fname = make_filename(name_cfg, job_no + 1, pick["font_label"],
                                  lines, used_names, ".png")
            target = out_root / fname
            # 新版本统一输出 1bit png；config 可设 mask_bits=32 回退 RGBA
            onebit = int(cfg.get("mask_bits", 1)) != 0
            rec = save_mask(base, target, onebit=onebit,
                            threshold=int(cfg.get("mask_threshold", 128) or 58))
            rec.update({"format": "PNG", "frames": 1, "font": pick["font_label"],
                        "text": label, "index": job_no + 1, "font_mode": plan["mode"],
                        "api_cmd": api_cmd, "api_local": api_local,
                        "tags": ",".join(plan["tags"]), "group": idx + 1,
                        "mode": job["mode"], "unit": job["unit"] + 1,
                        "mask_margin": int(cfg.get("mask_margin", 3)), **meta})
            results.append(rec)
            log(f"[{job_no + 1}/{total}] 第{idx + 1}组 · "
                f"{OUTPUT_MODE_LABELS.get(job['mode'], job['mode'])} · "
                f"{pick['font_label']} → {fname} ({rec['width']}×{rec['height']})")
        except truetype_api.RenderCancelled:
            # 在途云端请求收到「结束」：立刻收尾，不计为渲染失败
            stopped = True
            log("已收到结束请求，停止当前渲染")
            break
        except Exception as exc:  # noqa: BLE001
            kind = _classify_auth_error(exc)
            if kind:
                # Key 没授权字体 / 额度上限：整批都会同样失败，直接收尾，
                # 不把这些算进「缺字 / 不可用」（failed_fonts），给一句明确中文。
                if kind == "key_invalid":
                    auth_error = ("当前 Key 无效 / 已停用，无法生成。请在「API 设置 → 授权 Key」填"
                                  "有效 Key，或清除失效的 UGI_FONT_KEY 后重启（自动领一套免费 UX）。")
                elif kind == "empty_scope":
                    auth_error = ("当前 Key 没有授权任何字体（套餐可用 0 套）。多半是 Key 用错 / "
                                  "已失效——比如环境变量 UGI_FONT_KEY 指向了按次 Key。请在"
                                  "「API 设置」填有效 Key，或清除 UGI_FONT_KEY 让启动自动领免费 UX。")
                else:
                    auth_error = ("额度已达上限（今日 / 本月 0 剩余）。"
                                  "等北京时间 0 点重置，或到 http://z-w.vip 注册领卡 / 按字体数目、包月开通。")
                errors.append(f"[{job_no + 1}/{total}] {auth_error}（服务端：{exc}）")
                log(auth_error)
                break
            msg = f"[{job_no + 1}/{total}] 生成失败 {label}: {exc}"
            log(msg)
            errors.append(msg)
            # debug：失败时把「实际调用的完整命令 + 服务端原始 err」一起打出来，
            # 命令带完整 Key，可直接复制到浏览器 / Postman 复现 404 等问题。
            if cfg.get("debug_api"):
                fail_cmd = locals().get("api_cmd") or ""
                if fail_cmd:
                    log(f"API  {fail_cmd}")
                body = getattr(exc, "body", "") or ""
                if body:
                    log("ERR  " + body)
            if cur_font and cur_font not in failed_fonts:
                failed_fonts.append(cur_font)
        done += 1
        if progress:
            progress(done, total, label)

    elapsed = round(time.time() - started, 2)
    log(f"完成：成功 {len(results)} 张，失败 {len(errors)} 条，用时 {elapsed}s → {out_root}")
    if failed_fonts:
        log(f"缺字 / 不可用字体 {len(failed_fonts)} 个：{', '.join(failed_fonts[:8])}"
            + ("…" if len(failed_fonts) > 8 else ""))
    return {"ok": len(errors) == 0 and not stopped and not auth_error,
            "total": total, "done": done,
            "success": len(results), "failed": len(errors), "stopped": stopped,
            "auth_error": auth_error,
            "elapsed": elapsed, "output_dir": str(out_root),
            "results": results, "errors": errors, "skipped": skipped,
            "failed_fonts": failed_fonts, "notes": notes,
            "runtime": {"catalog": cs, "tag_pools": ps}}
