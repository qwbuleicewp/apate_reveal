# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-only
# apate-reveal 插件「主机模式」独立运行外壳
# 上游项目：rippod/apate <https://github.com/rippod/apate>（GPL-3.0）
# 本程序是自由软件：依据 GNU 通用公共许可证第 3 版（或更新版本）的条款分发，
# 不附带任何担保；完整条款见同目录 LICENSE。
"""插件「主机模式」通用外壳：双击 exe 时的独立 GUI。

从机模式（主程序带 --serve 调用）由各 adapter.py 自己处理 stdin/stdout JSON。
本模块只负责：隐藏 console 黑框、按主程序窗口尺寸开窗口、选输入/输出、后台执行、显示日志。
只用标准库，打包后整机不需要 Python。
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

FONT = ("Microsoft YaHei UI", 11)
FONT_TITLE = ("Microsoft YaHei UI", 14, "bold")

# ---- 插件界面两行项目地址提示 ----
# 原软件项目地址（上游）：
UPSTREAM_PROJECT_URL = "https://github.com/rippod/apate"
# 本插件项目地址（独立 GUI 第二行提示，点击可打开；留空时显示灰色占位提示）：
PLUGIN_PROJECT_URL = "https://github.com/qwbuleicewp/apate_reveal"
PLUGIN_PROJECT_PLACEHOLDER = "（未配置本插件项目地址）"


def _project_link_row(parent, label: str, url: str, placeholder: str) -> ttk.Frame:
    """一行「说明文字 + 可点击链接」（无 URL 时显示灰色占位文字）。"""
    row = ttk.Frame(parent)
    ttk.Label(row, text=label, font=FONT, foreground="#666666").pack(side="left")
    if url:
        link = ttk.Label(row, text=url, font=FONT, foreground="#1a5fb4", cursor="hand2")
        link.bind("<Button-1>", lambda _e, u=url: webbrowser.open(u))
    else:
        link = ttk.Label(row, text=placeholder, font=FONT, foreground="#999999")
    link.pack(side="left")
    return row


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def default_geometry() -> str:
    """默认窗口尺寸跟主程序一致：读同目录 settings.json 的 window_geometry。"""
    try:
        data = json.loads((app_dir() / "settings.json").read_text(encoding="utf-8"))
        geo = str(data.get("window_geometry") or "")
        size = geo.split("+")[0]
        if "x" in size and all(part.isdigit() for part in size.split("x")):
            return size
    except Exception:  # noqa: BLE001
        pass
    return "1000x700"


def hide_console() -> None:
    """console 打包的 exe 双击时先隐藏并释放控制台，避免黑框常驻。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        user = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = kernel.GetConsoleWindow()
        if hwnd:
            user.ShowWindow(hwnd, 0)  # SW_HIDE
            kernel.FreeConsole()
    except Exception:  # noqa: BLE001
        pass


def redirect_stdio() -> None:
    """FreeConsole 后 sys.stdout 已失效，GUI 模式下重定向到空设备。"""
    try:
        null = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
        sys.stdout = null
        sys.stderr = null
    except Exception:  # noqa: BLE001
        pass


def password_file_passwords() -> list:
    """与主程序密码组一致的候选（一行一个，# 开头为注释）。"""
    out = []
    try:
        for line in (app_dir() / "passwords.txt").read_text(
                encoding="utf-8-sig", errors="replace").splitlines():
            item = line.strip()
            if item and not item.startswith("#"):
                out.append(item)
    except OSError:
        pass
    return out


def recycle_file(path: Path) -> tuple[bool, str]:
    """把文件/文件夹移入 Windows 回收站（SHFileOperationW，可撤销）。

    成功返回 (True, "")；失败返回 (False, 错误描述)，此时原文件保持不动。
    """
    if os.name != "nt":
        return False, "仅支持 Windows 回收站"
    try:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_ushort),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        FO_DELETE = 3
        FOF_ALLOWUNDO = 0x0040
        FOF_NOCONFIRMATION = 0x0010
        FOF_SILENT = 0x0004
        FOF_NOERRORUI = 0x0400

        target = Path(path)
        if not target.exists():
            return False, "文件不存在"
        abs_path = str(target.resolve())
        op = SHFILEOPSTRUCTW()
        op.hwnd = None
        op.wFunc = FO_DELETE
        op.pFrom = abs_path + "\0"  # ctypes 自动补末尾 NUL，合计双 NUL 结尾
        op.pTo = None
        op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        if rc != 0:
            return False, f"SHFileOperation 返回 {rc}"
        if op.fAnyOperationsAborted:
            return False, "操作被中止"
        if Path(abs_path).exists():
            return False, "文件仍存在（回收站操作未生效）"
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


