# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-only
# apate-reveal —— apate 解除伪装插件适配器
# Copyright (C) 2026 apate-reveal contributors
#
# 上游项目：rippod/apate <https://github.com/rippod/apate>（GPL-3.0）
# 本文件是基于上游公开的 Program.Disguise / Program.Reveal 算法改写的适配器（修改日期：2026-12-19）：
#   - 用 Python 重写遮蔽/解除逻辑，改为 stdin/stdout 单行 JSON 协议的从机模式（--serve）；
#   - 增加独立运行的 Tk 图形外壳入口（plugin_host.py）；
#   - 不包含上游二进制或源码文件本身。
#
# 本程序是自由软件：你可以依据自由软件基金会发布的 GNU 通用公共许可证
# （第 3 版，或你选择的任何更新版本）的条款重新分发和/或修改它。
# 本程序按“原样”提供，不附带任何担保；详见同目录 LICENSE（GPL-3.0 全文）。
"""apate 解除伪装适配器（GPL-3.0 开源）。

协议：stdin 读一行 JSON，stdout 输出一行 JSON。
动作：manifest / detect / reveal。

apate 伪装结构（上游 Program.Disguise）::

    [面具数据 M 字节][原始文件头逆序 L 字节][int32 小端面具长度 M]

- M = 面具文件长度（整份面具文件覆盖到文件开头；简易伪装时是几字节的格式特征头）；
- L = min(M, 原始文件长度)；原始文件比面具短时，写面具会把文件撑长到 M 字节；
- 尾部逆序保存的 L 字节就是原始文件的前 L 字节。

还原（上游 Program.Reveal）：读尾部 int32 得 M，把逆序保存的原始头反转写回开头，
再把文件截断到原始长度。还原结果可能是压缩包、普通文件（如 txt / 图片），
也可能仍是另一层 apate 伪装（多层伪装，需要继续解除）。
"""
from __future__ import annotations

import json
import shutil
import struct
import sys
from pathlib import Path

MAX_MASK = 2147483647 // 7          # 与 apate 的 maximumMaskLength 一致（约 292.6MB）
HEAD_SAMPLE = 560                   # 判定原始文件头时读取的字节数（tar 需要 262）
MASK_SAMPLE = 64

ARCHIVE_KINDS = {"zip", "rar", "7z", "gz", "bz2", "xz", "zstd", "cab", "tar"}

