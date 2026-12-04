#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""初始化：把本地状态恢复到「免费版出厂」。

删除的是用户态（测试账号 / Key / 跟随 Key 的白名单 / 新人账号缓存 / 工作区选择），
**保留**随包的授权清单 mtag、证书、国字基准源、脚本与 UI。

出厂 = config.json 回到 DEFAULT_CONFIG；assets/whitelist_usr.json 回到随包的
**API 按次全字库白名单**（assets/whitelist/whitelist_api.json，约 4700 套）——
免费版出厂就是「全字库 + 按次计费」，不是只有 20 套的 UX 体验卡。
下次启动会自动调隐含 API /newid 领一套免费测试账号 + Key。

用法：
  python scripts/factory_reset.py            # 打印清单并确认
  python scripts/factory_reset.py --yes      # 免确认（bat 用）
  python scripts/factory_reset.py --dry-run  # 只看要做的事，不动文件
  python scripts/factory_reset.py --keep-work  # 保留文本/字体选择，只清身份与 Key

删除前会把原文件备份到 factory_backup/<时间戳>/，出问题可直接拷回。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
CONFIG = ROOT / "config.json"
BACKUP_ROOT = ROOT / "factory_backup"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ugi_core import DEFAULT_CONFIG, save_config, whitelist_path  # noqa: E402

# 出厂白名单 = API 按次（全字库 ~4700 套）。免费版不是 20 套的 UX 体验卡。
FACTORY_WHITELIST = whitelist_path("whitelist_api.json")

# 初始化时清掉的运行时缓存（可重新生成）
CACHE_FILES = [
    ASSETS / "newbie_users.json",       # 测试账号领取记录
    ASSETS / "zwfnt26xsp.json",         # 字体基准缓存（首次渲染自动重建）
]

# 不必要的运行时垃圾（不备份，删了不影响任何功能）
JUNK_GLOBS = ("tmp_*", "config.json.bak-*")
JUNK_DIRS = (ROOT / "scripts" / "__pycache__",)
# 已废弃的文件：本地字库配置（功能已移除）
OBSOLETE_FILES = (ASSETS / "scfg.json",)
# 已废弃的参数：纯云字库后不再使用
OBSOLETE_KEYS = ("font_dir", "recursive_fonts", "channel", "debug_api",
                 "specified_tag")

# 工作区字段：--keep-work 时保留
WORK_KEYS = (
    "current_text", "current_segment", "text", "text_source", "smart_tag",
    "work_fonts", "selected_fonts", "manual_fonts",
    "font_mode", "current_line", "filename", "output_dir",
)


def _size(p: Path) -> str:
    try:
        return f"{p.stat().st_size:,} B"
    except OSError:
        return "不存在"


def junk_files() -> list[Path]:
    out: list[Path] = []
    for pat in JUNK_GLOBS:
        out.extend(p for p in ROOT.glob(pat) if p.is_file())
    return out


def plan(keep_work: bool) -> list[tuple[str, str]]:
    rows = [
        ("重置 config.json", f"{CONFIG.name}（{_size(CONFIG)}）→ 出厂默认配置"),
        ("删除废弃参数", ", ".join(OBSOLETE_KEYS)),
        ("恢复出厂白名单", f"{FACTORY_WHITELIST.name} → whitelist_usr.json"
         if FACTORY_WHITELIST.is_file() else "随包全字库白名单缺失，改为删除用户白名单"),
    ]
    for p in list(CACHE_FILES) + list(OBSOLETE_FILES):
        if p.exists():
            rows.append(("删除不必要文件", f"{p.relative_to(ROOT)}（{_size(p)}）"))
    junk = junk_files()
    if junk:
        names = ", ".join(p.name for p in junk[:8])
        rows.append(("清理测试垃圾", f"{len(junk)} 个（{names}{'…' if len(junk) > 8 else ''}）"))
    for d in JUNK_DIRS:
        if d.is_dir():
            n = len(list(d.rglob("*")))
            rows.append(("清理缓存目录", f"{d.relative_to(ROOT)}/（{n} 项）"))
    d = ASSETS / "cloud_fonts"
    n = len(list(d.glob("*"))) if d.is_dir() else 0
    if n:
        rows.append(("清空字体缓存", f"assets/cloud_fonts/（{n} 项）"))
    if keep_work:
        rows.append(("保留工作区", ", ".join(WORK_KEYS)))
    return rows


