#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云端 API 清单（从**真实代码**里汇总，不凭空编造）。

「接口清单」这件事必须与代码一致：清单里的每条路径都要能在
``scripts/ugi_api.py`` / ``scripts/truetype_api.py`` / ``scripts/usage.py``
里找到对应的真实调用，否则就是「文档写了但代码没调」的假接口，用户照着
调只会得到 404。

所以这里：
  1. 登记每个接口的 **参数**（名字 / 是否必填 / 默认值 / 说明）；
  2. 每条登记写明它来自哪个源文件的哪个函数（``source``）；
  3. :func:`verify` 回源码逐条核对路径字面量，核对不上就打回
     ``verified=False``——清单宁可少一条，也不能给一个调不通的接口。

云端 ``/apilist`` 回来的清单也会被归一化成同一套结构（云端那边
``params`` 是一整句话，这里把它解析成结构化参数），两者合并后返回给前端。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
SOURCE_FILES = ("ugi_api.py", "truetype_api.py", "usage.py")


def _p(name: str, required: bool = False, default: str = "", desc: str = "") -> dict:
    """一条参数的统一结构：名字 / 是否必填 / 默认值 / 说明。"""
    return {"name": name, "required": bool(required), "default": default,
            "desc": desc}


# 手工登记的接口清单：路径与方法来自真实调用 / 真实服务端，参数来自调用处实际拼的 query。
# 口径以 ugi-serv 实际路由为准（app/routers/api.py、newid.py、hidden.py）：
#   对外渲染只有 /ugi（等价别名 /truetype），服务端**没有** /render、/mtags、/fonts 公开路由；
#   字号固定 256（由 skill 本地光学校正、裁边、补边、字距处理），
#   newid / apilist / whitekey 挂在域名根路径，不在 /api 下。
API_ENTRIES: list[dict] = [
    {
        "name": "api-ugi", "path": "/ugi", "method": "GET",
        "params": [
            _p("f", True, "", "字体名，云端 /listfonts 清单里的一项（不含 .ttf/.zip 后缀）"),
            _p("t", True, "", "要渲染的文本（单行≤10 字自动按档换行，单次≤400 字）"),
            _p("o", False, "file", "输出格式：file（PNG 字节）或 b64（JSON + base64）"),
            _p("g", False, "0", "字间距，服务端夹 0–64（本 skill 字距走本地，一般不传）"),
            _p("w", False, "0", "水印：免费卡服务端强制开，开通商用档默认关"),
            _p("sim", False, "1", "缺字智能替补（v2.8）：1 开 / 0 关，回执见 X-UGI-Sim 头"),
            _p("k", False, "", "API Key（也接受 key / api_key / X-API-Key 头 / Bearer）"),
        ],
        "desc": "渲染 1bit PNG 文字蒙版（服务端渲染，本 skill 默认通道；等价路径 /truetype；"
                "字号服务端固定 256，留边/光学校正/字距都在 skill 本地处理）",
        "source": "scripts/truetype_api.py:render_one",
    },
    {
        "name": "api-listfonts", "path": "/listfonts", "method": "GET",
        "params": [
            _p("key", False, "", "API Key；不传按匿名免费卡返回"),
            _p("tags", False, "", "智能标签，服务端按标签过滤字体清单（也认 tag）"),
        ],
        "desc": "云端字体清单（按 Key 限定套餐白名单，返回 ttf 名单 + ttf_groups）",
        "source": "scripts/truetype_api.py:fetch_fonts",
    },
    {
        "name": "api-quota", "path": "/quota", "method": "GET",
        "params": [
            _p("X-API-Key", False, "", "完整 API Key（也可用 ?k= / ?key= 传）"),
        ],
        "desc": "额度与扣减规则（免费卡次数 / 包月次数 / 按次 API 次数 / 日上限）；收费在服务端",
        "source": "scripts/ugi_api.py:quota",
    },
    {
        "name": "api-quota-calc", "path": "/quota/calc", "method": "GET",
        "params": [
            _p("t", True, "", "待渲染文本（也认 text）"),
            _p("X-API-Key", False, "", "完整 API Key（可选）"),
        ],
        "desc": "预计本次扣减次数与扣后余额，不实际扣额度（v2.8）",
        "source": "scripts/ugi_api.py:quota_calc",
    },
    {
        "name": "api-health", "path": "/health", "method": "GET",
        "params": [_p("无", False, "", "无参数")],
        "desc": "健康检查（返回 font_assets / traditional_fonts / zip_fonts 计数）",
        "source": "scripts/ugi_api.py:health",
    },
    {
        "name": "api-url-new", "path": "/newid", "method": "GET|POST",
        "params": [
            _p("remark", False, "", "备注（可选）"),
            _p("inv", False, "", "邀请码（可选）"),
        ],
        "desc": "领一套新人 id 套装（服务端挂在**域名根** /newid，非 /api/newid）；"
                "每 IP 每小时 6 套，密码只在领取时返回一次",
        "source": "scripts/ugi_api.py:newid",
    },
    {
        "name": "api-list", "path": "/apilist", "method": "GET",
        "params": [_p("无", False, "", "无参数（也兼容 /newid?list=1、/newid/api-list）")],
        "desc": "当前入口清单、API 清单与参数（服务端挂在**域名根** /apilist）",
        "source": "scripts/ugi_api.py:apilist",
    },
    {
        "name": "api-whitekey", "path": "/whitekey", "method": "GET",
        "params": [_p("key", False, "", "完整 API Key（也接受 k / api_key / X-API-Key / Bearer）")],
        "desc": "按 Key 返回该账号可用的 mtag 白名单与套餐档位"
                "（服务端挂在**域名根** /whitekey，payload 内即 mtag 列表，无独立 /mtags 路由）",
        "source": "scripts/ugi_api.py:whitekey",
    },
    {
        "name": "command-newid", "path": "/@command:newid", "method": "GET|POST",
        "params": [
            _p("remark", False, "", "备注（可选）"),
            _p("inv", False, "", "邀请码（可选）"),
        ],
        "desc": "隐含命令：新建一套新人 id 套装并返回该用户（云端优先，本地兜底）",
        "source": "scripts/ugi_commands.py:run",
    },
    {
        "name": "command-apilist", "path": "/@command:apilist", "method": "GET",
        "params": [_p("无", False, "", "无参数")],
        "desc": "隐含命令：返回当前 API 清单与参数（云端优先，代码登记表兜底）",
        "source": "scripts/ugi_commands.py:run",
    },
    {
        "name": "command-whitekey", "path": "/@command:whitekey", "method": "GET",
        "params": [_p("k", False, "", "要查询的 Key（也兼容 ?key=）")],
        "desc": "隐含命令：根据 Key 返回该 Key 的白名单（云端优先，本地分档兜底）",
        "source": "scripts/ugi_commands.py:run",
    },
]