# 已知文件头魔数 → 类型（靠前的优先）
_SIGNATURES = (
    (b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"), (b"PK\x07\x08", "zip"),
    (b"Rar!\x1a\x07", "rar"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"\x1f\x8b", "gz"),
    (b"BZh", "bz2"),
    (b"\xfd7zXZ\x00", "xz"),
    (b"\x28\xb5\x2f\xfd", "zstd"),
    (b"MSCF", "cab"),
    (b"\xff\xd8\xff", "jpg"),
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"GIF87a", "gif"), (b"GIF89a", "gif"),
    (b"BM", "bmp"),
    (b"II*\x00", "tiff"), (b"MM\x00*", "tiff"),
    (b"\x00\x00\x01\x00", "ico"),
    (b"%PDF-", "pdf"),
    (b"ID3", "mp3"),
    (b"fLaC", "flac"),
    (b"OggS", "ogg"),
    (b"\x1a\x45\xdf\xa3", "mkv"),
    (b"FLV", "flv"),
    (b"\x30\x26\xb2\x75\x8e\x66\xcf\x11", "wmv"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ole"),
    (b"MZ", "exe"),
    (b"\x7fELF", "elf"),
)

_EXT_BY_KIND = {
    "txt": ".txt", "jpg": ".jpg", "png": ".png", "gif": ".gif", "bmp": ".bmp",
    "tiff": ".tif", "ico": ".ico", "pdf": ".pdf", "mp4": ".mp4", "mov": ".mov",
    "mkv": ".mkv", "webp": ".webp", "avi": ".avi", "wav": ".wav", "flac": ".flac",
    "ogg": ".ogg", "mp3": ".mp3", "flv": ".flv", "wmv": ".wmv", "exe": ".exe",
    "ole": ".doc",
    "zip": ".zip", "rar": ".rar", "7z": ".7z", "gz": ".gz", "bz2": ".bz2",
    "xz": ".xz", "zstd": ".zst", "cab": ".cab", "tar": ".tar",
}

_ARCHIVE_EXT = {
    "zip": ".zip", "rar": ".rar", "7z": ".7z", "gz": ".gz", "bz2": ".bz2",
    "xz": ".xz", "zstd": ".zst", "cab": ".cab", "tar": ".tar",
}


def _looks_text(sample: bytes) -> bool:
    """文件头是否像文本（UTF-16 BOM / UTF-8 / GBK 中文文本）。"""
    if not sample:
        return False
    if sample[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return True  # UTF-16 BOM
    if b"\x00" in sample:
        return False
    for b in sample:
        if b < 0x09 or 0x0E <= b < 0x20 or b == 0x7F:
            return False
    # UTF-8（采样末尾可能是被截断的多字节字符，最多回退 3 字节）
    for cut in (0, 1, 2, 3):
        data = sample[:-cut] if cut else sample
        if not data:
            break
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        printable = sum(1 for ch in text if ch.isprintable() or ch in "\r\n\t")
        return bool(text) and printable / len(text) >= 0.9
    # 非 UTF-8：按 GBK 结构校验（末字节可能是被截断的汉字）
    i, n = 0, len(sample)
    while i < n:
        ch = sample[i]
        if ch < 0x80:
            i += 1
            continue
        if ch < 0x81 or ch > 0xFE:
            return False
        if i + 1 >= n:
            return True
        trail = sample[i + 1]
        if not (0x40 <= trail <= 0xFE and trail != 0x7F):
            return False
        i += 2
    return True


def _head_kind(sample: bytes) -> str:
    """识别文件头类型：已知魔数 / 常见容器 / 文本；都不像则返回空字符串。"""
    if not sample:
        return ""
    for magic, kind in _SIGNATURES:
        if sample[:len(magic)] == magic:
            return kind
    if len(sample) >= 262 and sample[257:262] == b"ustar":
        return "tar"
    if len(sample) >= 12 and sample[4:8] == b"ftyp":
        box = int.from_bytes(sample[0:4], "big")
        if 8 <= box <= 4096 and sample[8] >= 0x20 and sample[11] >= 0x20:
            return "mov" if sample[8:10] == b"qt" else "mp4"
    if len(sample) >= 12 and sample[0:4] == b"RIFF":
        form = sample[8:12]
        if form == b"WEBP":
            return "webp"
        if form == b"AVI ":
            return "avi"
        if form == b"WAVE":
            return "wav"
    # 原始头很短（简易伪装只藏几字节）时，允许是某个已知魔数的前缀
    if len(sample) >= 2:
        for magic, kind in _SIGNATURES:
            if len(sample) < len(magic) and magic[:len(sample)] == sample:
                return kind
    if _looks_text(sample):
        return "txt"
    return ""


def _inspect(path_str: str) -> dict:
    """按 apate 伪装结构做只读校验，返回 matched 及其细节（失败时 reason 说明原因）。"""
    path = Path(path_str)
    try:
        size = path.stat().st_size
    except OSError as exc:
        return {"matched": False, "reason": f"无法读取文件：{exc}"}
    if size < 9:
        return {"matched": False, "reason": "文件太短，不是 apate 伪装文件"}
    try:
        with path.open("rb") as fh:
            fh.seek(size - 4)
            raw = fh.read(4)
            if len(raw) != 4:
                return {"matched": False, "reason": "无法读取尾部长度标记"}
            mask_len = struct.unpack("<i", raw)[0]
            if mask_len < 1 or mask_len > MAX_MASK or mask_len > size - 5:
                return {"matched": False, "reason": "尾部长度标记不合理"}
            orig_len = size - 4 - mask_len
            if orig_len < 1:
                return {"matched": False, "reason": "尾部长度标记不合理"}
            head_len = min(mask_len, orig_len)
            # 逆序原始头所在区间：[base, base + head_len)
            #   mask_len <= orig_len：[mask M][剩余原文件][逆序原始头 M][M]  → base = size-4-M
            #   mask_len >  orig_len：[mask M][逆序原始头 orig_len][M]        → base = M
            base = (size - 4 - mask_len) if mask_len <= orig_len else mask_len
            # 原始头的开头在逆序区间末尾：只读末尾 take 字节再反转
            take = min(HEAD_SAMPLE, head_len)
            fh.seek(base + head_len - take)
            tail = fh.read(take)
            if len(tail) != take:
                return {"matched": False, "reason": "文件内容不完整"}
            orig_head = tail[::-1]
            fh.seek(0)
            mask_head = fh.read(min(MASK_SAMPLE, mask_len))
    except OSError as exc:
        return {"matched": False, "reason": f"读取失败：{exc}"}

    mask_kind = _head_kind(mask_head)
    if not mask_kind:
        return {"matched": False, "reason": "开头不是已知面具文件头"}
    orig_kind = _head_kind(orig_head)
    if not orig_kind:
        return {"matched": False, "reason": "还原出的原始文件头不可识别"}
    return {
        "matched": True, "reason": "apate 尾部长度标记 + 面具头与原文件头均有效",
        "mask_len": mask_len, "orig_len": orig_len, "head_len": head_len, "base": base,
        "mask_kind": mask_kind, "orig_kind": orig_kind,
    }


def detect(path_str: str) -> dict:
    info = _inspect(path_str)
    if info["matched"]:
        return {
            "ok": True, "matched": True, "confidence": 0.95, "reason": info["reason"],
            "mask_kind": info["mask_kind"], "orig_kind": info["orig_kind"],
            "orig_is_archive": info["orig_kind"] in ARCHIVE_KINDS,
        }
    return {"ok": True, "matched": False, "confidence": 0.0, "reason": info["reason"]}


def reveal(src_str: str, out_str: str, options: dict | None = None) -> dict:
    """还原伪装：只在副本 out 上操作，绝不改动 src。

    返回字段：
      archive=True      还原结果是压缩包（zip / rar / 7z / gz / bz2 / xz / zstd / cab / tar）
      intermediate=True 还原结果仍是 apate 伪装层（多层伪装，需要继续解除）
      两者皆 False     还原结果是普通文件（txt / 图片等），解除成功但非压缩包
    options 仅为兼容旧调用保留（旧的 allow_non_archive 不再需要：是否为压缩包由结果字段标明）。
    """
    _ = options
    src = Path(src_str)
    out = Path(out_str)
    info = _inspect(src_str)
    if not info["matched"]:
        return {"ok": False, "error": info["reason"]}
    orig_len = info["orig_len"]
    head_len = info["head_len"]
    base = info["base"]
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
        with out.open("r+b") as fh:
            # 把 [base, base + head_len) 的逆序原始头分块反转写回 [0, head_len)；
            # 两段区间必不重叠（base >= head_len），可原地读写，无需整段读入内存。
            chunk = 1024 * 1024
            read_pos = base + head_len
            write_pos = 0
            while read_pos > base:
                step = min(chunk, read_pos - base)
                read_pos -= step
                fh.seek(read_pos)
                data = fh.read(step)
                if len(data) != step:
                    raise ValueError("原始头数据不完整")
                fh.seek(write_pos)
                fh.write(data[::-1])
                write_pos += step
            fh.truncate(orig_len)
        with out.open("rb") as fh:
            restored_head = fh.read(HEAD_SAMPLE)
    except (OSError, ValueError) as exc:
        try:
            out.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "error": str(exc)}

    kind = _head_kind(restored_head)
    if kind in ARCHIVE_KINDS:
        return {
            "ok": True, "output": str(out), "changed": True,
            "archive": True, "intermediate": False, "kind": kind,
            "reason": "apate reveal + archive magic verified",
        }
    if _inspect(str(out))["matched"]:
        # 多层伪装：内层仍然是合法的 apate 伪装文件，交给主程序继续下一轮
        return {
            "ok": True, "output": str(out), "changed": True,
            "archive": False, "intermediate": True, "kind": "",
            "reason": "apate reveal（中间产物：仍是 apate 伪装层，继续解除）",
        }
    return {
        "ok": True, "output": str(out), "changed": True,
        "archive": False, "intermediate": False, "kind": kind,
        "guess_ext": _EXT_BY_KIND.get(kind, ""),
        "reason": "apate reveal（已解除伪装，非压缩包）",
    }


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


def _unique_path(base: Path) -> Path:
    dest = base
    n = 1
    while dest.exists():
        dest = base.parent / f"{base.stem} ({n}){base.suffix}"
        n += 1
    return dest


def _recycle_after_success(src_path: Path, values: dict, log) -> None:
    """解除成功后可选把原伪装文件移入回收站（默认开启，可撤销）。"""
    if not values.get("recycle_source", True):
        return
    import plugin_host
    ok, err = plugin_host.recycle_file(Path(src_path))
    if ok:
        log("已将原伪装文件移入回收站：" + Path(src_path).name)
    else:
        log("原伪装文件移入回收站失败（原文件保留）：" + err)


def _host_worker(src, values, out_dir, log):
    """主机模式（独立 GUI）：多轮解除伪装，直到还原出压缩包或普通文件。"""
    rounds = 5
    try:
        rounds = max(1, min(10, int(values.get("rounds") or 5)))
    except (TypeError, ValueError):
        pass
    work = out_dir / "_work"
    work.mkdir(exist_ok=True)
    current = Path(src)
    src_path = Path(src)
    try:
        for index in range(rounds):
            out = work / f"round_{index}.bin"
            res = reveal(str(current), str(out), None)
            if not res.get("ok"):
                log("解除失败：" + str(res.get("error", "")))
                return "失败"
            if res.get("archive"):
                suffix = _ARCHIVE_EXT.get(str(res.get("kind", "")), "")
                dest = _unique_path(out_dir / f"{src_path.stem}_还原{suffix}")
                shutil.move(str(out), str(dest))
                log("已还原为压缩包：" + str(dest))
                _recycle_after_success(src_path, values, log)
                return f"完成：{dest}"
            if res.get("intermediate"):
                if index < rounds - 1:
                    log(f"第 {index + 1} 轮：得到中间文件，继续解除")
                    current = out
                    continue
                log("达到最大轮数仍未解除完伪装")
                return "失败：达到最大轮数仍未解除完伪装"
            # 普通文件（非压缩包）：原名去掉最外层伪装后缀，未知后缀时按文件头补常见扩展名
            stem = src_path.stem
            name = stem if Path(stem).suffix else stem + str(res.get("guess_ext") or "")
            dest = _unique_path(out_dir / name)
            shutil.move(str(out), str(dest))
            log("已解除伪装（非压缩包）：" + str(dest))
            _recycle_after_success(src_path, values, log)
            return f"完成：{dest}"
        log("达到最大轮数仍未解除完伪装")
        return "失败：达到最大轮数仍未解除完伪装"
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