def reset(keep_work: bool = False, yes: bool = False, dry_run: bool = False) -> int:
    print("=" * 60)
    print("  UGI-Font 初始化 · 恢复免费版出厂状态")
    print("=" * 60)
    print("\n将执行：")
    for i, (name, detail) in enumerate(plan(keep_work), 1):
        print(f"  {i}. {name}：{detail}")

    if dry_run:
        print("\n[dry-run] 未改动任何文件。")
        return 0
    if not yes:
        ans = input("\n确认恢复出厂状态？输入 yes 继续：").strip().lower()
        if ans not in ("yes", "y"):
            print("已取消，文件未改动。")
            return 1

    # 备份：先备份、后删除，任何时候都能拷回
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = BACKUP_ROOT / stamp
    backup.mkdir(parents=True, exist_ok=True)
    old = None
    if CONFIG.is_file():
        old = json.loads(CONFIG.read_text(encoding="utf-8"))
        shutil.copy2(CONFIG, backup / CONFIG.name)
    for p in list(CACHE_FILES) + list(OBSOLETE_FILES) + [ASSETS / "whitelist_usr.json"]:
        if p.is_file():
            shutil.copy2(p, backup / p.name)
    print(f"\n[1/3] 原状态已备份：{backup.relative_to(ROOT)}")

    # 重置配置：出厂默认 → 删废弃参数 → 可选保留工作区
    cfg = deepcopy(DEFAULT_CONFIG)
    for k in OBSOLETE_KEYS:
        cfg.pop(k, None)
    cfg.get("api", {}).pop("ugi_direction", None)
    if keep_work and old:
        for k in WORK_KEYS:
            if k in old:
                cfg[k] = old[k]
    save_config(cfg, CONFIG)
    # 额度快照按 Key 缓存：Key 清空后必须作废，否则界面仍显示上一个账号的
    # 剩余时间 / 可用次数（初始化后应回到免费卡的初始值，而不是旧账号数字）。
    try:
        import usage as _usage
        _usage.invalidate_cache()
    except Exception:  # noqa: BLE001 - 缓存作废失败不影响重置本身
        pass
    print("[2/3] config.json 已重置：身份 / Key / 工作字体 / 白名单标记清空，"
          f"移除 {len(OBSOLETE_KEYS)} 个废弃参数")

    # 白名单回到随包全字库（API 按次，~4700 套）
    target = ASSETS / "whitelist_usr.json"
    if FACTORY_WHITELIST.is_file():
        shutil.copy2(FACTORY_WHITELIST, target)
        n = len((json.loads(FACTORY_WHITELIST.read_text(encoding="utf-8"))
                 or {}).get("mtag_list") or [])
        print(f"[3/3] 白名单已恢复为随包全字库（API 按次，{n} 套）")
    else:
        target.unlink(missing_ok=True)
        print("[3/3] 随包全字库白名单缺失，已删除用户白名单（启动时会重新拉取）")

    for p in list(CACHE_FILES) + list(OBSOLETE_FILES):
        if p.exists():
            p.unlink()
    for p in junk_files():
        p.unlink(missing_ok=True)
    for d in JUNK_DIRS:
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)
    d = ASSETS / "cloud_fonts"
    if d.is_dir():
        for p in d.iterdir():
            if p.is_file():
                p.unlink()
            elif p.is_dir():
                shutil.rmtree(p, ignore_errors=True)

    print("\n完成：本地已回到免费版出厂状态。")
    print("下次启动会自动调 /newid 领一套新的免费测试账号 + Key。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="UGI-Font 恢复免费版出厂状态")
    ap.add_argument("--yes", action="store_true", help="跳过确认（bat 用）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将要执行的操作")
    ap.add_argument("--keep-work", action="store_true", help="保留文本/字体选择，只清身份与 Key")
    a = ap.parse_args()
    return reset(keep_work=a.keep_work, yes=a.yes, dry_run=a.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
