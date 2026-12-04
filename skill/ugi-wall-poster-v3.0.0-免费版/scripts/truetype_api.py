#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UGI-API (truetype REST) client for UGI Font Pro.

Standard parameters: o / s / d / tc / bc / c / f / t / key.
The Pro edition always sends ``d=ltr`` (排版方向 removed from the UI) and
passes the configured Key (default ``ugi-free-2026-12-12``). If a Key is
rejected by the server, the catalogue call silently retries with an empty Key
and finally falls back to the built-in offline list -- startup never blocks.

The service returns an opaque PNG; :func:`to_white_mask` rebuilds a strict
32-bit RGBA, pure-white-glyph, alpha=0 background mask.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

from ugi_core import hex_to_rgb, BUILTIN_KEY, crop_to_ink, effective_key

# v2：三个入口由 ugi_api 统一维护（与服务端 config.API_BASE_URLS 一致）。
# 这里只做「没传 endpoint 时用哪个」的兜底：优先 config.api.ugi_endpoint，
# 其次当前探测可用的入口，最后才是内置第一个。
from ugi_api import DEFAULT_BASE_URLS, api_root, base_candidates, clean_base

UGI_STANDARD_URL = "http://z-w.vip"
# DEFAULT_BASE_URLS[0] 现在是站点根，渲染/清单要补 /api
DEFAULT_ENDPOINT = DEFAULT_BASE_URLS[0] + "/api/ugi"
DEFAULT_LISTFONTS = DEFAULT_BASE_URLS[0] + "/api/listfonts"
DEFAULT_SIZE = 160
DEFAULT_TIMEOUT = 40
DIRECTION = "ltr"                  # fixed: no UI field in the Pro edition
DEFAULT_OUTPUT_FORMAT = "file"
DEFAULT_FG = "FFFFFF"
DEFAULT_BG = "000000"
DEFAULT_FONT = "CLAY3_黏土体系列/zw.CLAY3_001F"

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
RENDER_ERROR_MD5 = {"a6ee280fc4b82fc85029a53852efb81c"}
FALLBACK_FONTS = [
    DEFAULT_FONT,
    "CLAY4_粘土方系列/zw.CLAY4_001F",
    "LOSER9_屌丝粗系列/zw.LOSER9_001F",
    "zw.FAT4_003J",
    "zw.CLAY5_003J",
]
_FONT_CACHE: dict = {"url": "", "ts": 0.0, "data": None}
_CACHE_TTL = 300.0


class UgiApiError(Exception):
    """Human-readable Chinese error for the cloud channel.

    ``body`` 保存服务端原始响应文本（可能是中文/英文 JSON），供 debug 模式回显。
    """

    def __init__(self, message: str = "", body: str = ""):
        super().__init__(message)
        self.body = str(body or "")


class RenderCancelled(Exception):
    """渲染过程中收到「结束」信号——用于让上层立即收尾，不算作渲染失败。"""


def derive_listfonts(endpoint: str | None = None) -> str:
    e = str(endpoint or DEFAULT_ENDPOINT).strip()
    if not e:
        return DEFAULT_LISTFONTS
    if e.rstrip("/").endswith("/ugi"):
        return e.rstrip("/")[:-len("/ugi")] + "/listfonts"
    p = urllib.parse.urlsplit(e)
    return urllib.parse.urlunsplit((p.scheme, p.netloc, "/listfonts", "", ""))