class Host(tk.Tk):
    """通用独立运行窗口。

    fields: [(label, kind, name, default, values)]，kind = entry / combo / check
    worker(input_path, values_dict, output_dir, log) -> str（在后台线程执行）
    """

    def __init__(self, title: str, worker, fields=(), pick_dir=False,
                 result_suffix="_结果"):
        super().__init__()
        self.title(title)
        self.geometry(default_geometry())
        self.minsize(560, 420)
        self.worker = worker
        self.fields = fields
        self.pick_dir = pick_dir
        self.result_suffix = result_suffix
        self.vars = {}
        self.q: "queue.Queue[str]" = queue.Queue()
        self.done_event = threading.Event()
        self.running = False
        ttk.Style(self).configure("Host.TCheckbutton", font=FONT)

        main = ttk.Frame(self, padding=14)
        main.pack(fill="both", expand=True)
        ttk.Label(main, text=title, font=FONT_TITLE).pack(anchor="w", pady=(0, 4))

        # 两行项目地址提示：原软件（上游）+ 本插件仓库
        links = ttk.Frame(main)
        links.pack(fill="x", pady=(0, 8))
        _project_link_row(links, "原软件项目地址：", UPSTREAM_PROJECT_URL, "").pack(anchor="w")
        _project_link_row(links, "本插件项目地址：", PLUGIN_PROJECT_URL,
                          PLUGIN_PROJECT_PLACEHOLDER).pack(anchor="w", pady=(2, 0))

        row = ttk.Frame(main)
        row.pack(fill="x")
        self.path_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.path_var, font=FONT).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="选择文件夹" if pick_dir else "选择文件…",
                   command=self.pick_input).pack(side="left", padx=(6, 0))

        for label, kind, name, default, values in fields:
            line = ttk.Frame(main)
            line.pack(fill="x", pady=(8, 0))
            if kind == "check":
                # 复选项：说明文字直接写在复选框上（长文案不会被左侧 14 字宽标签截断）
                var = tk.BooleanVar(value=bool(default))
                ttk.Checkbutton(line, text=label, variable=var,
                                style="Host.TCheckbutton").pack(side="left")
            elif kind == "combo":
                ttk.Label(line, text=label, font=FONT, width=14).pack(side="left")
                var = tk.StringVar(value=str(default))
                ttk.Combobox(line, textvariable=var, values=values,
                             state="readonly", font=FONT).pack(
                                 side="left", fill="x", expand=True)
            else:
                ttk.Label(line, text=label, font=FONT, width=14).pack(side="left")
                var = tk.StringVar(value=str(default))
                ttk.Entry(line, textvariable=var, font=FONT).pack(
                    side="left", fill="x", expand=True)
            self.vars[name] = var

        row = ttk.Frame(main)
        row.pack(fill="x", pady=(8, 0))
        self.out_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.out_var, font=FONT).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="输出目录…", command=self.pick_output).pack(
            side="left", padx=(6, 0))

        row = ttk.Frame(main)
        row.pack(fill="x", pady=(10, 0))
        self.start_btn = ttk.Button(row, text="开始处理", command=self.start)
        self.start_btn.pack(side="left")
        ttk.Label(row, text="留空输出目录时，结果放在输入旁边",
                  foreground="#666666", font=FONT).pack(side="left", padx=(12, 0))

        self.log_view = ScrolledText(main, height=16, font=("Consolas", 10),
                                     wrap="word")
        self.log_view.pack(fill="both", expand=True, pady=(10, 0))
        self.log_view.configure(state="disabled")
        self.after(80, self._drain)
        self.log("就绪：选择输入后点「开始处理」；本程序也可由批量自动解压软件调用（从机模式）。")

    def log(self, text: str) -> None:
        self.q.put(str(text))

    def _drain(self) -> None:
        try:
            while True:
                line = self.q.get_nowait()
                self.log_view.configure(state="normal")
                self.log_view.insert("end", f"[{time.strftime('%H:%M:%S')}] {line}\n")
                self.log_view.see("end")
                self.log_view.configure(state="disabled")
        except queue.Empty:
            pass
        self.after(80, self._drain)

    def pick_input(self) -> None:
        if self.pick_dir:
            choice = filedialog.askdirectory(parent=self, title="选择输入文件夹")
        else:
            choice = filedialog.askopenfilename(parent=self, title="选择输入文件")
        if choice:
            self.path_var.set(choice)

    def pick_output(self) -> None:
        choice = filedialog.askdirectory(parent=self, title="选择输出文件夹")
        if choice:
            self.out_var.set(choice)

    def start(self) -> None:
        if self.running:
            return
        raw = self.path_var.get().strip()
        if not raw or not Path(raw).exists():
            messagebox.showinfo("提示", "请先选择存在的输入文件或文件夹", parent=self)
            return
        src = Path(raw)
        out_raw = self.out_var.get().strip()
        out_dir = Path(out_raw) if out_raw else src.parent / (src.stem + self.result_suffix)
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("错误", f"无法创建输出目录：{exc}", parent=self)
            return
        values = {name: var.get() for name, var in self.vars.items()}
        self.done_event.clear()
        self.running = True
        self.start_btn.configure(text="处理中…", state="disabled")
        self.log(f"输入：{src}")
        self.log(f"输出：{out_dir}")

        def run() -> None:
            try:
                result = self.worker(src, values, out_dir, self.log)
                self.log(f"结果：{result}")
            except Exception as exc:  # noqa: BLE001
                self.log(f"异常：{type(exc).__name__}: {exc}")
            finally:
                self.done_event.set()

        threading.Thread(target=run, name="plugin-host-worker", daemon=True).start()
        self._wait_done()

    def _wait_done(self) -> None:
        # 日志由 _drain 处理，这里只轮询结束标志并恢复按钮
        if self.done_event.is_set():
            self.running = False
            self.start_btn.configure(text="开始处理", state="normal")
        else:
            self.after(100, self._wait_done)


def run_host(title: str, worker, fields=(), pick_dir=False,
             result_suffix="_结果") -> None:
    hide_console()
    redirect_stdio()
    Host(title, worker, fields, pick_dir, result_suffix).mainloop()
