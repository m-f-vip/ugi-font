#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UGI 服务端客户端（v2：对接 ugi-serv）。

这一层只做「怎么问服务端」，不含任何业务判断。路由口径以 ugi-serv 实际实现为准
（app/routers/api.py 前缀 /api；newid.py / hidden.py 挂域名根，不在 /api 下）：

  · 渲染         /api/ugi（等价 /api/truetype）—— 唯一对外渲染接口，
                 字号服务端固定 256，参数 f / t / o(file|b64) / g(字距0–64) / w(水印) / k / sim(默认1)
  · 字体清单     /api/listfonts
  · 额度         /api/quota、/api/quota/calc、/api/health
  · 隐含 API     /newid（领套装）、/apilist（清单）、/whitekey（按 key 取白名单）—— 域名根路径

服务端**没有** /render、/mtags、/fonts 公开路由：/render 那套「字号 / 留边 / 字距 /
光学校正」由 skill 本地实现（render_engine + truetype_api.render_mask），所以这里不再有
render_v1；白名单直接读 /whitekey 的 payload，不再降级到 /mtags。

设计取舍：客户端 base 固定为**站点根**（默认 http://z-w.vip，含两个内网穿透镜像候选）。
渲染/额度/清单接口相对站点根拼 ``/api``（active_base 给根，api_root 给 ``<根>/api``）；
newid / apilist / whitekey 直接拼站点根。clean_base 会把用户粘贴的 ``/api``、端点后缀、
``@command:`` 等一律归一回站点根。
"""
from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

# 对外站点根地址候选（默认含 z-w.vip 与两个内网穿透镜像，启动逐个探活自动选可用最快的）。
# 约定：base = 站点根；渲染/额度接口在它下面拼 ``/api/...``；
# newid / apilist / whitekey 直接拼站点根（与服务端 app/routers 挂载一致）。
DEFAULT_BASE_URLS = [
    "http://z-w.vip",
    "http://133023ip678th.vicp.fun",
    "http://8iblxx.cyj.8okm.com:30202",
]
API_SUBPATH = "/api"        # 渲染/额度接口相对站点根的这一层前缀

# 旧版入口（ugiapi.z-w.vip / ugiapi2.z-w.vip、/v1/*）已下线，不作为候选、不归一。
_LEGACY_BASE_TOKENS = ("ugiapi.z-w.vip", "ugiapi2.z-w.vip")

UA = "UGI-Font-Skill/2.0 (+local)"
DEFAULT_TIMEOUT = 15
_BASE_CACHE: dict = {"base": "", "ts": 0.0, "info": {}}
_BASE_TTL = 600.0        # 成功：认这个入口 10 分钟
_NEG_TTL = 15.0          # 失败：15 秒内别再挨个超时一遍


class ApiError(Exception):
    """给用户看的中文错误。"""

    def __init__(self, msg: str, code: int = 0):
        super().__init__(msg)
        self.msg = msg
        self.code = code


# --------------------------------------------------------------------- url 工具

def clean_base(url: str) -> str:
    """把带端点的地址统一还原成**站点根**（如 ``http://z-w.vip``）。

    负责：
      * 已下线的旧版域名（ugiapi / ugiapi2）直接丢弃，不再归一、不再当候选；
      * 用户误把某个端点整条粘进来时剥掉后缀，**连 ``/api`` 也剥**，得到站点根
        （渲染/额度接口再用 :func:`api_root` 补回 ``/api``）；
      * ``<base>@command:xxx`` 这种拼法还原成 base（命令部分由 ugi_commands 解析）。
    """
    u = str(url or "").strip().rstrip("/")
    if not u:
        return ""
    if not u.lower().startswith(("http://", "https://")):
        u = "http://" + u.lstrip("/")
    i = u.find("@command:")
    if i >= 0:
        u = u[:i].rstrip("/")
    u = u.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    # 旧版域名 / 旧版路径一律不认：避免把 ugiapi.z-w.vip 的缩水 fontlist 当新入口。
    if any(t in u.lower() for t in _LEGACY_BASE_TOKENS) or "/v1" in u.lower():
        return ""
    # 剥掉已知端点后缀（长的在前，循环处理）。含裸 /api，使 http://z-w.vip/api → 站点根。
    suffixes = ("/newid/api-list", "/newid/info", "/newid/list",
                "/api-list", "/newid", "/apilist", "/whitekey",
                "/ugi", "/truetype", "/listfonts", "/quota/calc", "/quota",
                "/health", "/mtags", "/fonts", "/render", "/api")
    while True:
        changed = False
        for suffix in suffixes:
            if u.lower().endswith(suffix):
                u = u[: -len(suffix)].rstrip("/")
                changed = True
                break
        if not changed:
            break
    return u.rstrip("/")


def api_root(base: str = "") -> str:
    """渲染/额度接口基址 = 站点根 + ``/api``（如 ``http://z-w.vip/api``）。"""
    b = clean_base(base)
    return (b + API_SUBPATH) if b else ""