def listfonts_candidates(url: str | None = None, cfg: dict | None = None) -> list[str]:
    """新版字体清单入口候选：主入口 → 当前 base → 配置/内置备用入口。

    旧版 ``ugiapi*.z-w.vip`` 与 ``/v1/*`` 已全部下线；这里只生成 ``<base>/api/listfonts``。
    主入口只返回缩水清单（部分网络只有 ~1700 套）时，调用方按候选顺序继续取备用。
    """
    primary = str(url or DEFAULT_LISTFONTS).strip() or DEFAULT_LISTFONTS
    out = [primary]
    try:
        bases = base_candidates(cfg or {})
    except Exception:  # noqa: BLE001
        bases = list(DEFAULT_BASE_URLS)
    # 配置里显式选中的 base 排到备用队列最前（探活切换后立即生效）。
    try:
        cur = clean_base(str(((cfg or {}).get("api") or {}).get("base_url") or ""))
        if cur:
            bases = [cur] + [b for b in bases if b != cur]
    except Exception:  # noqa: BLE001
        pass
    for b in bases:
        if not b:
            continue
        u = api_root(b) + "/listfonts"
        if u not in out:
            out.append(u)
    # 主入口可能是自定义路径，补它所在站点的标准 /api/listfonts 兜底。
    try:
        p = urllib.parse.urlsplit(primary)
        u = f"{p.scheme}://{p.netloc}/api/listfonts"
        if p.netloc and u not in out:
            out.append(u)
    except Exception:  # noqa: BLE001
        pass
    return out


def normalize_hex(value: str, default: str) -> str:
    v = str(value or default).strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", v):
        raise UgiApiError(f"颜色值不合法（应为 6 位 hex）：{value}")
    return v.upper()


def _ssl_context(insecure: bool):
    if not insecure:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _http_get_ex(url: str, timeout: float, insecure: bool = False,
                 should_stop=None) -> tuple[int, str, bytes, dict]:
    """与 _http_get 相同，但额外回传响应头（用于读 X-UGI-Sim 等回执）。

    传入 ``should_stop``（无参可调用）时，请求放到守护线程里发，主线程以
    30ms 切片轮询：收到结束信号立即抛 :class:`RenderCancelled`，不必等满
    ``timeout`` 秒——这是「生成中能立刻中断」的关键。底层请求是 daemon，
    进程退出不会卡住；其结果无人接收也无害（服务端那张可能已扣次，符合
    「出了几张记几张」口径）。
    """
    def _do_request():
        req = urllib.request.Request(
            url, headers={"User-Agent": "UGI-Font-Pro/1.0 (+local skill)", "Accept": "*/*"})
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context(insecure)) as resp:
                return resp.status, resp.headers.get("Content-Type") or "", resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", "replace")[:2000]
            except Exception:
                detail = ""
            raise UgiApiError(f"UGI-API 返回 HTTP {exc.code}：{detail[:200] or exc.reason}",
                              body=detail) from exc
        except urllib.error.URLError as exc:
            raise UgiApiError(f"无法连接 UGI-API（{getattr(exc, 'reason', exc)}）") from exc
        except TimeoutError as exc:
            raise UgiApiError(f"UGI-API 请求超时（{timeout}s）") from exc
        except Exception as exc:  # noqa: BLE001
            raise UgiApiError(f"调用 UGI-API 失败：{exc}") from exc

    if should_stop is None:
        return _do_request()  # 无回调：保持原同步行为（自检 / 命令行 / probe 不受影响）

    import queue
    box: "queue.Queue" = queue.Queue(maxsize=1)

    def _worker():
        try:
            box.put(("ok", _do_request()))
        except BaseException as exc:  # noqa: BLE001 - 经队列交回主线程按原类型抛出
            box.put(("err", exc))

    threading.Thread(target=_worker, daemon=True).start()
    while True:
        if should_stop():
            raise RenderCancelled()
        try:
            kind, payload = box.get(timeout=0.03)
        except Exception:  # noqa: BLE001 - queue.Empty
            continue
        if kind == "err":
            raise payload
        return payload


def _http_get(url: str, timeout: float, insecure: bool = False) -> tuple[int, str, bytes]:
    """兼容旧签名：丢掉响应头，只回 (status, ctype, bytes)。"""
    status, ctype, raw, _headers = _http_get_ex(url, timeout, insecure)
    return status, ctype, raw


def _check_json_error(raw: bytes, ctype: str):
    if raw[:8] == PNG_MAGIC:
        return None
    if "json" not in ctype.lower() and not raw.lstrip().startswith((b"{", b'"')):
        return None
    try:
        value = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return None
    if isinstance(value, dict) and value.get("code") not in (None, 0, "0"):
        raw_text = raw.decode("utf-8", "replace")
        raise UgiApiError(f"UGI-API 返回错误 code={value.get('code')}：{value.get('msg') or '未提供说明'}",
                          body=raw_text)
    return value


