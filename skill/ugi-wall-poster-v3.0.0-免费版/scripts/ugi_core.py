#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UGI Font — 配置、授权 Key、字体发现、文本拆组与 32 位透明 text-mask 渲染。

只依赖 Pillow。命令行与服务端共用这一个模块；本技能的唯一产物就是 text-mask。
"""
from __future__ import annotations

import json
import math
import os
import random
import re
import sys
import zipfile
from datetime import datetime
from functools import lru_cache
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
    PILLOW_OK = True
    PILLOW_ERROR = ""
except ImportError as exc:  # 保持可导入，check_env.py 才能提示并修复
    Image = ImageDraw = ImageFont = None  # type: ignore[assignment]
    PILLOW_OK = False
    PILLOW_ERROR = str(exc)

PILLOW_HINT = "缺少 Pillow 图像库。请运行: python -m pip install pillow 或 python scripts/check_env.py --install"

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = SKILL_DIR / "config.json"
ASSETS_DIR = SKILL_DIR / "assets"
FONT_EXTS = {".ttf", ".otf", ".ttc"}


def whitelist_path(name: str) -> Path:
    """定位分档白名单文件，兼容两种目录结构：

    * 上架包（仅支持两级目录）：``assets/whitelist_api.json``
    * 开发/安装目录（历史三级）：``assets/whitelist/whitelist_api.json``

    优先扁平结构，找不到再回退旧子目录；都不存在时返回扁平路径（便于报错/写入）。
    """
    flat = ASSETS_DIR / name
    if flat.is_file():
        return flat
    legacy = ASSETS_DIR / "whitelist" / name
    if legacy.is_file():
        return legacy
    return flat

# 本地图像字库：ugi-zdat/1 格式的 zip 包（内含逐字 1bit png 字形 + manifest）。
ZIP_FONT_EXTS = {".zip"}

BUILTIN_KEY = "ugi-free-2026-12-12"   # 仅旧版服务端自检用；新版走 /newid 领真 Key

# 对外站点根地址（可编辑下拉框候选，启动逐个探活自动选最快可用的）。
# 约定：base_url = 站点根，渲染/额度类接口在它下面拼 `/api/...`，
# 隐含接口 newid / apilist / whitekey 直接拼站点根（与服务端 app/routers 挂载一致）。
BASE_URLS = [
    "http://z-w.vip",
    "http://133023ip678th.vicp.fun",
    "http://8iblxx.cyj.8okm.com:30202",
]


def load_hot_lines() -> list[str]:
    """内置语句池，启动时默认全部载入文本框。"""
    p = ASSETS_DIR / "hot_lines.json"
    try:
        with p.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        lines = [str(x).strip() for x in (data.get("lines") or []) if str(x).strip()]
        if lines:
            return lines
    except (OSError, ValueError, AttributeError):
        pass
    return ["有人真心喜欢，就有人真心不喜欢", "UGI", "会挣钱的AGI"]


DEFAULT_CONFIG: dict = {
    "edition": "ugi-font",
    "product_tag": "ugi-font",      # 六档 SKU 标识；实际档位由 mtag 清单自动推断（见 usage.infer_tier）
    "api": {
        "host": "127.0.0.1",
        "port": 8766,
        "base": "/api",
        # 站点根地址候选（多行或列表均可，默认含 z-w.vip 与两个内网穿透镜像）。
        # 渲染/额度探 `<base>/api/health`，newid/apilist/whitekey 走 `<base>/...`。
        "base_urls": "\n".join(BASE_URLS),
        "base_url": BASE_URLS[0],
        # 隐含 API（站点根）：本地没有 identity.key 时启动会自动 GET/POST 这里领一套新人套装
        "api_url_new": BASE_URLS[0] + "/newid",
        # 渲染 / 清单（站点根 + /api），随 base_url 变化而变
        "ugi_endpoint": BASE_URLS[0] + "/api/ugi",
        "ugi_listfonts": BASE_URLS[0] + "/api/listfonts",
        "ugi_standard_url": BASE_URLS[0],
        "ugi_key": "",                  # 实际 Key 见 identity.key，这里只作兜底
        "key_history": [],              # 用过的 Key（界面下拉候选，最多 8 条）
        # 免费卡（ufree- 等）是否允许生成：True=走服务端免费额度、带水印可出图；
        # False=免费卡只读预览禁止生成（真正的空 Key 一律禁止）。默认放开，便于本地出图。
        "free_render": True,
        "ugi_fg": "FFFFFF",
        "ugi_bg": "000000",
        "ugi_output_format": "file",
        "ugi_timeout": 40,
        "ugi_insecure": False,
        "ugi_denoise": True,
        "ugi_sim": True,                # v2.8 缺字智能替补：默认开（sim=1）
        "auto_fetch_cloud": True,
        "cloud_timeout": 10,
    },
    # 身份套装：本地没有就用隐含 API /newid 领一套免费版测试号 + Key，写回这里
    "identity": {
        "id": "", "uid": "", "username": "", "password": "", "key": "",
        "product": "", "level": "", "base_url": "", "source": "", "fetched_at": 0,
    },
    # 白名单：默认随包 API 按次全字库（~4700 套）；有 Key 时从服务端下载并覆盖 assets/whitelist_usr.json
    "white_list": {"key": "", "count": 0, "synced_at": 0, "file": "", "source": "bundled"},
    "channel": "cloud",                 # v2 新架构：本地字库已移除，恒走 UGI-API 云通道
    "font_dir": "",                      # 本地字库已移除，不再扫描本机字体目录
    "output_dir": "d:\\ugi-out",
    "font_size": 160,                   # 字号 s：本地 / 云端共用这一个
    "font_interval": 0.1,               # 单张图间隔（秒）：相邻两张图之间固定等待
    "char_gap": 0,                      # 字距（px），默认 0；汉字/英文/标点混用切分有误差，不建议加大
    "mask_margin": 3,                   # 裁边后四周留边（px），保护「一」「丨」等细薄笔画
    "mask_bits": 1,                     # 输出位深：1 = 1bit png（新版本默认）；32 = RGBA
    "mask_threshold": 128,              # 转 1bit 的墨迹阈值
    "color": "#FFFFFF",
    "opacity": 255,
    "font_index": 0,
    "filename": "{index:03d}_{font}_{text}_{split}",
    "overwrite": True,
    "recursive_fonts": True,
    "selected_fonts": [],               # 与 work_fonts 始终同步
    "work_fonts": [],                   # 当前选择字体（真正参与渲染）
    "manual_fonts": [],                 # 字库池手动加入的字体（权限最高，自动同步不覆盖）
    "auto_work_fonts": True,            # 智能tag 变化时自动同步当前选择字体
    "current_text": load_hot_lines()[0],
    "current_segment": "",
    "text": "\n".join(load_hot_lines()),
    "text_source": "builtin",           # builtin = 载入内置语句池；custom = 用户自写
    "output_modes": ["single"],         # 只出单行文本
    "font_mode": "smart_tag",           # 默认策略：智能tag（jieba 分词 + 关键词提取 → tag 选字）
    "smart_tag": "",                    # 当前 tag：空格分隔，多 tag 为 OR
    "specified_fonts": [],
    "tag_top_n": 5,                       # v3：默认 3-5 组，按骨架差异拉开
    "tag_dimension_weight": True,
    "auto_tag_follow": True,
    # mtag 授权清单：留空 = 在 assets 下自动搜索 zwfnt26mtag*.dat 并按产品档次匹配。
    "tag_file": "",
    "optical_fit": True,                # 按基准的字面率做光学校正，同字号视觉一致
    "debug_api": False,                 # debug 模式：生成时把实际调用的 API 命令写进日志 / 结果
    # 本地字库（图像字库）由 assets/scfg.json 手动设定，仅限内部开发人员使用；
    # 配置存在与否不影响云通道，缺失时按内置默认路径处理。
}

FONT_MODES = ("smart_tag", "random", "specified")
FONT_MODE_LABELS = {
    "smart_tag": "智能tag模式",
    "random": "随机模式",
    "specified": "指定模式",
}


# --------------------------------------------------------------------------- config

def _norm_dir(value) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        return os.path.normpath(raw)
    except (OSError, ValueError):
        return raw


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> dict:
    """读 config.json，按默认值深合并，再套用 overrides。"""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    p = Path(path) if path else DEFAULT_CONFIG_PATH
    if p.exists():
        try:
            user = json.loads(p.read_text(encoding="utf-8"))
            for k, v in user.items():
                if k not in cfg:
                    continue
                if isinstance(v, dict) and isinstance(cfg[k], dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except (OSError, ValueError) as exc:
            raise ValueError(f"配置文件读取失败 {p}: {exc}") from exc
    if overrides:
        for k, v in overrides.items():
            if v is None or k not in cfg:
                continue
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    # 只有用户保存过自己的文本时才尊重已存内容，否则回落到内置语句池
    if cfg.get("text_source", "builtin") != "custom" or not str(cfg.get("text") or "").strip():
        cfg["text"] = "\n".join(load_hot_lines())
        cfg["text_source"] = "builtin"
    for k in ("font_dir", "output_dir"):
        cfg[k] = _norm_dir(cfg.get(k))
    # 云端方向恒为 ltr，不作为配置项
    cfg["api"].pop("ugi_direction", None)
    return cfg


def save_config(cfg: dict, path: str | Path | None = None) -> Path:
    p = Path(path) if path else DEFAULT_CONFIG_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = json.loads(json.dumps(cfg))
    clean.get("api", {}).pop("ugi_direction", None)
    for k in ("font_dir", "output_dir"):
        if k in clean:
            clean[k] = _norm_dir(clean[k])
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return p


def public_config(cfg: dict) -> dict:
    """返回给浏览器的副本，授权 Key 需要可见可改。"""
    return json.loads(json.dumps(cfg))


# ------------------------------------------------------------------- mtag / whitelist

# mtag 标签文件：5k 版本使用 assets/zw35mtag*.zip（包内为一个 JSON 标签清单）；
# 历史 .dat / .pkl / .json 继续兼容，但优先级最低。多份时按档次自动匹配。
MTAG_GLOBS = (
    "zw35mtag*.zip",
    "zwfnt26mtag*.dat",
    "zwfnt26mtag*.pkl",
    "zwfnt26mtag*.json",
)
MTAG_FALLBACK = ASSETS_DIR / "zw35mtag5k.zip"


def _mtag_tier_rank(name: str) -> int:
    """从标签文件名里读出档次规模数字（如 30x5000 -> 5000, list900 -> 900）。

    文件命名约定 ``zwfnt26mtag<系列>x<规模>.dat``：取最后一个连续数字段作为
    档次规模。读不到返回 0。档次规模越大排名越靠前，用于「匹配当前产品档次」。
    """
    import re as _re
    s = str(name or "").lower()
    # 新命名：zw35mtag5k.zip -> 5000（35 是系列号，不是档位）
    m = _re.search(r"(?:^|[^0-9])(\d{1,2})k(?:[^0-9]|$)", s)
    if m:
        return int(m.group(1)) * 1000
    # 旧命名：zwfnt26mtag30x5000.dat -> 5000
    m = _re.search(r"[x×](\d{2,5})", s)
    if m:
        return int(m.group(1))
    nums = [int(x) for x in _re.findall(r"(\d{2,5})", s)]
    return max(nums) if nums else 0


def match_mtag_for_tier(files: list[Path], tier: str | int | None = None) -> Path | None:
    """按当前产品档次从多份 mtag 候选里挑最贴合的一份。

    ``tier`` 可以是 SKU（``ugi-font5k`` / ``ugi-font1700``）、规模数字
    （5000 / 1700）或留空。规则：
      1. 能解析出档次规模时，优先取规模数字与目标最接近的文件；
      2. 目标规模与文件规模一致（含 5000 档的 5k 写法）优先；
      3. 只有一份时直接返回；都没有目标信息时取规模最大的那份。
    """
    if not files:
        return None
    if len(files) == 1:
        return files[0]
    s = str(tier or "").lower()
    want = None
    m = re.search(r"(\d{2,5})", s)
    if m:
        want = int(m.group(1))
    if want is None and s.isdigit():
        want = int(s)
    if "5k" in s:
        want = 5000
    if want is None:
        # 没给档次：取规模最大的（通常是最高档，信息最全）
        return sorted(files, key=lambda p: (-_mtag_tier_rank(p.name), p.name))[0]
    return sorted(files, key=lambda p: (abs(_mtag_tier_rank(p.name) - want), p.name))[0]


def resolve_tagfile(raw: str | Path | None = None) -> Path:
    """把配置里的 tag_file（相对 skill 根目录）解析成绝对路径。

    支持三种写法：
      1. 直接指向具体文件（``.zip`` / ``.dat`` / ``.pkl`` / ``.json``）；
      2. 指向**目录**：按档次从目录里挑一份 mtag 清单；
      3. **留空 / ``auto``**：在 assets 下自动搜索 ``zw35mtag*.zip``，
         并按当前产品档次匹配（这是 5k 版本的默认方式）。

    自动搜索优先级：``.zip`` > ``.dat`` > ``.pkl`` > ``.json``；同级内按档次匹配。
    """
    raw = str(raw or "").strip()
    # auto / 空：在 assets 下自动搜索
    if not raw or raw.lower() in ("auto", "assets", "assets/"):
        return _auto_tagfile()
    p = Path(raw)
    if not p.is_absolute():
        p = SKILL_DIR / p
    if p.is_dir():
        found = _find_mtags(p)
        if found:
            return match_mtag_for_tier(found, _current_tier_hint())
    return p


def _find_mtags(directory: Path) -> list[Path]:
    """在目录里找全部 mtag 候选，按 zip > dat > pkl > json 分组返回（保持组内顺序）。"""
    out: list[Path] = []
    for pattern in MTAG_GLOBS:
        out.extend(sorted(directory.glob(pattern)))
    return out


def _auto_tagfile() -> Path:
    """assets 下自动搜索 mtag 并匹配当前产品档次；找不到时回落默认路径。"""
    found = _find_mtags(ASSETS_DIR)
    if found:
        return match_mtag_for_tier(found, _current_tier_hint())
    return MTAG_FALLBACK


def _current_tier_hint() -> str:
    """当前产品档次提示：优先 config.json 的 product_tag / edition。"""
    try:
        cfgp = DEFAULT_CONFIG_PATH
        if cfgp.is_file():
            with cfgp.open("r", encoding="utf-8") as fh:
                cfg = json.load(fh)
            return str(cfg.get("product_tag") or cfg.get("edition") or "")
    except (OSError, ValueError):
        pass
    return ""


_MTAG_CACHE: dict[tuple, dict] = {}


def _read_mtag_zip(p: Path) -> dict:
    """从 ``zw35mtag*.zip`` 里取 JSON 清单。

    包内约定只有一个 JSON（如 ``zw35mtag5k.json``）；若存在多个，优先取与
    zip 同名者，否则取最大的那个，避免误读 README/小配置。
    """
    with zipfile.ZipFile(p) as zf:
        names = [n for n in zf.namelist()
                 if n.lower().endswith(".json") and not n.startswith("__MACOSX/")]
        if not names:
            raise ValueError(f"mtag zip 内没有 JSON: {p}")
        same = [n for n in names if Path(n).stem.lower() == p.stem.lower()]
        target = same[0] if same else sorted(
            names, key=lambda n: (-zf.getinfo(n).file_size, n))[0]
        data = json.loads(zf.read(target).decode("utf-8-sig"))
    return data if isinstance(data, dict) else {}


def load_mtag_raw(raw: str | Path | None = None) -> dict:
    """读取 mtag 授权清单原始结构（字体 id -> {维度: {cn_tag, en_tag}}）。

    5k 版本用 ``assets/zw35mtag*.zip``（包内 JSON）；历史 ``.dat`` / ``.pkl`` /
    ``.json`` 继续兼容。加载失败返回 ``{}`` 不抛异常。按 (路径, mtime, 大小) 缓存，
    避免 12MB 清单被重复解压解析。
    """
    p = resolve_tagfile(raw)
    if not p.is_file():
        return {}
    try:
        st = p.stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
        cached = _MTAG_CACHE.get(key)
        if cached is not None:
            return dict(cached)
        suffix = p.suffix.lower()
        if suffix == ".zip":
            data = _read_mtag_zip(p)
        elif suffix in (".pkl", ".dat"):
            import pickle
            with p.open("rb") as fh:
                data = pickle.load(fh)
        else:
            with p.open("r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
        result = data if isinstance(data, dict) else {}
        if len(_MTAG_CACHE) >= 8:
            _MTAG_CACHE.clear()
        _MTAG_CACHE[key] = result
        return dict(result)
    except Exception:  # noqa: BLE001 - 清单损坏不应阻断启动
        return {}


def ensure_dirs(cfg: dict, create: bool = True) -> dict:
    report = {}
    for key in ("font_dir", "output_dir"):
        raw = str(cfg.get(key, "") or "").strip()
        p = Path(raw)
        if raw and not p.exists() and create:
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                report[key] = {"path": raw, "exists": False, "error": str(exc)}
                continue
        report[key] = {"path": raw, "exists": p.is_dir() if raw else False,
                       "writable": os.access(str(p), os.W_OK) if p.is_dir() else False}
    return report


# --------------------------------------------------------------------------- licence

def license_info(key: str | None = None) -> dict:
    """本机离线校验，不联网；内置 Key 仅供功能自检、禁止商用，不阻断出图。"""
    k = str(key or BUILTIN_KEY).strip()
    if k == BUILTIN_KEY:
        return {"key": k, "tier": "builtin", "label": "内置自检 Key",
                "expires": "", "expired": False,
                "days_left": -1, "hint": "仅供本机功能自检，禁止商用"}
    if re.fullmatch(r"UGI-(PRO|TEAM)-[A-Z0-9]{4}-[A-Z0-9]{4}", k, re.I):
        return {"key": k, "tier": k.split("-")[1].lower(),
                "label": "正式授权版", "expires": "", "expired": False,
                "days_left": -1, "hint": "正式授权 Key 已在本机校验通过"}
    if not k:
        return {"key": "", "tier": "none", "label": "未设置 Key",
                "expires": "", "expired": False, "days_left": 0,
                "hint": "请填入授权 Key；云端接口也接受空 Key"}
    return {"key": k, "tier": "custom", "label": "自定义 Key",
            "expires": "", "expired": False, "days_left": -1,
            "hint": "自定义 Key 将原样传给 UGI-API"}


def effective_key(cfg: dict) -> str:
    """当前实际使用的 Key：**config api.ugi_key → identity.key → 环境变量 → 空**。

    以「API 设置」里用户自己填的 Key 为准，环境变量 `UGI_FONT_KEY` 只在 config/identity
    都没填时兜底——否则终端 / QoderWork 进程里残留的旧 env（常是一把 0 授权按次 Key）
    会盖过界面里刚填的有效 Key，出现「界面显示正常、出图却 403 可用 0 套」。
    空 Key 是合法状态（免费卡匿名试用），不再回落内置自检 Key（新服务端上反而会 401）。
    """
    ident = cfg.get("identity") or {}
    api = cfg.get("api") or {}
    return (str(api.get("ugi_key") or "")
            or str(ident.get("key") or "")
            or os.environ.get("UGI_FONT_KEY") or "").strip()


# --------------------------------------------------------------------------- fonts

@lru_cache(maxsize=64)
def load_font(path: str, size: int, index: int = 0):
    if not PILLOW_OK:
        raise RuntimeError(PILLOW_HINT)
    return ImageFont.truetype(path, size=size, index=index)


def norm_font_id(value: str) -> str:
    """把云端字体值 / 本地文件名 / tag-pool id 归一到同一个键。

    ``CLAY3_黏土体系列/zw.CLAY3_001F`` -> ``zw.clay3_001f``
    ``zw.CLAY3_001F.ttf``             -> ``zw.clay3_001f``
    ``zw.CLAY3_001F.zip``             -> ``zw.clay3_001f``（本地图像字库）
    """
    s = str(value or "").strip().lower().replace("\\", "/").split("/")[-1]
    s = re.sub(r"\.(ttf|otf|ttc|zip)$", "", s)
    s = re.sub(r"\s+", "", s)
    # 传统字体合集在白名单里带 ``local.`` 前缀（local.alibabapuhuiti-3-55-regular），
    # 云端 /api/listfonts 里是同一字体的裸名（AlibabaPuHuiTi-3-55-Regular）。
    # 去掉前缀归一到同一键，才能让白名单 ∩ 云字库 ∩ tag-pool 收敛到同一款，
    # 否则这 67 款传统字体永远进不了字库池。
    return re.sub(r"^local\.", "", s)


def display_font_name(value: str) -> str:
    """字体**显示名**：去掉目录前缀，只留字体名本体。

    云端清单里有些部署会带目录（``ugi-fonts/zw.XXX``、``某系列/zw.XXX``），
    这些前缀对用户没有意义，还会把同一款字体显示成两行。这里统一剥掉，
    后端返回与前端显示因此一致（前端另外还有一层兜底）。

    注意只去**目录**，不动名字里的点：``zw.MONDRIAN8_001J`` 里的点是
    字体名的一部分，去掉就认不出这款字体了。
    """
    s = str(value or "").strip().replace("\\", "/")
    if "/" in s:
        s = s.rsplit("/", 1)[-1]
    return s.strip() or str(value or "").strip()


def font_id_variants(value: str) -> list[str]:
    """三级匹配：完整 id、去掉尾部 F/J 变体、系列前缀。"""
    nid = norm_font_id(value)
    stem = re.sub(r"([0-9])[fj]$", r"\1", nid)
    series = re.sub(r"_?[0-9]+[a-z]?$", "", nid)
    out = [nid]
    for x in (stem, series):
        if x and x not in out:
            out.append(x)
    return out


# --------------------------------------------------------------------------- text

def parse_text(text: str) -> list[list[str]]:
    """一个非空行 = 一组图；行内的字面 \\n 视为换行。"""
    items: list[list[str]] = []
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    for raw in normalized.split("\n"):
        if not raw.strip():
            continue
        lines = [seg for seg in raw.split("\\n")]
        if any(seg.strip() for seg in lines):
            items.append(lines)
    return items


SPLIT_MODES = ("multi", "single", "char")
SPLIT_MODE_LABELS = {"multi": "多行输出", "single": "单行输出", "char": "单字输出"}
_SPLIT_PUNCT = set(
    "，。！？；：、,.!?;:…—～~·「」『』（）()【】[]《》<>"
    "\"'“”‘’")


def split_by_punctuation(line: str) -> list[str]:
    """按标点把一行切成多组，标点保留在组尾。"""
    groups: list[str] = []
    cur = ""
    for ch in str(line or ""):
        cur += ch
        if ch in _SPLIT_PUNCT and any(
                c not in _SPLIT_PUNCT and not c.isspace() for c in cur):
            groups.append(cur)
            cur = ""
    if cur.strip():
        groups.append(cur)
    return groups or ([line] if str(line or "").strip() else [])


def expand_text_items(items: list[list[str]], mode: str = "multi") -> list[list[str]]:
    """按输出方式展开任务列表，每个元素 = 一张输出图。"""
    mode = str(mode or "multi").lower()
    if mode not in SPLIT_MODES:
        mode = "multi"
    if mode == "single":
        return items
    out: list[list[str]] = []
    for lines in items:
        if mode == "char":
            for line in lines:
                for ch in line:
                    if ch.strip():          # 标点也单独出图，只跳过空白
                        out.append([ch])
        else:
            groups: list[str] = []
            for line in lines:
                groups.extend(split_by_punctuation(line))
            out.append(groups or lines)
    return out


OUTPUT_MODES = ("single", "char", "multi")
OUTPUT_MODE_LABELS = {"single": "单行文本", "char": "单字输出", "multi": "多行输出"}


def resolve_output_modes(cfg: dict) -> list[str]:
    raw = cfg.get("output_modes")
    if isinstance(raw, (list, tuple)) and raw:
        modes = [str(m).lower() for m in raw if str(m).lower() in OUTPUT_MODES]
        if modes:
            return modes
    return ["single"]


def build_render_jobs(text: str, cfg: dict) -> list[dict]:
    """每行文本 = 一组；每组按 output_modes 展开成输出单元。

    服务端 /api/render 的张数、命令行 --dry-run 与渲染主循环共用这一份结果，
    避免三处各算一套导致总数对不上。
    """
    modes = resolve_output_modes(cfg)
    jobs: list[dict] = []
    for gi, group in enumerate(parse_text(text)):
        for mode in modes:
            for unit, lines in enumerate(expand_text_items([group], mode)):
                jobs.append({"group": gi, "mode": mode, "unit": unit, "lines": lines})
    return jobs


def join_lines(lines: list[str]) -> str:
    return "\n".join(l for l in lines)


INVALID_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_filename(text: str, maxlen: int = 48) -> str:
    s = INVALID_CHARS.sub("_", text or "")
    s = re.sub(r"\s+", " ", s).strip().strip(".")
    s = s[:maxlen].strip()
    return s or "text"


def make_filename(cfg: dict, index: int, font_stem: str, lines: list[str],
                  used: set[str], ext: str = ".png") -> str:
    label = safe_filename(" ".join(l.strip() for l in lines))
    # 字体名可能带 .zip/.ttf/.otf/.ttc 扩展名（本地图像字库 / 字体文件），
    # 去掉后再进文件名，避免出现 xxx.zip_标题.png 这类双扩展名。
    font_stem = re.sub(r"\.(ttf|otf|ttc|zip)$", "", str(font_stem or ""), flags=re.I)
    values = {"index": index, "font": safe_filename(font_stem, 40), "text": label,
              "date": datetime.now().strftime("%Y%m%d"),
              "time": datetime.now().strftime("%H%M%S"),
              "mode": str(cfg.get("font_mode", "smart_tag")),
              "split": str(cfg.get("_output_mode") or "single")}
    try:
        stem = str(cfg.get("filename") or DEFAULT_CONFIG["filename"]).format(**values)
    except (KeyError, ValueError, IndexError):
        stem = DEFAULT_CONFIG["filename"].format(**values)
    stem = safe_filename(stem, 110) or f"{index:03d}"
    name = stem + ext
    if not cfg.get("overwrite", True):
        n = 2
        while name in used:
            name = f"{stem}_{n}{ext}"
            n += 1
    used.add(name)
    return name


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    v = (value or "#FFFFFF").lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", v):
        return (255, 255, 255)
    return (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))


# --------------------------------------------------------------------------- render

def _layout(fonts_for_lines: list[list], lines: list[str], cfg: dict):
    """算出每个字形的落笔位置，支持逐字不同字体（混合模式）。"""
    size = int(cfg.get("font_size", 160))
    line_h = size * 1.2
    margin = int(size * 0.4) + 24
    widths, placements = [], []
    for li, line in enumerate(lines):
        x = 0.0
        row = []
        fonts = fonts_for_lines[li]
        for ci, ch in enumerate(line):
            f = fonts[ci] if ci < len(fonts) else fonts[-1]
            w = f.getlength(ch)
            row.append((ch, f, float(x), float(margin + li * line_h + size * 1.05)))
            x += w
        widths.append(x)
        placements.append(row)
    return placements, widths, line_h, margin


def crop_to_ink(img: "Image.Image", pad: int = 0) -> "Image.Image":
    """按 alpha 墨迹边界紧贴裁切，再在四周**精确**补齐 ``pad`` 像素。

    只按 alpha 求边界：`getbbox()` 包含抗锯齿半透明边，所以「一」「丨」这类
    细薄笔画的端点不会被切掉；裁完用新建画布补边（而不是在原图上内缩），
    四边留边永远等于 ``pad``，不受字形是否贴到画布边缘影响。
    """
    if not PILLOW_OK:
        return img
    pad = max(0, int(pad))
    src = img if img.mode in ("L", "RGBA") else img.convert("RGBA")
    alpha = src.getchannel("A") if src.mode == "RGBA" else src
    bbox = alpha.getbbox()
    if bbox is None:
        return src
    ink = src.crop(bbox)
    if pad <= 0:
        return ink
    fill = (255, 255, 255, 0) if ink.mode == "RGBA" else 0
    out = Image.new(ink.mode, (ink.width + 2 * pad, ink.height + 2 * pad), fill)
    out.paste(ink, (pad, pad))
    return out


def render_mask_image(fonts_for_lines: list[list], lines: list[str], cfg: dict) -> Image.Image:
    """渲染成 RGBA text-mask：像素颜色恒定，只有 alpha 变化。

    ``fonts_for_lines[line][char]`` 允许逐字换字体（混合模式），其余模式传同一个字体。
    渲染完统一按墨迹裁边并补 ``mask_margin`` 像素（默认 3）。
    """
    if not PILLOW_OK:
        raise RuntimeError(PILLOW_HINT)
    placements, widths, line_h, margin = _layout(fonts_for_lines, lines, cfg)
    max_w = max([w for w in widths if w > 0] or [int(cfg.get("font_size", 160))])
    probe_w = int(math.ceil(max_w)) + 2 * margin
    probe_h = int(line_h * len(lines)) + 2 * margin
    mask = Image.new("L", (max(1, probe_w), max(1, probe_h)), 0)
    draw = ImageDraw.Draw(mask)
    for _li, row in enumerate(placements):
        for ch, f, x, y in row:
            draw.text((x + margin, y), ch, font=f, fill=255, anchor="ls")
    if mask.getbbox() is None:
        raise ValueError("字体无法渲染该文本（字形缺失或文本为空）")

    edge = max(0, int(cfg.get("mask_margin", 3)))
    # 先紧贴裁到墨迹，留边由后面按需精确补齐，避免贴边字形被裁掉笔画
    ink = crop_to_ink(mask, 0)
    opacity = max(0, min(255, int(cfg.get("opacity", 255))))
    if opacity < 255:
        ink = ink.point(lambda a: a * opacity // 255)
    r, g, b = hex_to_rgb(str(cfg.get("color", "#FFFFFF")))

    padded = crop_to_ink(ink, edge)
    canvas = Image.new("RGBA", padded.size, (r, g, b, 0))
    canvas.putalpha(padded)
    return canvas


def single_font_matrix(font, lines: list[str]) -> list[list]:
    return [[font for _ in line] for line in lines]


def save_rgba(img: Image.Image, out_path: str | Path, fmt: str = "PNG") -> dict:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGBA").save(out, format=fmt, optimize=False)
    return {"file": str(out), "width": img.width, "height": img.height,
            "bytes": out.stat().st_size, "mode": "RGBA", "bits_per_pixel": 32}


def to_1bit(img: "Image.Image", threshold: int = 128) -> "Image.Image":
    """把任意 mask（RGBA / L / 1）压成 1bit 二值图（mode='1'）。

    新版本产物统一为 1bit png：白字（255）= 有墨，黑底（0）= 透明区。
    有 alpha 的图先取 alpha 通道，灰度图直接用亮度；再按 threshold 二值化。
    """
    if not PILLOW_OK:
        return img
    src = img
    if src.mode == "RGBA":
        src = src.getchannel("A")
    elif src.mode not in ("L", "1"):
        src = src.convert("L")
    if src.mode == "1":
        return src
    t = max(0, min(255, int(threshold)))
    return src.point(lambda v: 255 if v >= t else 0).convert("1")


def save_mask(img: "Image.Image", out_path: str | Path, onebit: bool = True,
              threshold: int = 128, fmt: str = "PNG") -> dict:
    """统一保存 mask。默认输出 1bit png（新版本规格）；onebit=False 时保留 RGBA。

    返回文件信息，``bits_per_pixel`` 反映实际输出位深（1 或 32）。
    """
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if onebit:
        obj = to_1bit(img, threshold)
        obj.save(out, format=fmt, optimize=False)
        bpp, mode = 1, "1"
    else:
        obj = img.convert("RGBA")
        obj.save(out, format=fmt, optimize=False)
        bpp, mode = 32, "RGBA"
    return {"file": str(out), "width": obj.width, "height": obj.height,
            "bytes": out.stat().st_size, "mode": mode, "bits_per_pixel": bpp}


def inspect_png(path: str | Path) -> dict:
    with Image.open(path) as im:
        im.load()
        rgba = im.convert("RGBA")
        alpha = rgba.getchannel("A")
        hist = alpha.histogram()
        corners = [rgba.getpixel(pt)[3] for pt in
                   [(0, 0), (rgba.width - 1, 0), (0, rgba.height - 1),
                    (rgba.width - 1, rgba.height - 1)]]
        bbox = alpha.getbbox() or (0, 0, 0, 0)
        return {"file": str(path), "format": im.format, "mode": im.mode,
                "size": [im.width, im.height],
                "bits_per_pixel": 32 if im.mode == "RGBA" else None,
                "alpha_min": next((i for i, v in enumerate(hist) if v), 0),
                "alpha_max": next((i for i in range(255, -1, -1) if hist[i]), 0),
                "corner_alpha": corners, "opaque_pixel_count": hist[255],
                "ink": [bbox[2] - bbox[0], bbox[3] - bbox[1]],
                "pad": [bbox[0], bbox[1], rgba.width - bbox[2], rgba.height - bbox[3]]}
