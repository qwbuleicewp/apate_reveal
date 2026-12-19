# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-only
# apate-reveal —— apate 解除伪装插件适配器
# Copyright (C) 2026 apate-reveal contributors
#
# 上游项目：rippod/apate <https://github.com/rippod/apate>（GPL-3.0）
# 本文件是基于上游公开的 Program.Reveal 算法改写的适配器（修改日期：2026-12-19）：
#   - 用 Python 重写解除逻辑，改为 stdin/stdout 单行 JSON 协议的从机模式（--serve）；
#   - 增加独立运行的 Tk 图形外壳入口（plugin_host.py）；
#   - 不包含上游二进制或源码文件本身。
#
# 本程序是自由软件：你可以依据自由软件基金会发布的 GNU 通用公共许可证
# （第 3 版，或你选择的任何更新版本）的条款重新分发和/或修改它。
# 本程序按“原样”提供，不附带任何担保；详见同目录 LICENSE（GPL-3.0 全文）。
"""apate 解除伪装适配器（GPL-3.0 开源）。

协议：stdin 读一行 JSON，stdout 输出一行 JSON。
动作：manifest / detect / reveal。
"""
from __future__ import annotations

import json
import shutil
import struct
import sys
from pathlib import Path

MAX_MASK = 300 * 1024 * 1024  # 与 apate 的 maximumMaskLength 一致
ARCHIVE_MAGICS = (
    b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08",      # zip
    b"Rar!\x1a\x07",                                   # rar
    b"7z\xbc\xaf\x27\x1c",                             # 7z
    b"\x1f\x8b",                                       # gz
    b"BZh",                                            # bz2
    b"\xfd7zXZ\x00",                                   # xz
)
KNOWN_MASK_HEADS = (
    b"\xff\xd8\xff\xe1",                               # jpg
    b"moov",                                           # mov
    b"\x00\x00\x00\x20ftypisom",                       # mp4
    b"MZ",                                             # exe
)


def _read_mask_len(path: Path) -> int:
    size = path.stat().st_size
    if size < 5:
        raise ValueError("文件太短，不可能是 apate 伪装文件")
    with path.open("rb") as fh:
        fh.seek(size - 4)
        raw = fh.read(4)
    if len(raw) != 4:
        raise ValueError("无法读取尾部长度标记")
    mask_len = struct.unpack("<i", raw)[0]
    if mask_len < 1 or mask_len > min(MAX_MASK, size - 5):
        raise ValueError("尾部长度标记不合理")
    return mask_len


def _looks_like_archive(head: bytes) -> bool:
    return any(head.startswith(magic) for magic in ARCHIVE_MAGICS) or (
        len(head) >= 262 and head[257:262] == b"ustar"
    )


def _mask_head_sane(path: Path, mask_len: int) -> bool:
    with path.open("rb") as fh:
        head = fh.read(min(16, mask_len))
    return any(head.startswith(magic) for magic in KNOWN_MASK_HEADS)


def detect(path_str: str) -> dict:
    path = Path(path_str)
    try:
        mask_len = _read_mask_len(path)
        if not _mask_head_sane(path, mask_len):
            return {"ok": True, "matched": False,
                    "confidence": 0.2, "reason": "mask head 不匹配常见伪装头"}
        return {"ok": True, "matched": True, "confidence": 0.8,
                "reason": "apate 尾部标记 + 已知伪装头"}
    except (OSError, ValueError) as exc:
        return {"ok": True, "matched": False, "confidence": 0.0,
                "reason": str(exc)}


def reveal(src_str: str, out_str: str, options: dict | None = None) -> dict:
    """还原伪装。

    options.allow_non_archive=True 时允许返回"还不是压缩包"的中间产物，
    供主程序做多轮解除（一层套一层的伪装）；默认仍要求还原结果是已知压缩格式。
    """
    opts = options if isinstance(options, dict) else {}
    allow_non_archive = bool(opts.get("allow_non_archive"))
    src = Path(src_str)
    out = Path(out_str)
    try:
        mask_len = _read_mask_len(src)
        size = src.stat().st_size
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)

        with out.open("r+b") as fh:
            fh.seek(size - 4 - mask_len)
            reversed_head = fh.read(mask_len)
            if len(reversed_head) != mask_len:
                raise ValueError("原始头数据不完整")
            original_head = reversed_head[::-1]
            fh.seek(0)
            fh.write(original_head)
            fh.truncate(size - mask_len - 4)

        with out.open("rb") as fh:
            restored_head = fh.read(262)
        if not _looks_like_archive(restored_head):
            if not allow_non_archive:
                out.unlink(missing_ok=True)
                return {"ok": False, "error": "还原后不是已知压缩格式，已放弃（原文件未改动）"}
            # 多层伪装的中间产物：交回主程序继续下一轮解除
            return {"ok": True, "output": str(out), "changed": True,
                    "reason": "apate reveal（中间产物，待继续解除）",
                    "intermediate": True}

        return {"ok": True, "output": str(out), "changed": True,
                "reason": "apate reveal + archive magic verified"}
    except (OSError, ValueError) as exc:
        try:
            out.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "error": str(exc)}