def split_urls(raw) -> list[str]:
    """配置里可能是多行文本、列表或逗号串，统一成去重后的 base 列表。"""
    if isinstance(raw, (list, tuple)):
        items = [str(x) for x in raw]
    else:
        import re
        items = re.split(r"[\r\n,;，；]+", str(raw or ""))
    out: list[str] = []
    for it in items:
        b = clean_base(it)
        if b and b not in out:
            out.append(b)
    return out


def base_candidates(cfg: dict | None = None) -> list[str]:
    """配置里的入口优先；没配就用内置的唯一入口。"""
    api = (cfg or {}).get("api") or {}
    urls = split_urls(api.get("base_urls") or api.get("base_url") or "")
    return urls or list(DEFAULT_BASE_URLS)


def endpoint(cfg: dict | None, path: str, base: str = "") -> str:
    """拼出完整地址；base 为空时取配置里已记住的入口。"""
    b = clean_base(base) or clean_base(str(((cfg or {}).get("api") or {}).get("base_url") or ""))
    if not b:
        b = DEFAULT_BASE_URLS[0]
    return f"{b}{path}"


# --------------------------------------------------------------------- HTTP

def _ssl_ctx(insecure: bool):
    if not insecure:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _request(url: str, key: str = "", timeout: float = DEFAULT_TIMEOUT,
             insecure: bool = False, method: str = "GET", body: dict | None = None) -> tuple[int, str, bytes]:
    headers = {"User-Agent": UA, "Accept": "*/*"}
    if key:
        headers["X-API-Key"] = key
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, headers=headers, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=float(timeout), context=_ssl_ctx(insecure)) as resp:
            return resp.status, resp.headers.get("Content-Type") or "", resp.read()
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:  # noqa: BLE001
            detail = ""
        raise ApiError(f"HTTP {exc.code}：{detail or exc.reason}", exc.code) from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"连接失败（{getattr(exc, 'reason', exc)}）") from exc
    except TimeoutError as exc:
        raise ApiError(f"请求超时（{timeout}s）") from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(f"请求异常：{exc}") from exc


def _unwrap(raw: bytes, ctype: str):
    """统一 JSON 壳：{"code":0,"msg":"ok","data":...} → data。

    code != 0 视为业务失败，抛 ApiError（带服务端的 msg）。
    非 JSON 直接返回原文（二进制接口用不到这里）。
    """
    text = raw.decode("utf-8", "replace").strip()
    if not text.startswith(("{", "[")):
        raise ApiError(f"返回的不是 JSON：{text[:160]}")
    try:
        payload = json.loads(text)
    except ValueError as exc:
        raise ApiError(f"JSON 解析失败：{exc}") from exc
    if isinstance(payload, dict) and "code" in payload:
        code = payload.get("code")
        if str(code) not in ("0", "None"):
            raise ApiError(str(payload.get("msg") or f"服务端返回 code={code}"), int(code or 0) if str(code).isdigit() else 0)
        return payload.get("data")
    return payload


def get_json(url: str, key: str = "", timeout: float = DEFAULT_TIMEOUT, insecure: bool = False):
    _s, ctype, raw = _request(url, key=key, timeout=timeout, insecure=insecure)
    return _unwrap(raw, ctype)