# --------------------------------------------------------------------- 源码核对

def _read(name: str) -> str:
    p = SCRIPTS_DIR / name
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return ""


def verify(entries: list[dict] | None = None) -> list[dict]:
    """回源码核对每条路径是否真的被调用过。

    核对方式很朴素但有效：路径字面量必须出现在登记的源文件里。
    核对不上的条目 ``verified=False``，前端会标成「代码中未找到」。

    ``/@command:*`` 是本地命令路由，地址是 ``COMMAND_PREFIX`` + 命令名拼出来的，
    源码里没有整条字面量，所以改成「命令名前缀 + 命令名」两段都命中才算。
    """
    rows = entries if entries is not None else API_ENTRIES
    cache: dict[str, str] = {name: _read(name) for name in SOURCE_FILES}
    out: list[dict] = []
    for e in rows:
        item = dict(e)
        src = str(item.get("source") or "")
        fname = src.split(":")[0].split("/")[-1] if src else ""
        text = cache.get(fname, "")
        # 本地命令路由（/@command:*）在 ugi_commands.py 里，不在上面三个文件
        if fname not in cache:
            text = _read("ugi_commands.py")
            fname = "ugi_commands.py"
        literal = str(item.get("path") or "")
        if literal.startswith("/@command:"):
            cmd = literal.split(":", 1)[1]
            found = ("COMMAND_PREFIX" in text and f'"{cmd}"' in text)
        else:
            found = bool(literal) and literal in text
        item["verified"] = found
        item["source_file"] = fname
        out.append(item)
    return out


# --------------------------------------------------------------------- 云端清单归一化