def parse_image_response(raw: bytes, ctype: str) -> bytes:
    value = _check_json_error(raw, ctype)
    if value is None:
        if raw[:8] != PNG_MAGIC:
            head = raw[:120].decode("utf-8", "replace").replace("\n", " ")
            raise UgiApiError(f"UGI-API 返回的不是 PNG 图片：{head}")
        return raw
    blob = None
    if isinstance(value, str):
        blob = value
    elif isinstance(value, dict):
        # 新版统一壳：{"code":0,"msg":"ok","data":{...,"image_base64":"..."}}
        inner = value.get("data")
        holders = [inner, value] if isinstance(inner, dict) else [value]
        for holder in holders:
            for key in ("image_base64", "data", "image", "b64", "base64", "url"):
                v = holder.get(key)
                if isinstance(v, str) and (v.startswith("data:") or len(v) > 60):
                    blob = v
                    break
            if blob:
                break
    if not blob:
        raise UgiApiError(f"UGI-API 返回了非图片数据：{str(value)[:160]}")
    if "," in blob and blob.strip().startswith("data:"):
        blob = blob.split(",", 1)[1]
    try:
        decoded = base64.b64decode(blob, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise UgiApiError(f"UGI-API 返回的 base64 无法解码：{exc}") from exc
    if decoded[:8] != PNG_MAGIC:
        raise UgiApiError("UGI-API 的 base64 内容不是 PNG 图片")
    return decoded


def is_render_error(png: bytes) -> bool:
    return hashlib.md5(png).hexdigest() in RENDER_ERROR_MD5


def _split_font(value: str) -> dict:
    """把清单里的一条字体还原成 {value, group, name, ext}。

    **不猜格式**：/api/listfonts 里的 ``ttf`` 只是「字体名列表」的字段名，
    不是文件格式。云端没有下发任何格式字段，ext 仅当名字自带后缀时才非空。
    """
    raw = str(value or "").strip()
    group, name = raw.split("/", 1) if "/" in raw else ("默认", raw)
    suffix = ""
    low = name.lower()
    for cand in ("ttf", "otf", "ttc", "zip"):
        if low.endswith("." + cand):
            suffix = cand
            break
    return {"value": raw, "group": group, "name": name, "ext": suffix}


def fetch_fonts(endpoint: str | None = None, timeout: float = DEFAULT_TIMEOUT,
                key: str = "", refresh: bool = False, offline: bool = False,
                insecure: bool = False, expected_total: int = 0,
                cfg: dict | None = None) -> dict:
    """Download the cloud font catalogue from the first complete new-API entry.

    主入口可能因平台网络只回 1700 套；只要明显低于授权白名单，就按
    :func:`listfonts_candidates` 的顺序切到备用入口，取全量清单。
    """
    url = str(endpoint or DEFAULT_LISTFONTS).strip() or DEFAULT_LISTFONTS
    now = time.time()
    if (not refresh and not offline and _FONT_CACHE["data"] is not None
            and _FONT_CACHE["url"] == url and now - _FONT_CACHE["ts"] < _CACHE_TTL):
        return dict(_FONT_CACHE["data"], cached=True)
    if offline:
        return _offline_result(url)

    candidates = listfonts_candidates(url, cfg)
    expected = max(0, int(expected_total or 0))
    # 授权 100 套以上才启用缩水判定；免费 26 套档按「有清单就收」。
    min_ok = max(8, int(expected * 0.8)) if expected >= 100 else 0
    last_error = ""
    short_rows: list[str] = []
    best: dict | None = None

    for idx, u in enumerate(candidates):
        attempts = [str(key or "").strip()]
        if attempts[0] and "" not in attempts:
            attempts.append("")
        for k in attempts:
            params = {"key": k} if k else {}
            full = u + ("?" + urllib.parse.urlencode(params) if params else "")
            try:
                _s, ctype, raw = _http_get(full, float(timeout), insecure)
                value = _check_json_error(raw, ctype)
                if not isinstance(value, dict):
                    raise UgiApiError("字体清单接口返回格式不正确（应为 JSON 对象）")
                data = value.get("data") or {}
                # 字段名只是清单里的分组键，不代表文件格式；统一按「字体名」收集。
                names: list[str] = []
                for field in ("ttf", "otf", "zip", "zip_fonts"):
                    names.extend(str(x) for x in (data.get(field) or []) if str(x).strip())
                records: list[dict] = []
                seen_values: set[str] = set()
                for item in names:
                    if item in seen_values:
                        continue
                    seen_values.add(item)
                    records.append(_split_font(item))
                if not records:
                    records = [_split_font(v) for v in FALLBACK_FONTS]
                groups: dict[str, list[str]] = {}
                src = data.get("ttf_groups") or {}
                if isinstance(src, dict) and src:
                    for g, items in src.items():
                        groups[str(g)] = [str(x) for x in items if str(x)]
                else:
                    for rec in records:
                        groups.setdefault(rec["group"], []).append(rec["name"])
                result = {
                    "ok": True, "endpoint": u,
                    "fonts": records,
                    "groups": {g: list(v) for g, v in groups.items()},
                    "total": len(records),
                    # 云端不提供格式信息，留空给上层；不要拿字段名冒充格式。
                    "formats": {},
                    "source": "UGI-API /api/listfonts",
                    "standard_url": UGI_STANDARD_URL,
                    "key_used": bool(k),
                    "fallback_used": bool(idx > 0 or short_rows),
                    "endpoint_candidates": list(candidates),
                    "expected_total": expected,
                    "cached": False,
                }
                if len(records) < min_ok:
                    short_rows.append(f"{u} 只回 {len(records)} 套（授权 {expected} 套）")
                    if best is None or len(records) > int(best.get("total") or 0):
                        best = result
                    break  # 缩水入口不值得再试空 Key，直接换备用
                if idx > 0 or short_rows:
                    why = "；".join(short_rows) or f"主入口 {candidates[0]} 不可用"
                    result["warning"] = (
                        f"字体清单主入口缩水/不可用（{why}），已改走 {u} 的 {len(records)} 套")
                _FONT_CACHE.update({"url": u, "ts": now, "data": result})
                return result
            except UgiApiError as exc:
                last_error = str(exc)
                continue

    if best is not None:
        best["warning"] = "；".join(short_rows) or "备用入口均不可用"
        return best
    result = _offline_result(url)
    result["warning"] = f"云端字体清单下载失败，已使用内置离线清单：{last_error}"
    result["endpoint_candidates"] = list(candidates)
    return result


def _offline_result(url: str) -> dict:
    return {"ok": True, "endpoint": url,
            "fonts": [_split_font(v) for v in FALLBACK_FONTS],
            "groups": {"内置离线清单": [_split_font(v)["name"] for v in FALLBACK_FONTS]},
            "total": len(FALLBACK_FONTS), "source": "内置离线清单（未联网）",
            "standard_url": UGI_STANDARD_URL, "key_used": False,
            "cached": False}


def clear_font_cache() -> None:
    _FONT_CACHE.update({"url": "", "ts": 0.0, "data": None})


def render_one(endpoint: str, text: str, font: str, *, size: int = DEFAULT_SIZE,
               fg: str = DEFAULT_FG, bg: str = DEFAULT_BG,
               output_format: str = DEFAULT_OUTPUT_FORMAT, key: str = "",
               timeout: float = DEFAULT_TIMEOUT, insecure: bool = False,
               category: str = "", sim: bool | None = None,
               should_stop=None) -> tuple[bytes, dict]:
    """一次 UGI-API 渲染调用。``d`` 固定 ltr（Pro 版规范）。

    ``sim`` 为缺字智能替补开关（v2.8）：``None`` 表示不显式传（服务端默认开），
    True/False 分别发 ``sim=1`` / ``sim=0``。返回结果 info 里带回 ``sim_used``
    （是否发生替补）与 ``X-UGI-Sim`` 回执，供上层日志/状态展示。
    """
    f = str(font or "").strip()
    if not f:
        raise UgiApiError("缺少字体名 f")
    if not str(text or "").strip():
        raise UgiApiError("缺少文本 t")
    if str(output_format) not in ("b64", "file"):
        raise UgiApiError("输出格式 o 只能是 b64 或 file")
    params = {
        "f": f, "t": str(text), "s": str(max(1, int(size))), "d": DIRECTION,
        "tc": normalize_hex(fg, DEFAULT_FG), "bc": normalize_hex(bg, DEFAULT_BG),
        "o": str(output_format),
    }
    if sim is not None:
        params["sim"] = "1" if sim else "0"
    if category:
        params["c"] = str(category)
    if key:
        params["key"] = str(key)
    url = str(endpoint or DEFAULT_ENDPOINT).strip() or DEFAULT_ENDPOINT
    full = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params, encoding="utf-8")
    _s, ctype, raw, headers = _http_get_ex(full, float(timeout), insecure,
                                           should_stop=should_stop)
    png = parse_image_response(raw, ctype)
    if is_render_error(png):
        raise UgiApiError(f"UGI-API 返回「渲染异常」图：字体「{f}」不存在或参数不被接受")
    with Image.open(io.BytesIO(png)) as im:
        info = {"width": im.width, "height": im.height, "mode": im.mode,
                "font": f, "text": str(text), "size": int(size),
                "direction": DIRECTION, "url": full}
    # v2.8 缺字智能替补回执：X-UGI-Sim 头 + sim_used/substituted 字段（如有）
    sim_hdr = ""
    for k, v in (headers or {}).items():
        if str(k).lower() == "x-ugi-sim":
            sim_hdr = str(v)
            break
    info["sim"] = None if sim is None else bool(sim)
    info["sim_header"] = sim_hdr
    info["sim_used"] = _parse_sim_used(sim_hdr)
    return png, info