def post_json(url: str, body: dict, key: str = "", timeout: float = DEFAULT_TIMEOUT,
              insecure: bool = False):
    _s, ctype, raw = _request(url, key=key, timeout=timeout, insecure=insecure,
                              method="POST", body=body)
    return _unwrap(raw, ctype)


# --------------------------------------------------------------------- 入口探测

def health(base: str, timeout: float = 6.0, insecure: bool = False) -> dict:
    """入口探活。``base`` 是站点根；只认新版 ``<base>/api/health``。"""
    last: Exception | None = None
    ar = api_root(base) or clean_base(base)
    if not ar:
        raise ApiError("入口无效（旧版域名已下线）")
    try:
        data = get_json(f"{ar}/health", timeout=timeout, insecure=insecure)
        return data if isinstance(data, dict) else {"status": "ok"}
    except ApiError as exc:
        last = exc
    raise last if last else ApiError("健康检查失败")


def probe(cfg: dict | None = None, force: bool = False, timeout: float = 6.0) -> dict:
    """依次探测入口，返回第一个可用的。

    结果缓存 10 分钟：一个会话里反复出图不该每次都探一遍；失败不缓存，
    下次调用会重新试（网络恢复后能自己接上）。
    """
    now = time.time()
    if not force and _BASE_CACHE["info"]:
        ttl = _BASE_TTL if _BASE_CACHE["base"] else _NEG_TTL
        if now - _BASE_CACHE["ts"] < ttl:
            return dict(_BASE_CACHE["info"], cached=True)

    api = (cfg or {}).get("api") or {}
    insecure = bool(api.get("ugi_insecure") or False)
    errors: list[str] = []
    for base in base_candidates(cfg):
        try:
            info = health(base, timeout=timeout, insecure=insecure)
            out = {"ok": True, "base_url": base, "health": info,
                   "tried": len(errors) + 1, "errors": errors, "cached": False}
            _BASE_CACHE.update({"base": base, "ts": now, "info": out})
            return out
        except ApiError as exc:
            errors.append(f"{base} → {exc.msg}")
    out = {"ok": False, "base_url": "", "health": {},
           "tried": len(errors), "errors": errors, "cached": False}
    _BASE_CACHE.update({"base": "", "ts": now, "info": out})
    return dict(out)


# 演示站（ugi 标准参考站）候选：独立域名优先，其余入口也能当演示站打开
DEFAULT_STANDARD_URLS = ["http://z-w.vip"]


def merge_standards(raw) -> list[str]:
    """演示站候选：用户给的在前面，内置的补齐。"""
    urls = split_urls(raw)
    for b in DEFAULT_STANDARD_URLS:
        if b not in urls:
            urls.append(b)
    return urls


def _site_alive(url: str, timeout: float = 4.0) -> tuple[bool, int, str]:
    """演示站探活：只要 HTTP 有响应就算活着（4xx 也只说明路径不对，不是站点挂了）。"""
    t0 = time.time()
    if not url.lower().startswith(("http://", "https://")):
        url = "http://" + url.lstrip("/")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA}, method="GET")
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx(False)) as resp:
            resp.read(256)
            return True, int((time.time() - t0) * 1000), f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return exc.code < 500, int((time.time() - t0) * 1000), f"HTTP {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return False, int((time.time() - t0) * 1000), str(exc)[:80]


def probe_sites(urls: list[str], timeout: float = 4.0) -> list[dict]:
    """并发探活一组站点，可用优先、延迟升序。"""
    import concurrent.futures as _fut

    def _one(u: str) -> dict:
        ok, ms, detail = _site_alive(u, timeout=timeout)
        return {"url": u, "ok": ok, "ms": ms, "detail": detail}

    urls = [u for u in dict.fromkeys(urls) if str(u).strip()]
    if not urls:
        return []
    with _fut.ThreadPoolExecutor(max_workers=min(8, len(urls))) as pool:
        rows = list(pool.map(_one, urls))
    rows.sort(key=lambda r: (0 if r["ok"] else 1, r["ms"]))
    return rows