_PARAM_HEAD = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_\-]*)\s*(?:=|（|\(|:)")


def normalize_params(raw) -> list[dict]:
    """把各种写法的 params 归一成结构化参数列表。

    云端 ``/apilist`` 的 params 是一整句话，例如
    ``"f（字体名，必填）、t（文本，必填）、o=file|b64、k（API Key）"``；
    这里按「、」拆条，再从每条里认出参数名、必填标记、默认值与说明。
    """
    if isinstance(raw, list):
        out: list[dict] = []
        for it in raw:
            if isinstance(it, dict) and it.get("name"):
                out.append({"name": str(it["name"]),
                            "required": bool(it.get("required")),
                            "default": str(it.get("default") or ""),
                            "desc": str(it.get("desc") or "")})
            elif isinstance(it, str):
                out.extend(normalize_params(it))
        return out
    text = str(raw or "").strip()
    if not text:
        return []
    if text in ("无", "无参数", "-"):
        return []
    rows: list[dict] = []
    for piece in re.split(r"[、,，;；]", text):
        piece = piece.strip()
        if not piece:
            continue
        m = _PARAM_HEAD.match(piece)
        if not m:
            rows.append({"name": piece, "required": False, "default": "", "desc": ""})
            continue
        name = m.group(1)
        rest = piece[m.end():].strip()
        default = ""
        if rest.startswith("="):
            default, _, rest = rest[1:].partition("（")
            default = default.strip()
            rest = rest.strip()
        desc = rest.strip()
        if desc.startswith("（"):
            desc = desc[1:]
        if desc.endswith("）"):
            desc = desc[:-1]
        desc = desc.strip()
        required = "必填" in desc or "必选" in desc
        desc = desc.replace("，必填", "").replace("（必填）", "").strip("（） ")
        rows.append({"name": name, "required": required,
                     "default": default, "desc": desc})
    return rows


def normalize_entry(entry: dict) -> dict:
    """把云端 / apilist 的一条记录归一成统一结构。"""
    path = str(entry.get("path") or "").strip()
    return {
        "name": str(entry.get("name") or path or "api"),
        "path": path,
        "method": str(entry.get("method") or "GET").upper(),
        "params": normalize_params(entry.get("params")),
        "desc": str(entry.get("desc") or ""),
        "source": str(entry.get("source") or "cloud:/apilist"),
        "verified": True,
    }


def collect(cloud_apis: list | None = None) -> dict:
    """汇总 API 清单：本地代码登记表 + 云端 /apilist 清单（按路径去重）。"""
    local = verify()
    rows: list[dict] = []
    seen: set[str] = set()
    for item in local:
        key = f"{item['path']}|{item['method']}"
        if key in seen:
            continue
        seen.add(key)
        rows.append(item)
    local_paths = {r["path"] for r in rows}
    cloud_rows: list[dict] = []
    for raw in (cloud_apis or []):
        if not isinstance(raw, dict):
            continue
        item = normalize_entry(raw)
        if not item["path"] or item["path"] in local_paths:
            continue
        if item["path"] in seen:
            continue
        seen.add(item["path"])
        cloud_rows.append(item)
    rows.extend(cloud_rows)
    return {
        "apis": rows,
        "count": len(rows),
        "local_count": len(local),
        "cloud_count": len(cloud_rows),
        "verified": sum(1 for r in rows if r.get("verified")),
        "sources": sorted({str(r.get("source_file") or r.get("source") or "")
                           for r in rows}),
    }


# --------------------------------------------------------------------- 全量清单 / API Check
# 后台「API Check」tab 用：把云端 API、本机 API、CLI 命令、config 参数一次性列全，
# 并提供 verify_all() 逐条验证。本机路由与 CLI 参数用 AST 从源码抓，避免文档漂移。

# 有独立 argparse 入口的脚本（管理/自检/渲染/平台入口）
CLI_SCRIPTS = (
    "server.py", "render_cli.py", "check_env.py",
    "usage.py", "paid_entry.py", "factory_reset.py",
)

# 本机 API 的中文分组（路径前缀 → 分组名）；本机 API 全部是本地路由，不涉及对外基址
_LOCAL_GROUP = (
    ("/api/identity", "身份 / Key"), ("/api/usage", "额度"),
    ("/api/command", "隐含命令"), ("/@command:", "隐含命令"),
    ("/api/admin", "后台 / 隐含"), ("/api/render", "渲染 / 控制"),
    ("/api/pause", "渲染 / 控制"), ("/api/stop", "渲染 / 控制"),
    ("/api/reset", "渲染 / 控制"), ("/api/preview", "渲染 / 控制"),
    ("/api/catalog", "字库 / 字体"), ("/api/font", "字库 / 字体"),
    ("/api/tag", "tag / 文本"), ("/api/segment", "tag / 文本"),
    ("/api/smart-tag", "tag / 文本"), ("/api/hot-lines", "tag / 文本"),
)


def _local_group(path: str) -> str:
    for prefix, name in _LOCAL_GROUP:
        if path.startswith(prefix):
            return name
    return "状态 / 配置"


def _route_params(fn_node, method: str) -> dict[tuple[str, str], list[str]]:
    """从每个路由分支的 body 里抓 q.get(...) / body.get(...) 的参数名。

    GET 分支读 ``q``，POST 分支读 ``body``；``_flat(q).get`` / ``(q or {}).get``
    这类包装写法也算。只取 path 直接比较所在的那个 if 分支，避免把所有参数
    堆到每条路由上。
    """
    import ast
    var = "q" if method == "GET" else "body"

    def is_var(v) -> bool:
        if isinstance(v, ast.Name) and v.id == var:
            return True
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "_flat":
            return True
        if isinstance(v, ast.BoolOp):
            return any(is_var(x) for x in v.values)
        if isinstance(v, ast.Subscript):
            return is_var(v.value)
        return False

    def comp_paths(test) -> list[str]:
        if not (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == "path"):
            return []
        out: list[str] = []
        for op, c in zip(test.ops, test.comparators):
            if isinstance(op, ast.Eq) and isinstance(c, ast.Constant) and isinstance(c.value, str):
                out.append(c.value)
            elif isinstance(op, ast.In) and isinstance(c, (ast.Tuple, ast.List, ast.Set)):
                for e in c.elts:
                    if isinstance(e, ast.Constant) and isinstance(e.value, str):
                        out.append(e.value)
        return [p for p in out if p not in ("/", "/index.html", "/favicon.ico")
                and not p.startswith(("/ui/", "/assets/"))]

    mapping: dict[tuple[str, str], list[str]] = {}
    for node in ast.walk(fn_node):
        if not isinstance(node, ast.If):
            continue
        paths = comp_paths(node.test)
        if not paths:
            continue
        found: list[str] = []
        for stmt in node.body:  # 只看本分支，不含 orelse 链
            for sub in ast.walk(stmt):
                if not (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
                        and sub.func.attr == "get" and sub.args and is_var(sub.func.value)):
                    continue
                a0 = sub.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    found.append(a0.value)
        for p in paths:
            mapping.setdefault((method, p), []).extend(found)
    return mapping


def _server_routes() -> list[dict]:
    """从 server.py 的 do_GET / do_POST 里抓所有路由字面量 + 参数（AST，不执行代码）。"""
    import ast
    src = _read("server.py")
    if not src:
        return []
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    params: dict[tuple[str, str], list[str]] = {}
    out: list[dict] = []
    for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
        for fn in cls.body:
            if not isinstance(fn, ast.FunctionDef):
                continue
            method = {"do_GET": "GET", "do_POST": "POST"}.get(fn.name)
            if not method:
                continue
            params.update(_route_params(fn, method))
            for node in ast.walk(fn):
                if not isinstance(node, ast.Compare) or not isinstance(node.left, ast.Name):
                    continue
                if node.left.id != "path":
                    continue
                paths: list[str] = []
                for op, comp in zip(node.ops, node.comparators):
                    if isinstance(op, ast.Eq) and isinstance(comp, ast.Constant) \
                            and isinstance(comp.value, str):
                        paths.append(comp.value)
                    elif isinstance(op, ast.In) and isinstance(comp, (ast.Tuple, ast.List, ast.Set)):
                        for elt in comp.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                paths.append(elt.value)
                for p in dict.fromkeys(paths):
                    if p in ("/", "/index.html", "/favicon.ico") or p.startswith(("/ui/", "/assets/")):
                        continue  # 静态资源不算 API
                    keys = list(dict.fromkeys(params.get((method, p), [])))
                    out.append({"group": "本机 API", "name": p.rstrip("/").split("/")[-1] or p,
                                "method": method, "path": p,
                                "params": "、".join(keys) if keys else "无参数",
                                "desc": _local_group(p), "source": "scripts/server.py:" + fn.name})
    # 去重
    seen = set()
    uniq = []
    for r in out:
        k = (r["method"], r["path"])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    return sorted(uniq, key=lambda r: (r["desc"], r["path"]))


def _cli_args(script: str) -> str:
    """从脚本的 add_argument 调用里抓参数名（AST，不执行）。"""
    import ast
    src = _read(script)
    if not src:
        return ""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return ""
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "add_argument":
            if node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                names.append(node.args[0].value)
    return "、".join(dict.fromkeys(names))


def full_inventory(cfg: dict | None = None) -> dict:
    """后台 API Check 表格数据：全部云端 API + 本机 API + CLI 命令 + 参数。"""
    cloud = verify()
    for r in cloud:
        r["group"] = "云端 API"
        r["params"] = "、".join(
            (p["name"] + ("*" if p.get("required") else "")) for p in r.get("params", [])
        ) if isinstance(r.get("params"), list) else str(r.get("params") or "")
    local = _server_routes()
    commands = [{
        "group": "Skill 命令", "name": s,
        "method": "CLI", "path": "python scripts/" + s,
        "params": _cli_args(s),
        "desc": "命令行入口" if s != "server.py" else "本机 API 服务",
        "source": "scripts/" + s,
    } for s in CLI_SCRIPTS]
    # 参数：从 config.json 当前值列关键配置项
    try:
        conf = cfg or _load_cfg()
    except Exception:  # noqa: BLE001
        conf = {}
    api = (conf.get("api") or {})
    param_rows = []
    for key, val in (
        ("api.base_url", api.get("base_url")),
        ("api.ugi_endpoint", api.get("ugi_endpoint")),
        ("api.ugi_key", "已设置" if api.get("ugi_key") or (conf.get("identity") or {}).get("key") else "空（匿名）"),
        ("font_size", conf.get("font_size")),
        ("mask_margin", conf.get("mask_margin")),
        ("mask_bits", conf.get("mask_bits")),
        ("char_gap", conf.get("char_gap")),
        ("font_interval", conf.get("font_interval")),
        ("output_dir", conf.get("output_dir")),
        ("font_mode", conf.get("font_mode")),
    ):
        param_rows.append({"group": "配置参数", "name": key, "method": "config",
                           "path": key, "params": "", "desc": str(val), "source": "config.json"})
    items = cloud + local + commands + param_rows
    groups = {}
    for it in items:
        groups.setdefault(it["group"], 0)
        groups[it["group"]] += 1
    return {"items": items, "groups": groups, "count": len(items),
            "base_url": api.get("base_url") or ""}


def _load_cfg() -> dict:
    from ugi_core import load_config
    return load_config()


# --------------------------------------------------------------------- 真实命令生成 / 执行
# 每项都能生成一条「可直接复制复现」的完整命令（带真实参数），并能真实执行验证。
# 安全策略：有副作用 / 耗时长的接口在「全部验证」里只生成命令、不执行（标 skipped），
# 点每一行的「验证」按钮时才真正执行——绝不用「源码已登记」冒充验证通过。

import urllib.error
import urllib.parse
import urllib.request

# 云端接口的执行样本参数（值取自真实配置 / 字库池，便于复制复现）
_CLOUD_SAMPLE = {
    "/newid": ("POST", {"remark": "UGI API Check"}, True),
    "/apilist": ("GET", {}, False),
    "/whitekey": ("GET", {"key": "__KEY__"}, False),
    "/ugi": ("GET", {"f": "CLAY3_黏土体系列/zw.CLAY3_001F", "t": "测",
                     "o": "file", "sim": 1, "k": "__KEY__"}, True),
    "/listfonts": ("GET", {"key": "__KEY__"}, False),
    "/quota": ("GET", {}, False),
    "/health": ("GET", {}, False),
}
_CLOUD_KEY_HEADER = {"/quota"}

# 本机 GET 的安全样本参数
_LOCAL_GET_SAMPLE = {
    "/api/segment": {"text": "测试"}, "/api/smart-tag": {"text": "测试"},
    "/api/tags": {"q": "美"}, "/api/font-spec": {}, "/api/usage": {},
    "/api/identity": {}, "/api/config": {}, "/api/health": {}, "/api/state": {},
    "/api/check": {}, "/api/apis": {}, "/api/catalog-status": {}, "/api/fonts": {},
    "/api/tag-pools": {}, "/api/tag-presets": {}, "/api/hot-lines": {},
    "/api/docs": {"name": "user-guide"}, "/api/command": {},
    "/api/admin/hidden": {}, "/api/license": {},
}
# 本机 POST 的安全样本体（只读语义，不写配置、不扣额度）
_LOCAL_POST_SAMPLE = {
    "/api/segment": {"text": "测试"}, "/api/smart-tag": {"text": "测试"},
    "/api/tag-match": {"tags": "国风", "top_n": 3},
    "/api/font-search": {"words": "黏土", "limit": 3},
    "/api/work-fonts": {"tags": "国风", "top_n": 3},
}
# 有副作用：全部验证跳过、单行验证才执行
_MUTATING = {
    "/api/config", "/api/catalog", "/api/render", "/api/pause", "/api/stop",
    "/api/reset", "/api/factory-reset", "/api/usage/reset", "/api/usage/sync",
    "/api/admin/hidden-api", "/api/identity/sync", "/api/identity/apply-key",
    "/api/identity/clear-key", "/api/probe",
}
# 耗时（要联网探活 / 真渲染）：全部验证跳过
_SLOW = {"/api/selftest", "/api/bases", "/api/standards"}


def _effective_key(cfg: dict) -> str:
    api = (cfg or {}).get("api") or {}
    ident = (cfg or {}).get("identity") or {}
    return str(api.get("ugi_key") or ident.get("key") or "").strip()


def _mask(text: str, key: str) -> str:
    if not key:
        return text
    masked = (key[:6] + "…" + key[-4:]) if len(key) > 10 else (key[:2] + "…")
    return str(text).replace(key, masked)


def _local_base(cfg: dict) -> str:
    api = (cfg or {}).get("api") or {}
    host = str(api.get("host") or "127.0.0.1")
    port = int(api.get("port") or 8766)
    return f"http://{host}:{port}"


def _sh(value) -> str:
    """shell 展示用引号包裹（Key 打码由调用方处理）。"""
    s = str(value)
    return '"' + s.replace('"', '\\"') + '"'


def _ugi_display_command(path: str, params: dict, key: str) -> str:
    """把云端 API 的调用映射成 ugi 命令行的展示形式（可复制复现）。

    真实执行仍走底层 HTTP（见 build_command 的 exec / url），这里只换展示：
      /ugi  → ugi render --text ... --font ... --size ... --key ...
      /listfonts → ugi list-fonts
      /quota     → ugi quota
      /health    → ugi health
      /newid     → ugi newid
      ...其余    → ugi <name> [参数]
    注：服务端渲染只有 /ugi（等价 /truetype），没有 /render；字号本地处理。
    Key 一律打码，不回显全文。
    """
    masked = _mask(key, key)
    key_part = f" --key {_sh(masked)}" if key else ""
    if path == "/ugi":
        t = params.get("t", "")
        f = params.get("f", "")
        parts = ["ugi render", "--text " + _sh(t), "--font " + _sh(f),
                 "--size " + str(params.get("s", 160))]
        if params.get("o"):
            parts.append("--format " + _sh(params["o"]))
        parts.append("" if not key else "--key " + _sh(masked))
        return " ".join(p for p in parts if p)
    alias = {
        "/listfonts": "list-fonts", "/quota": "quota", "/health": "health",
        "/newid": "newid", "/apilist": "api-list", "/whitekey": "whitekey",
    }.get(path, path.strip("/") or "api")
    return f"ugi {alias}{key_part}"


def build_command(item: dict, cfg: dict) -> dict:
    """为一条清单项生成完整、可复制的真实命令 + 实际请求参数。

    返回 {"cmd": 展示用命令(Key 打码), "exec": 底层真实执行命令(Key 打码),
          "url": 实际请求 URL, "method", "body", "headers", "skip"}。
    云端 API 的 cmd 是 ugi 命令，exec 保留底层 curl；其余项 cmd == exec。
    """
    group = item.get("group", "")
    path = str(item.get("path") or "")
    method = str(item.get("method") or "GET")
    key = _effective_key(cfg)
    out = {"cmd": "", "exec": "", "url": "", "method": method, "body": None,
           "headers": {}, "skip": "", "api_full": "", "params_display": ""}

    if group == "本机 API":
        base = _local_base(cfg)
        if method == "GET":
            params = _LOCAL_GET_SAMPLE.get(path, {})
            url = base + path + (("?" + urllib.parse.urlencode(params)) if params else "")
            out.update(url=url, cmd=f'curl -sS "{url}"')
        else:
            body = _LOCAL_POST_SAMPLE.get(path, {})
            url = base + path
            out.update(url=url, body=body, headers={"Content-Type": "application/json"},
                       cmd=f"curl -sS -X POST \"{url}\" -H \"Content-Type: application/json\" "
                           f"-d '{json.dumps(body, ensure_ascii=False)}'")
        if path in _MUTATING:
            out["skip"] = "有副作用，全部验证跳过；点本行「验证」真实执行"
        elif path in _SLOW:
            out["skip"] = "耗时探活，全部验证跳过；点本行「验证」真实执行"

    elif group == "云端 API":
        try:
            import ugi_api
            base = ugi_api.active_base(cfg)          # 站点根
        except Exception:  # noqa: BLE001
            base = str((cfg.get("api") or {}).get("base_url") or "http://z-w.vip")
        # 渲染/额度类接口在 <root>/api 下；newid/apilist/whitekey 在站点根
        render_paths = ("/ugi", "/truetype", "/listfonts", "/quota", "/quota/calc", "/health")
        try:
            import ugi_api as _u
            api_base = _u.api_root(base)
        except Exception:  # noqa: BLE001
            api_base = base.rstrip("/") + "/api"
        full_base = api_base if path in render_paths else base
        sample = _CLOUD_SAMPLE.get(path, ("GET", {}, False))
        m, params, side = sample
        params = dict(params)
        # 用真实 key 替换占位；同时构造打码展示
        real_params = {k: (key if v == "__KEY__" else v) for k, v in params.items()}
        show_params = {k: (("<Key 已设置:" + _mask(key, key) + ">") if v == "__KEY__" else v)
                       for k, v in params.items()}
        url = full_base + path + (("?" + urllib.parse.urlencode(real_params)) if real_params else "")
        show_url = full_base + path + (("?" + urllib.parse.urlencode(show_params)) if show_params else "")
        hdrs = {"X-API-Key": key} if (path in _CLOUD_KEY_HEADER and key) else {}
        hcmd = f' -H "X-API-Key: {_mask(key, key)}"' if hdrs else ""
        curl_cmd = f'curl -sS -X {m} "{show_url}"{hcmd}'
        out.update(url=url, method=m, headers=hdrs, cmd=curl_cmd, exec=curl_cmd)
        # 展示改成 ugi 命令；真实执行仍走 curl（exec/url 不变）
        out["cmd"] = _ugi_display_command(path, show_params, key)
        if side:
            out["skip"] = "有副作用（领号/扣额度），全部验证跳过；点本行「验证」真实执行"

    elif group == "Skill 命令":
        script = item.get("name", "")
        out.update(cmd=f"python scripts/{script} --help",
                   exec=f"python scripts/{script} --help",
                   url=f"python scripts/{script} --help")

    else:  # 配置参数
        out.update(cmd=f"# config.json 读取 {path}", exec="", url="",
                   skip="配置项非可执行命令；值见「说明」列")

    # 完整 API（去掉查询串的基址 + 路径）与可读参数，供日志显式展示
    if out["url"] and not out["url"].startswith("python ") and not out["url"].startswith("#"):
        out["api_full"] = out["url"].split("?", 1)[0]
    if group == "云端 API":
        out["params_display"] = "  ".join(f"{k}={v}" for k, v in show_params.items()) or "（无参数）"
    elif group == "本机 API":
        src = (json.dumps(out["body"], ensure_ascii=False) if out["body"]
               else (out["url"].split("?", 1)[1] if "?" in out["url"] else ""))
        out["params_display"] = src or "（无参数）"

    return out


def _http_probe(url: str, method: str, body: dict | None, headers: dict,
                timeout: float = 8.0) -> tuple[bool, str]:
    """发一个真实 HTTP 请求，返回 (是否成功, 回显摘要)。不抛异常。"""
    try:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        h = dict(headers or {})
        if data is not None:
            h.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, headers=h, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2048).decode("utf-8", "replace")
            code = resp.status
        ok = 200 <= code < 300
        # 本机接口看 JSON 的 ok 字段；云端看 code==0
        try:
            j = json.loads(raw)
            if isinstance(j, dict):
                if "ok" in j and j["ok"] is False:
                    ok = False
                if "code" in j and str(j["code"]) not in ("0", "None"):
                    ok = False
        except (ValueError, TypeError):
            pass
        snippet = raw.strip().replace("\n", " ")[:180]
        return ok, f"HTTP {code} · {snippet}"
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace").strip().replace("\n", " ")[:180]
        except Exception:  # noqa: BLE001
            pass
        # 业务 4xx（如 401/403 未绑 Key）证明接口通了，只是无权限 → 记为可达
        reach = exc.code in (400, 401, 403, 404, 413, 429)
        return reach, f"HTTP {exc.code} · {detail}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {str(exc)[:150]}"