def _parse_sim_used(header_value: str) -> bool | None:
    """把 X-UGI-Sim 回执归一成 bool：命中替补 True、未命中 False、无回执 None。

    服务端可能回 ``1/0``、``true/false``、``used/none`` 或一段说明文字，
    这里宽松识别；识别不出来时返回 None（不臆断），详情仍保留在 sim_header。
    """
    v = str(header_value or "").strip().lower()
    if not v:
        return None
    if v in ("1", "true", "yes", "used", "substituted", "hit", "on"):
        return True
    if v in ("0", "false", "no", "none", "miss", "off"):
        return False
    if "substituted" in v or "used" in v or "替补" in v:
        return True
    return None


def to_white_mask(png: bytes, fg: str = DEFAULT_FG, bg: str = DEFAULT_BG,
                  denoise: bool = True) -> tuple[bytes, dict]:
    """Rebuild a strict 32-bit RGBA white-mask from the opaque API image."""
    fg_rgb, bg_rgb = hex_to_rgb(normalize_hex(fg, DEFAULT_FG)), hex_to_rgb(normalize_hex(bg, DEFAULT_BG))

    def lum(rgb):
        r, g, b = rgb
        return 0.299 * r + 0.587 * g + 0.114 * b

    fg_l, bg_l = lum(fg_rgb), lum(bg_rgb)
    denom = fg_l - bg_l
    if abs(denom) < 1:
        raise UgiApiError("字色 tc 与底色 bc 太接近，无法提取透明度；请用白字黑底")
    table = []
    for v in range(256):
        a = max(0, min(255, round((v - bg_l) / denom * 255)))
        if denoise and a < 2:
            a = 0
        table.append(a)
    with Image.open(io.BytesIO(png)) as src:
        grey = src.convert("L")
        rgba = src.convert("RGBA")
    alpha = grey.point(table)
    mask = Image.new("RGBA", rgba.size, (255, 255, 255, 0))
    mask.putalpha(alpha)
    buf = io.BytesIO()
    mask.save(buf, format="PNG")
    lo, hi = alpha.getextrema()
    return buf.getvalue(), {"mode": "RGBA", "bits_per_pixel": 32,
                            "width": mask.width, "height": mask.height,
                            "alpha_min": lo, "alpha_max": hi, "bytes": len(buf.getvalue())}


