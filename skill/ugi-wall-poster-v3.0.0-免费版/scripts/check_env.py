#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UGI Font 环境自检（可选自动安装 Pillow）。"""
from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import catalog  # noqa: E402
import font_spec  # noqa: E402
import usage  # noqa: E402
from ugi_core import (  # noqa: E402
    DEFAULT_CONFIG_PATH, ensure_dirs, license_info,
    load_config, resolve_tagfile,
)


def main() -> int:
    ap = argparse.ArgumentParser(description="UGI Font 环境自检")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    ap.add_argument("--install", action="store_true", help="缺少依赖时自动安装")
    ap.add_argument("--selftest", action="store_true", help="云出图自检提示（本地渲染自检已移除；用「测试云接口」/「集成测试」验证）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

    report: dict = {"python": sys.version.split()[0], "python_exe": sys.executable,
                    "edition": "ugi-font", "version": "3.0.0"}
    try:
        import PIL
        from PIL import features
        report["pillow"] = PIL.__version__
        report["freetype"] = features.check("freetype2")
    except ImportError:
        report["pillow"] = None
        if args.install:
            print("正在安装 Pillow …")
            r = subprocess.run([sys.executable, "-m", "pip", "install", "pillow"],
                               capture_output=True, text=True)
            report["pip_install"] = r.returncode == 0
            if r.returncode == 0:
                import PIL
                importlib.reload(importlib.import_module("ugi_core"))
                report["pillow"] = PIL.__version__
                report["freetype"] = True
            else:
                report["hint"] = "自动安装失败，请手动运行: python -m pip install pillow"
        else:
            report["hint"] = "运行 python scripts/check_env.py --install 自动安装"
    for mod in ("numpy", "jieba"):
        try:
            m = importlib.import_module(mod)
            report[mod] = getattr(m, "__version__", "available")
        except ImportError:
            report[mod] = None
            if args.install:
                print(f"正在安装 {mod} …")
                r = subprocess.run([sys.executable, "-m", "pip", "install", mod],
                                   capture_output=True, text=True)
                if r.returncode == 0:
                    try:
                        report[mod] = getattr(importlib.import_module(mod), "__version__", "available")
                    except ImportError:
                        pass
                else:
                    report.setdefault("pip_errors", {})[mod] = (r.stderr or r.stdout or "").strip()[-400:]
    report["jieba_note"] = ("已装 jieba 时用快速分词(HMM 关)+项目用户词典；"
                            "未装时自动降级内置 DAG 分词（零依赖）")

    cfg = load_config(args.config)
    report["edition"] = str(cfg.get("edition") or report["edition"])
    report["font_mode_default"] = cfg.get("font_mode")
    report["mask_margin"] = cfg.get("mask_margin")
    report["config"] = str(Path(args.config).resolve())
    report["dirs"] = ensure_dirs(cfg, create=True)
    report["license"] = license_info(cfg["api"].get("ugi_key"))
    # 纯云端字库：字体数直接取白名单 / 云字库清单，不再扫描本机字体目录。
    try:
        # 当前生效的白名单：优先服务端按 Key 下发的那份，取不到才回落到 mtag 清单
        report["whitelist_count"] = usage.mtag_font_count(cfg)
        report["whitelist_source"] = (cfg.get("white_list") or {}).get("source", "bundled")
    except Exception:  # noqa: BLE001 - 自检不因清单异常中断
        report["whitelist_count"] = 0
    try:
        report["product"] = usage.detect_product(cfg)
    except Exception:  # noqa: BLE001
        report["product"] = {}
    report["mask_bits"] = cfg.get("mask_bits", 1)
    try:
        report["font_names"] = [str(r.get("value") or r.get("name") or "")
                                for r in catalog.fonts_for("cloud")][:8]
    except Exception:  # noqa: BLE001
        report["font_names"] = []
    root = Path(__file__).resolve().parent.parent
    tag_file = resolve_tagfile(cfg.get("tag_file"))
    report["tag_file"] = {"path": str(tag_file), "exists": tag_file.is_file(),
                          "bytes": tag_file.stat().st_size if tag_file.is_file() else 0}
    logo = root / "assets" / "ugi-logo-512.jpg"
    report["logo"] = {"exists": logo.is_file()}
    report["spec_file"] = font_spec.stats()

    if args.selftest:
        # 纯云端架构：不再用本机字体渲染自检（本地字库已移除）。
        # 云接口连通性请用参数 tab 的「测试云接口」，完整链路用 API 说明页的「集成测试」。
        report["selftest"] = {
            "passed": True, "mode": "cloud",
            "note": "本地渲染自检已移除；请用「测试云接口」或「集成测试」验证云端出图",
        }

    report["ok"] = (bool(report.get("pillow")) and report["tag_file"]["exists"]
                    and report["logo"]["exists"])
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=== UGI Font 环境自检 ===")
        print(f"Python      : {report['python']}")
        print(f"Pillow      : {report.get('pillow') or '未安装'}")
        print(f"numpy       : {report.get('numpy') or '未安装（可选）'}")
        print(f"jieba       : {report.get('jieba') or '未安装 → 内置 DAG 分词'}")
        print(f"Key         : {report['license']['label']}")
        print(f"字体策略    : {report['font_mode_default']} · 留边 {report['mask_margin']}px")
        for key, cn in (("output_dir", "输出目录"),):
            d = report["dirs"][key]
            print(f"{cn:<10}: {d['path']}  {'[存在]' if d['exists'] else '[不存在]'}")
        print(f"云字库字体  : {report.get('whitelist_count', 0)} 个（{report.get('whitelist_source', 'bundled')}）")
        prod = report.get("product") or {}
        print(f"产品档次    : {report.get('edition')} · {prod.get('display_name', '')} · "
              f"{prod.get('font_count', 0)} 款")
        print(f"字体基准    : {report['spec_file']['fonts']} 个 / "
              f"{report['spec_file']['usable']} 个可用")
        print(f"tag 文件    : {'[存在]' if report['tag_file']['exists'] else '[缺失]'} "
              f"{report['tag_file']['bytes']} bytes")
        print(f"logo        : {'[存在]' if report['logo']['exists'] else '[缺失]'}")
        if args.selftest:
            st = report.get("selftest") or {}
            print(f"云出图自测  : {st.get('note', '')}")
        print(f"结论        : {'环境就绪' if report['ok'] else '需要处理上面的问题'}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