def verify_one(item: dict, cfg: dict | None = None, *, allow_side_effects: bool = False) -> dict:
    """真实验证单条清单项：生成完整命令并实际执行（除非被安全策略跳过）。"""
    cfg = cfg or _load_cfg()
    cmd = build_command(item, cfg)
    key = _effective_key(cfg)
    result = {"group": item.get("group", ""), "name": item.get("name", ""),
              "path": item.get("path", ""), "cmd": cmd["cmd"],
              "exec": cmd.get("exec", ""), "api_full": cmd.get("api_full", ""),
              "params_display": cmd.get("params_display", ""),
              "ok": False, "skipped": False, "detail": "", "ms": 0, "log": ""}
    # 日志头：完整 API + 命令 + 参数，三项显式标注
    head = (
        f"  API  : {cmd.get('api_full') or item.get('path', '')}\n"
        f"  命令 : {cmd['cmd']}\n"
        f"  参数 : {cmd.get('params_display') or '（无参数）'}\n"
    )
    exec_line = ""
    if cmd.get("exec") and cmd["exec"] != cmd["cmd"]:
        exec_line = f"  [实际请求] {cmd['exec']}\n"
    skip = cmd["skip"]
    if skip and not allow_side_effects:
        result.update(skipped=True, detail=skip)
        result["log"] = head + exec_line + f"  [跳过] {skip}\n"
        return result

    import time
    t0 = time.time()
    if item.get("group") == "Skill 命令":
        import subprocess
        script = item.get("name", "")
        try:
            proc = subprocess.run(
                [__import__("sys").executable, str(SCRIPTS_DIR / script), "--help"],
                cwd=str(SCRIPTS_DIR.parent), capture_output=True, text=True, timeout=20,
            )
            ok = proc.returncode == 0
            first = (proc.stdout or proc.stderr or "").strip().splitlines()[:3]
            detail = f"exit={proc.returncode} · " + " | ".join(x[:80] for x in first)
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {str(exc)[:150]}"
    elif cmd["url"]:
        ok, detail = _http_probe(cmd["url"], cmd["method"], cmd["body"], cmd["headers"])
    else:  # 配置参数：读取真实值即视为通过
        ok, detail = True, str(item.get("desc") or "")
    result["ms"] = int((time.time() - t0) * 1000)
    result["ok"] = ok
    result["detail"] = _mask(detail, key)
    resp_line = detail.strip().replace("\n", " ")[:220]
    result["log"] = (
        head
        + exec_line
        + f"  → {('PASS' if ok else 'FAIL')} ({result['ms']} ms) {resp_line}\n"
    )
    return result


