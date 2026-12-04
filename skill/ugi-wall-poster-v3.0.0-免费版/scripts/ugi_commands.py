#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""隐含命令层：``<base-url>@command:xxx``。

三个命令只在超级后台的「隐含 api」页签出现，形式统一为
``<base-url>@command:newid`` / ``@command:apilist`` / ``@command:whitekey``：

  * ``@command:newid``    新建一套新人 id 套装并返回该用户
  * ``@command:apilist``  返回当前 API 清单与参数
  * ``@command:whitekey`` 根据 Key 返回该 Key 的白名单

**为什么要有这层**：命令名是「隐藏能力」的统一入口，云端认得就用云端的，
认不得就用本地的等价实现兜底，但**任何一步都不许静默失败**——拿不到就
把服务端原文与错误码带回去。

云端优先顺序：``<base>/@command:xxx``（命令形式）→ 云端原生路由
（``/newid``、``/apilist``、``/whitekey``）→ 本地兜底。

Key 处理原则：Key **不写日志、不回显全文**，返回里只给打码后的
``key_mask``（前 6 位 + 省略号 + 后 4 位）。
"""
from __future__ import annotations

import json
import time
import urllib.parse

import api_registry
import ugi_api

COMMAND_PREFIX = "@command:"
COMMANDS = ("newid", "apilist", "whitekey")

# 命令 → 云端原生路由（命令形式 404 时的降级路径）
NATIVE_ROUTES = {
    "newid": ("/newid",),
    "apilist": ("/apilist", "/newid/api-list"),
    "whitekey": ("/whitekey",),
}


def mask_key(key: str) -> str:
    """Key 打码：只保留头 6 位与尾 4 位，中间省略。

    Key 会被截图、被贴到第三方群里，所以任何回显都必须先过这里。
    """
    k = str(key or "").strip()
    if not k:
        return ""
    if len(k) <= 10:
        return k[:2] + "…" if len(k) > 2 else k
    return f"{k[:6]}…{k[-4:]}"


def split_command_url(url: str) -> tuple[str, str]:
    """把 ``<base>@command:xxx`` 拆成 ``(base, command)``。

    两种拼法都认：
      * ``http://host:port@command:newid``   —— 基址后面直接拼命令
      * ``http://host:port/@command:newid``  —— 命令当路径
    """
    s = str(url or "").strip()
    i = s.find(COMMAND_PREFIX)
    if i < 0:
        return "", ""
    base = s[:i].rstrip("/")
    rest = s[i + len(COMMAND_PREFIX):]
    cmd = rest.split("?", 1)[0].split("&", 1)[0].strip("/").strip()
    return base, cmd


def command_url(base: str, cmd: str) -> str:
    """展示用的命令地址：``<base>@command:<cmd>``。"""
    b = ugi_api.clean_base(base)
    return f"{b}{COMMAND_PREFIX}{cmd}"


def request_url(base: str, cmd: str) -> str:
    """真正发请求用的地址（命令当路径，避免 ``@`` 被当成 userinfo）。"""
    b = ugi_api.clean_base(base)
    return f"{b}/{COMMAND_PREFIX}{cmd}"


def _timeout(cfg: dict | None) -> float:
    api = (cfg or {}).get("api") or {}
    return float(api.get("cloud_timeout") or ugi_api.DEFAULT_TIMEOUT)


def _insecure(cfg: dict | None) -> bool:
    api = (cfg or {}).get("api") or {}
    return bool(api.get("ugi_insecure") or False)


def _try(urls: list[tuple[str, str]], *, key: str = "", body: dict | None = None,
         cfg: dict | None = None) -> tuple[dict | None, str, str, list[str]]:
    """依次尝试若干 (url, method)，返回第一个能解析出 JSON 的结果。

    失败原因逐条收集，最后一并返回给上层——命令失败时必须让人知道
    「到底试了什么、为什么不行」，不能只说一句「失败」。

    **错误信息里的 Key 一律打码**：URL 里带 ``?k=<key>``，原样回显等于
    把 Key 写进接口返回与日志。
    """
    errors: list[str] = []
    timeout = _timeout(cfg)
    insecure = _insecure(cfg)
    secret = str(key or "")
    masked = mask_key(secret)

    def _safe(text: str) -> str:
        if secret and len(secret) > 8:
            return text.replace(secret, masked)
        return text

    for url, method in urls:
        try:
            if method == "POST":
                data = ugi_api.post_json(url, body or {}, key=key,
                                         timeout=timeout, insecure=insecure)
            else:
                data = ugi_api.get_json(url, key=key, timeout=timeout,
                                        insecure=insecure)
            if isinstance(data, dict) and data:
                return data, _safe(url), method, errors
            errors.append(f"{method} {_safe(url)} → 返回内容为空")
        except ugi_api.ApiError as exc:
            errors.append(f"{method} {_safe(url)} → {_safe(exc.msg)}")
        except Exception as exc:  # noqa: BLE001 - 命令层不该因意外异常整体崩掉
            errors.append(f"{method} {_safe(url)} → {_safe(str(exc))}")
    return None, "", "", errors


# --------------------------------------------------------------------- newid

def newid(cfg: dict | None = None, *, base: str = "", remark: str = "",
          invite: str = "", cloud_only: bool = False) -> dict:
    """``@command:newid``：新建一套新人 id 套装并返回该用户。

    返回结构固定含：``username`` / ``password`` / ``key`` / ``level`` /
    ``source``（cloud 或 local），另附 ``id`` / ``uid`` / ``product`` 等
    服务端字段（云端给什么就带什么）。

    ``cloud_only=True`` 时**只**走云端的命令形式（不降级到云端原生路由、
    也不本地兜底）：用来回答「云端到底支不支持 @command:newid」，
    不支持就明确报错，不静默。
    """
    cfg = cfg or {}
    b = ugi_api.clean_base(base) or ugi_api.clean_base(
        str((cfg.get("api") or {}).get("base_url") or "")) or ugi_api.active_base(cfg)
    body = {"remark": remark or "UGI Skill"}
    if invite:
        body["inv"] = invite
    t0 = time.time()
    urls = [(request_url(b, "newid"), "GET"),
            (request_url(b, "newid"), "POST")]
    if not cloud_only:
        # 云端原生路由（同一个能力的两种写法），只在非严格模式下兜
        urls += [(f"{b}/newid", "GET"), (f"{b}/newid", "POST")]
    data, url, method, errors = _try(urls, body=body, cfg=cfg)

    # 云端命令形式不通，退到云端原生路由（同一个能力的两种写法）
    if not data and not cloud_only:
        try:
            data = ugi_api.newid(cfg, remark=remark, invite=invite, base=b)
            url, method = f"{b}/newid", "GET|POST"
        except ugi_api.ApiError as exc:
            errors.append(f"/newid → {exc.msg}")

    if isinstance(data, dict) and data.get("key"):
        out = dict(data)
        out.setdefault("username", "")
        out.setdefault("password", "")
        out.setdefault("level", "ux")
        out.setdefault("product", "UX 免费卡")
        out["source"] = "cloud"
        out["key_mask"] = mask_key(str(out.get("key") or ""))
        out["url"] = command_url(b, "newid")
        out["ms"] = int((time.time() - t0) * 1000)
        out["errors"] = errors
        return out

    if cloud_only:
        return {"ok": False, "code": 502, "source": "cloud",
                "msg": "云端不支持 @command:newid（也没有 /newid 原生路由）",
                "error": "云端不支持 @command:newid",
                "native_routes": list(NATIVE_ROUTES["newid"]),
                "url": command_url(b, "newid"),
                "ms": int((time.time() - t0) * 1000), "errors": errors}

    # 云端没有这套能力：本地兜底，生成一套可用的新人身份
    import identity
    local = identity.local_newid_bundle(cfg, reason="；".join(errors))
    local["url"] = command_url(b, "newid")
    local["ms"] = int((time.time() - t0) * 1000)
    local["errors"] = errors
    return local


# --------------------------------------------------------------------- apilist

def apilist(cfg: dict | None = None, *, base: str = "",
            cloud_only: bool = False) -> dict:
    """``@command:apilist``：返回当前 API 清单与参数。

    云端 ``/apilist`` 给的是它自己的清单，本地再补一份**从代码里核对过**
    的登记表；两者按路径去重后合并，每条统一成
    ``name / path / method / params / desc``。

    ``cloud_only=True`` 时只认云端那一份（用于回答「云端到底支不支持
    @command:apilist」），云端没有就明确报错。
    """
    cfg = cfg or {}
    b = ugi_api.clean_base(base) or ugi_api.clean_base(
        str((cfg.get("api") or {}).get("base_url") or "")) or ugi_api.active_base(cfg)
    t0 = time.time()
    urls = [(request_url(b, "apilist"), "GET")]
    if not cloud_only:
        for path in NATIVE_ROUTES["apilist"]:
            urls.append((f"{b}{path}", "GET"))
    data, url, method, errors = _try(urls, cfg=cfg)

    cloud_apis = []
    cloud_meta: dict = {}
    if isinstance(data, dict):
        cloud_meta = {k: v for k, v in data.items() if k != "apis"}
        cloud_apis = [x for x in (data.get("apis") or []) if isinstance(x, dict)]

    if cloud_only and not cloud_apis:
        return {"ok": False, "code": 502, "source": "cloud",
                "msg": "云端不支持 @command:apilist（也没有 /apilist 原生路由）",
                "error": "云端不支持 @command:apilist",
                "native_routes": list(NATIVE_ROUTES["apilist"]),
                "url": command_url(b, "apilist"),
                "ms": int((time.time() - t0) * 1000), "errors": errors}

    merged = api_registry.collect(cloud_apis)
    out = {
        "apis": merged["apis"],
        "count": merged["count"],
        "local_count": merged["local_count"],
        "cloud_count": merged["cloud_count"],
        "verified": merged["verified"],
        "sources": merged["sources"],
        "base_url": b,
        "source": "cloud" if cloud_apis else "local",
        "url": command_url(b, "apilist"),
        "ms": int((time.time() - t0) * 1000),
        "errors": errors,
    }
    if cloud_meta:
        out["cloud"] = cloud_meta
    return out


# --------------------------------------------------------------------- whitekey

def whitekey(cfg: dict | None = None, *, key: str = "", base: str = "",
             cloud_only: bool = False) -> dict:
    """``@command:whitekey``：根据 Key 返回该 Key 的白名单。

    档位识别顺序（服务端说了算，服务端不通才退回本地）：
      1. 服务端返回的 ``level`` / ``product``
      2. 服务端 ``/api/quota`` 的 ``level``
      3. 本地记录的「这个 Key 对应哪一档」
    """
    cfg = cfg or {}
    b = ugi_api.clean_base(base) or ugi_api.active_base(cfg)
    k = str(key or "").strip()
    t0 = time.time()
    q = urllib.parse.quote(k, safe="")
    urls = [(f"{request_url(b, 'whitekey')}?k={q}", "GET")]
    if not cloud_only:
        urls += [(f"{b}/whitekey?key={q}", "GET"), (f"{b}/whitekey?k={q}", "GET")]
    data, url, method, errors = _try(urls, key=k, cfg=cfg)

    if isinstance(data, dict):
        import identity
        tags = identity.tags_from_payload(data)
        level = identity.level_from_payload(data)
        product = str(data.get("product") or data.get("product_name") or "")
        if tags:
            return {
                "key_mask": mask_key(k) or str(data.get("key_mask") or ""),
                "level": level,
                "product": product,
                "count": len(tags),
                "mtag_list": tags,
                "source": "cloud",
                "whitelist_files": data.get("whitelist_files") or [],
                "url": command_url(b, "whitekey"),
                "ms": int((time.time() - t0) * 1000),
                "errors": errors,
            }

    if cloud_only:
        return {"ok": False, "code": 502, "source": "cloud",
                "msg": "云端不支持 @command:whitekey（也没有 /whitekey 原生路由）",
                "error": "云端不支持 @command:whitekey",
                "native_routes": list(NATIVE_ROUTES["whitekey"]),
                "url": command_url(b, "whitekey"),
                "ms": int((time.time() - t0) * 1000), "errors": errors}

    # 云端没有这套能力：本地按档位取随包白名单
    import identity
    local = identity.local_whitelist_for_key(cfg, k, reason="；".join(errors))
    local["url"] = command_url(b, "whitekey")
    local["ms"] = int((time.time() - t0) * 1000)
    local["errors"] = errors
    return local


# --------------------------------------------------------------------- 统一入口

def run(name: str, cfg: dict | None = None, *, key: str = "", base: str = "",
        remark: str = "", invite: str = "", cloud_only: bool = False) -> dict:
    """按命令名分发，返回统一的 ``{ok, code, msg, data}`` 结构。

    ``cloud_only=True``：只转发给云端的命令形式，云端不支持就返回
    明确的错误码（502），不静默降级——用来回答「云端到底支不支持」。
    """
    cmd = str(name or "").strip().lower()
    if cmd not in COMMANDS:
        return {"ok": False, "code": 400, "msg": f"未知隐含命令：{name}",
                "error": f"未知隐含命令：{name}",
                "data": {"commands": list(COMMANDS)}}
    if cmd == "newid":
        payload = newid(cfg, base=base, remark=remark, invite=invite,
                        cloud_only=cloud_only)
    elif cmd == "apilist":
        payload = apilist(cfg, base=base, cloud_only=cloud_only)
    else:
        payload = whitekey(cfg, key=key, base=base, cloud_only=cloud_only)
    if payload.get("ok") is False:
        return {"ok": False, "code": int(payload.get("code") or 502),
                "msg": str(payload.get("msg") or payload.get("error") or "命令失败"),
                "error": payload.get("error") or payload.get("msg") or "",
                "data": payload}
    return {"ok": True, "code": 0, "msg": "ok", "data": payload}
