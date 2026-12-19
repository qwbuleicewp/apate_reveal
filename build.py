# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-only
"""一键重新打包 apate_reveal.exe：python build.py（需先 pip install pyinstaller）。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "apate_reveal"


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("缺少 PyInstaller，请先执行：python -m pip install pyinstaller")
        return 1

    dist = ROOT / "dist"
    build = ROOT / "build"
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--console", "--clean", "--noconfirm",
        "--name", NAME,
        "--distpath", str(dist),
        "--workpath", str(build),
        "--specpath", str(build),
        "--paths", str(ROOT),
        str(ROOT / "adapter.py"),
    ]
    print("执行：", " ".join(cmd))
    rc = subprocess.call(cmd, cwd=str(ROOT))
    if rc != 0:
        print("打包失败，PyInstaller 退出码：", rc)
        return rc

    out = dist / f"{NAME}.exe"
    if not out.exists():
        print("未找到打包产物：", out)
        return 1
    shutil.copy2(out, ROOT / f"{NAME}.exe")
    print("已更新：", ROOT / f"{NAME}.exe")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