DEFAULT_CHAR_GAP = 0            # 字距（px）默认 0；汉字/英文/标点混用切分有误差，不建议加大


def insert_char_gap(img: "Image.Image", text: str, gap: int = 0) -> "Image.Image":
    """按字符数把整行 mask 均分成字格，在相邻字格之间插入 ``gap`` px 透明列。

    UGI-API 的 ``t`` 一次接收整行文字，参数里没有字间距项；中文标题字按
    近似等宽排版（实测字号 160 时每字 ≈109px），因此本地切列插入即可，
    **不增加任何云端请求**。含换行时逐行处理再纵向拼回。
    """
    gap = max(0, int(gap or 0))
    lines = str(text or "").split("\n")
    counts = [len([c for c in line if not c.isspace()]) for line in lines]
    if gap <= 0 or sum(max(0, n - 1) for n in counts) <= 0:
        return img
    im = img.convert("RGBA")
    out_w = im.width + gap * sum(max(0, n - 1) for n in counts)
    out = Image.new("RGBA", (max(1, out_w), im.height), (255, 255, 255, 0))
    row_h = im.height / max(1, len(lines))
    for li, (line, n) in enumerate(zip(lines, counts)):
        y0 = int(round(li * row_h))
        y1 = int(round((li + 1) * row_h)) if li < len(lines) - 1 else im.height
        band = im.crop((0, y0, im.width, y1))
        if n <= 1:
            out.alpha_composite(band, (0, y0))
            continue
        bounds = [int(round(i * band.width / n)) for i in range(n + 1)]
        for i in range(n):
            piece = band.crop((bounds[i], 0, bounds[i + 1], band.height))
            out.alpha_composite(piece, (bounds[i] + i * gap, y0))
    return out