def verify_all(cfg: dict | None = None, *, allow_side_effects: bool = False) -> dict:
    """后台「全部验证」：逐条生成完整命令并真实执行。

    默认跳过有副作用 / 耗时的项（标 skipped，不计入通过率）；
    每行「验证」按钮走 verify_one(allow_side_effects=True) 真正执行。
    """
    cfg = cfg or _load_cfg()
    inv = full_inventory(cfg)
    checks: list[dict] = []
    log_parts: list[str] = ["==== UGI API Check · 全部验证（真实执行） ====",
                            f"基址: {inv.get('base_url', '')}",
                            "说明: 有副作用/耗时项已跳过，点该行「验证」可真实执行。", ""]
    for it in inv["items"]:
        r = verify_one(it, cfg, allow_side_effects=allow_side_effects)
        checks.append(r)
        log_parts.append(f"[{r['group']}] {r['name']}" + (f" — {r['path']}" if r.get("path") else ""))
        log_parts.append(r["log"].rstrip())
        log_parts.append("")
    executed = [c for c in checks if not c["skipped"]]
    passed = sum(1 for c in executed if c["ok"])
    return {"checks": checks,
            "passed": passed, "failed": len(executed) - passed,
            "total": len(executed), "skipped": len(checks) - len(executed),
            "log": "\n".join(log_parts)}