def probe_standards(cfg: dict | None = None, timeout: float = 4.0) -> list[dict]:
    api = (cfg or {}).get("api") or {}
    cur = str(api.get("ugi_standard_url") or "").strip()
    return probe_sites(merge_standards(cur), timeout=timeout)


def merge_bases(raw) -> list[str]:
    """把用户给的 base 列表与内置入口合并去重，内置的永远保留在候选里。"""
    urls = split_urls(raw)
    for b in DEFAULT_BASE_URLS:
        if b not in urls:
            urls.append(b)
    return urls


def probe_all(cfg: dict | None = None, timeout: float = 4.0) -> list[dict]:
    """并发探测全部候选入口，返回按「可用优先、延迟升序」排好的列表。

    串行探测多个入口时最坏要等多次超时（十几秒），界面会像卡死。
    这里用线程并发，整体耗时 ≈ 单个超时；结果给下拉框标注「可用 / 超时」用。
    """
    import concurrent.futures as _fut

    api = (cfg or {}).get("api") or {}
    insecure = bool(api.get("ugi_insecure") or False)
    bases = base_candidates(cfg)

    def _one(b: str) -> dict:
        t0 = time.time()
        try:
            h = health(b, timeout=timeout, insecure=insecure)
            return {"url": b, "ok": True, "ms": int((time.time() - t0) * 1000),
                    "detail": str((h or {}).get("status") or "ok")}
        except ApiError as exc:
            return {"url": b, "ok": False, "ms": int((time.time() - t0) * 1000),
                    "detail": exc.msg[:120]}
        except Exception as exc:  # noqa: BLE001
            return {"url": b, "ok": False, "ms": int((time.time() - t0) * 1000),
                    "detail": str(exc)[:120]}

    with _fut.ThreadPoolExecutor(max_workers=min(8, max(1, len(bases)))) as pool:
        rows = list(pool.map(_one, bases))
    good = [r for r in rows if r["ok"]]
    bad = [r for r in rows if not r["ok"]]
    good.sort(key=lambda r: r["ms"])
    bad.sort(key=lambda r: r["ms"])
    return good + bad


def adopt_base(cfg: dict, base: str) -> dict:
    """把 base 写进配置，并同步推导三个派生地址（endpoint / listfonts / newid）。"""
    b = clean_base(base)          # 站点根，例如 http://z-w.vip
    if not b:
        return cfg
    api = cfg.setdefault("api", {})
    api["base_url"] = b
    ar = b + API_SUBPATH          # 渲染/额度层 http://z-w.vip/api
    api["ugi_endpoint"] = ar + "/ugi"
    api["ugi_listfonts"] = ar + "/listfonts"
    api["api_url_new"] = b + "/newid"   # 隐含接口在站点根
    urls = merge_bases(api.get("base_urls") or "")
    if b in urls:
        urls.remove(b)
    api["base_urls"] = "\n".join([b] + urls)
    _BASE_CACHE.update({"base": b, "ts": time.time(),
                        "info": {"ok": True, "base_url": b, "health": {},
                                 "tried": 1, "errors": [], "cached": False}})
    return cfg


def active_base(cfg: dict | None = None, force: bool = False) -> str:
    """当前可用入口；全都不通时退回配置里的第一个，让调用方自己拿到连接错误。"""
    info = probe(cfg, force=force)
    return info.get("base_url") or base_candidates(cfg)[0]


# --------------------------------------------------------------------- 隐含 API