def render_mask(endpoint: str, text: str, font: str, cfg: dict,
                key: str = "", should_stop=None, explicit: bool = False) -> Image.Image:
    """云端通道 -> PIL RGBA text-mask（已按墨迹裁边并补安全边）。

    ``should_stop`` 可中断在途的云端请求（点「结束」时立即收尾）。

    ``explicit``：调用方明确指定了 Key 意向。默认 False 保持旧行为——传入空 Key 会
    回落 ``effective_key(cfg)``；置 True 时**严格使用传入的 key**，空串就按匿名走。
    用于「该 Key 在服务端 0 授权、白名单已回退免费档」时真正以匿名出图，
    避免 ``key or effective_key(cfg)`` 又把那把 0 授权 Key 加回来导致 403。
    """
    api = cfg.get("api") or {}
    # v2.8 缺字智能替补：配置里 ugi_sim 缺省视为开（与服务端默认 sim=1 一致）
    sim_val = api.get("ugi_sim", True)
    sim = None if sim_val is None else bool(sim_val)
    use_key = str(key or "") if explicit else (str(key or "") or effective_key(cfg))
    raw, _info = render_one(
        endpoint or str(api.get("ugi_endpoint") or DEFAULT_ENDPOINT),
        text, font,
        size=int(cfg.get("font_size") or DEFAULT_SIZE),
        fg=str(api.get("ugi_fg") or DEFAULT_FG),
        bg=str(api.get("ugi_bg") or DEFAULT_BG),
        output_format=str(api.get("ugi_output_format") or DEFAULT_OUTPUT_FORMAT),
        key=use_key,
        timeout=float(api.get("ugi_timeout") or DEFAULT_TIMEOUT),
        insecure=bool(api.get("ugi_insecure") or False),
        sim=sim,
        should_stop=should_stop)
    png, _spec = to_white_mask(raw, str(api.get("ugi_fg") or DEFAULT_FG),
                               str(api.get("ugi_bg") or DEFAULT_BG),
                               bool(api.get("ugi_denoise", True)))
    with Image.open(io.BytesIO(png)) as im:
        # 先紧贴墨迹（不加留边）→ 插入字距 → 最后统一精确补 mask_margin
        ink = crop_to_ink(im.convert("RGBA"), 0)
        gap = int(cfg.get("char_gap", DEFAULT_CHAR_GAP) or 0)
        ink = insert_char_gap(ink, text, gap)
        return crop_to_ink(ink, int(cfg.get("mask_margin", 3)))