def _manifest():
    candidates = [Path(__file__).with_name("plugin.json")]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "plugin.json")
    for path in candidates:
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
    return None


def _reply(obj: dict) -> None:
    # ASCII JSON：不受 Windows 控制台代码页影响，主程序按 UTF-8 解码
    print(json.dumps(obj, ensure_ascii=True), flush=True)


def _serve() -> None:
    """从机模式：主程序带 --serve 调用，stdin 一行 JSON -> stdout 一行 JSON。"""
    try:
        raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else \
            sys.stdin.read().encode("utf-8")
        req = json.loads(raw.decode("utf-8"))
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        _reply({"ok": False, "error": f"invalid request: {exc}"})
        return
    action = req.get("action", "")
    if action == "manifest":
        data = _manifest()
        _reply({"ok": True, "manifest": data} if data else
               {"ok": False, "error": "找不到 plugin.json"})
    elif action == "detect":
        _reply(detect(req.get("path", "")))
    elif action == "reveal":
        _reply(reveal(req.get("path", ""), req.get("output", ""),
                      req.get("options")))
    else:
        _reply({"ok": False, "error": f"unknown action: {action}"})


HOST_MAGICS = (
    (b"PK\x03\x04", ".zip"), (b"PK\x05\x06", ".zip"), (b"PK\x07\x08", ".zip"),
    (b"Rar!\x1a\x07", ".rar"), (b"7z\xbc\xaf'\x1c", ".7z"),
    (b"\x1f\x8b", ".gz"), (b"BZh", ".bz2"), (b"\xfd7zXZ\x00", ".xz"),
    (b"MSCF", ".cab"),
)


def _host_worker(src, values, out_dir, log):
    """主机模式：多轮解除伪装，直到还原出真压缩包。"""
    rounds = 5
    try:
        rounds = max(1, min(10, int(values.get("rounds") or 5)))
    except (TypeError, ValueError):
        pass
    work = out_dir / "_work"
    work.mkdir(exist_ok=True)
    current = Path(src)
    try:
        for index in range(rounds):
            out = work / f"round_{index}.bin"
            res = reveal(str(current), str(out), {"allow_non_archive": True})
            if not res.get("ok"):
                log("解除失败：" + str(res.get("error", "")))
                return "失败"
            head = out.read_bytes()[:560]
            suffix = next((s for magic, s in HOST_MAGICS
                           if head.startswith(magic)), None)
            if suffix:
                base = out_dir / f"{Path(src).stem}_还原{suffix}"
                dest = base
                n = 1
                while dest.exists():
                    dest = base.parent / f"{base.stem} ({n}){base.suffix}"
                    n += 1
                shutil.move(str(out), str(dest))
                log("已还原为压缩包：" + str(dest))
                # [v1.1.0+] 解除成功后可选把原伪装文件移入回收站（默认开启，可撤销）
                if values.get("recycle_source", True):
                    import plugin_host
                    ok, err = plugin_host.recycle_file(Path(src))
                    if ok:
                        log("已将原伪装文件移入回收站：" + Path(src).name)
                    else:
                        log("原伪装文件移入回收站失败（原文件保留）：" + err)
                return f"完成：{dest}"
            log(f"第 {index + 1} 轮：得到中间文件，继续解除")
            current = out
        return "失败：达到最大轮数仍未还原出压缩包"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> None:
    if "--serve" in sys.argv[1:]:
        _serve()
    else:
        # 主机模式：双击独立运行（隐藏控制台黑框 + 独立 GUI）
        import plugin_host
        plugin_host.run_host(
            "apate 解除伪装（独立运行）", _host_worker,
            fields=(("最多解除轮数：", "combo", "rounds", "5",
                     ("1", "3", "5", "10")),
                    ("解除伪装后将文件移入回收站", "check", "recycle_source", True, ())),
            result_suffix="_解除")


if __name__ == "__main__":
    main()