def newid(cfg: dict | None = None, invite: str = "", remark: str = "UGI Skill",
          base: str = "") -> dict:
    """领一套新人 id：免费版测试账号 + 密码 + 免费版测试 Key。

    服务端返回 {id, uid, username, password, key, product, level, free_quota,
    api_base, api_list, api_base_urls, created_at}。密码只在此刻返回一次，
    拿不到就重新领一套即可（每个 IP 每小时 6 套）。
    """
    api = (cfg or {}).get("api") or {}
    insecure = bool(api.get("ugi_insecure") or False)
    timeout = float(api.get("cloud_timeout") or DEFAULT_TIMEOUT)
    b = clean_base(base) or clean_base(str(api.get("base_url") or "")) or active_base(cfg)
    url = f"{b}/newid"
    body = {"remark": remark}
    if invite:
        body["inv"] = invite
    try:
        data = post_json(url, body, timeout=timeout, insecure=insecure)
    except ApiError:
        # 少数部署只开了 GET
        q = {"remark": remark}
        if invite:
            q["inv"] = invite
        data = get_json(url + "?" + urllib.parse.urlencode(q), timeout=timeout, insecure=insecure)
    if not isinstance(data, dict) or not data.get("key"):
        raise ApiError(f"隐含 API 返回内容不完整：{str(data)[:200]}")
    data.setdefault("base_url", b)
    data.setdefault("source", "newid")
    return data


def apilist(cfg: dict | None = None, base: str = "") -> dict:
    """当前 API 清单与参数。

    路径在不同构建里有三种写法，按新到旧试；全都 404 就退回内置清单，
    保证「查 API 文档」这件事在任何服务端版本上都能给出答案。
    """
    api = (cfg or {}).get("api") or {}
    insecure = bool(api.get("ugi_insecure") or False)
    # 不做入口探测：把「读接口清单」做成毫秒级操作，探测留给集成测试。
    b = (clean_base(base) or clean_base(str(api.get("base_url") or ""))
         or base_candidates(cfg)[0])
    for path in ("/apilist", "/newid/api-list", "/newid?list=1"):
        try:
            data = get_json(f"{b}{path}", timeout=6, insecure=insecure)
            if isinstance(data, dict):
                data.setdefault("base_url", b)
                data["source"] = path
                return data
        except ApiError:
            continue
    return {"base_url": b, "source": "builtin", "apis": BUILTIN_APIS,
            "newid_api": f"{b}/newid", "api_list_api": f"{b}/apilist",
            "base_urls": base_candidates(cfg)}


def whitekey(cfg: dict | None = None, key: str = "", base: str = "") -> list[str]:
    """按 Key 取白名单（mtag 列表）。

    走 ``<root>/whitekey``（服务端挂在**域名根**，也认 ?key= / ?k= / X-API-Key），
    返回体 payload 内即 mtag 列表。服务端没有独立的 /mtags 公开路由。
    返回小写去重列表；一个都取不到时抛 ApiError，调用方回落到随包白名单。
    """
    api = (cfg or {}).get("api") or {}
    insecure = bool(api.get("ugi_insecure") or False)
    # 隐含命令 /whitekey 挂在**域名根**，不在 /api 前缀下。
    # active_base/clean_base 返回的是 http://z-w.vip/api，这里必须去掉 /api，
    # 否则会请求 http://z-w.vip/api/whitekey（404），白名单永远拉不到云端。
    b = clean_base(base) or active_base(cfg)
    root = urllib.parse.urlsplit(b)._replace(path="", query="", fragment="")
    root = urllib.parse.urlunsplit(root).rstrip("/")
    k = str(key or "").strip()
    errors: list[str] = []

    urls = [f"{root}/whitekey"]
    if k:
        urls.append(f"{root}/whitekey?" + urllib.parse.urlencode({"key": k}))
        urls.append(f"{root}/whitekey?" + urllib.parse.urlencode({"k": k}))
    for url in urls:
        try:
            data = get_json(url, key=k, timeout=15, insecure=insecure)
            tags = _tags_from(data)
            if tags:
                return tags
            errors.append(f"{url} → 没有白名单条目")
        except ApiError as exc:
            errors.append(f"{url} → {exc.msg}")

    # 服务端只有 /whitekey（域名根路径），payload 内即 mtag 列表；没有独立的 /mtags 公开路由。
    raise ApiError("服务端没有返回任何白名单条目（" + "；".join(errors) + "）")


def _tags_from(data) -> list[str]:
    """从各种外壳里掏 mtag 列表：list / {mtags:[]} / {mtag_list:[]} / [{mtag:..}]。"""
    items = data
    if isinstance(data, dict):
        for k in ("mtags", "mtag_list", "list", "fonts", "items"):
            if isinstance(data.get(k), list):
                items = data[k]
                break
        else:
            items = []
    out: list[str] = []
    if isinstance(items, list):
        for it in items:
            if isinstance(it, str):
                v = it
            elif isinstance(it, dict):
                v = it.get("mtag") or it.get("id") or it.get("name") or ""
            else:
                v = ""
            v = str(v).strip().lower()
            if v and v not in out:
                out.append(v)
    return out


def quota(cfg: dict | None = None, key: str = "") -> dict:
    """服务端额度快照（免费卡次数 / 包月次数 / 按次 API 次数 / 日上限）。走 ``<root>/api/quota``。"""
    api = (cfg or {}).get("api") or {}
    insecure = bool(api.get("ugi_insecure") or False)
    ar = api_root(active_base(cfg))
    data = get_json(f"{ar}/quota", key=str(key or ""), timeout=12, insecure=insecure)
    return data if isinstance(data, dict) else {}


def quota_calc(cfg: dict | None = None, text: str = "", key: str = "") -> dict:
    """预计扣减次数与扣后余额（``GET <root>/api/quota/calc?t=``，不实际扣额度）。

    返回服务端原文；失败时返回 ``{}`` 由调用方决定提示，不抛给用户。
    """
    api = (cfg or {}).get("api") or {}
    insecure = bool(api.get("ugi_insecure") or False)
    ar = api_root(active_base(cfg))
    url = f"{ar}/quota/calc?" + urllib.parse.urlencode({"t": str(text or "")}, encoding="utf-8")
    try:
        data = get_json(url, key=str(key or ""), timeout=12, insecure=insecure)
        return data if isinstance(data, dict) else {}
    except ApiError:
        return {}


# 注：服务端渲染只有 /ugi（等价 /truetype），没有 /render 公开路由，
# 也没有 /mtags、/fonts（admin/panel 内部另有，不对外）。旧版 render_v1/mtags/fonts_of
# 已删除——它们打的地址在服务端 404，且全仓库无调用方。


BUILTIN_APIS = [
    {"name": "api-url-new", "method": "GET|POST", "path": "/newid",
     "params": "inv（邀请码，可选）、remark（备注，可选）",
     "desc": "领一套新人 id 套装（服务端挂域名根 /newid）：免费版测试账号 + 密码 + Key"},
    {"name": "api-list", "method": "GET", "path": "/apilist",
     "params": "无（也支持 /newid?list=1、/newid/api-list）",
     "desc": "当前入口清单、API 清单与参数"},
    {"name": "api-whitekey", "method": "GET", "path": "/whitekey",
     "params": "key|k（完整 API Key，也认 X-API-Key / Bearer）",
     "desc": "按 Key 返回该账号可用的 mtag 白名单与套餐档位（服务端挂域名根 /whitekey）"},
    {"name": "ugi", "method": "GET", "path": "/ugi",
     "params": "f*、t*、o=file|b64、g(字距0–64)、w(水印)、sim(默认1)、k",
     "desc": "唯一对外渲染入口（等价别名 /truetype），本 skill 默认走这条；"
             "字号服务端固定 256，留边/光学校正/字距在 skill 本地处理"},
    {"name": "listfonts", "method": "GET", "path": "/listfonts",
     "params": "key、tags",
     "desc": "字体清单（按 Key 限定套餐白名单，返回 ttf 名单 + ttf_groups）"},
    {"name": "quota", "method": "GET", "path": "/quota",
     "params": "X-API-Key / k / key",
     "desc": "额度、套餐与扣减规则"},
    {"name": "quota-calc", "method": "GET", "path": "/quota/calc",
     "params": "t（待渲染文本，也认 text）、X-API-Key",
     "desc": "预计本次扣减次数与扣后余额（不实际扣额度）"},
    {"name": "health", "method": "GET", "path": "/health",
     "params": "无", "desc": "健康检查（返回字体资产计数）"},
  ]
# 注：服务端**没有** /render、/mtags、/fonts 公开路由（后两者仅 admin/panel 内部用）。
# 旧 BUILTIN_APIS 里的这三条已删，避免「文档列了但照着调 404」。
