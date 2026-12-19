# apate-reveal

> apate 解除伪装插件（GPL-3.0 开源）——为「批量自动解压」提供 apate 伪装文件的一键还原，也可独立运行。

- **原软件项目地址（上游）：** <https://github.com/rippod/apate>
- **本插件项目地址：** `（上传 GitHub 后填写本插件仓库地址，例如 https://github.com/<用户名>/apate-reveal）`

> 插件界面（双击 `apate.exe`）也会显示这两行地址；上传仓库后，把 `plugin_host.py` 里的 `PLUGIN_PROJECT_URL` 改成实际地址并重新执行 `python build.py` 即可。

## 简介

[apate](https://github.com/rippod/apate) 是一款文件格式伪装工具：把压缩包等文件的文件头换成图片/视频外观并在尾部记录还原信息，使文件看起来像 `xxx.7Z.mp4`。

本插件只实现其中的**解除伪装（还原，unmask）**能力：

- 读取文件尾部的 `int32 小端 maskLen`；
- 将尾部逆序保存的原始文件头写回开头并截断尾部与长度标记；
- 还原后校验压缩包魔数（zip / rar / 7z / gz / bz2 / xz / tar），不是已知压缩格式则放弃并删除临时副本。

插件不会修改原文件，所有操作都在临时副本上进行。

## 功能特性

- **双模运行**：`apate.exe` 双击是独立图形界面；被主程序带 `--serve` 调用时走 stdin/stdout 单行 JSON 协议；
- **独立 GUI**：选择文件、选择输出目录、设置最多解除轮数、实时日志，无控制台黑框；
- **零依赖**：`apate.exe` 由 PyInstaller 单文件打包，目标电脑无需安装 Python；
- **完整源码**：`adapter.py`、`plugin_host.py` 随仓库提供，可按 GPL-3.0 自由修改与重建。

## 使用方法

### 作为「批量自动解压」的插件

1. 把本仓库文件夹放到主程序目录的 `mod/` 下（保证 `mod/apate_reveal/plugin.json` 与 `apate.exe` 存在）；
2. 主程序「设置 → 插件」中开启插件总开关；
3. 主程序队列旁的插件下拉选择 **「apate 解除伪装」**，把 `xxx.7Z.mp4` 这类 apate 伪装文件拖入插件队列；
4. 插件还原出压缩包后会自动投递给主程序解压（主程序 v3.4.2+ 还原产物直接以清理后的主干名命名，如 `xxx.7Z.mp4` → `xxx.7z` → 解压出 `xxx`）。

### 独立运行

直接双击 `apate.exe`：

1. 选择要解除伪装的 apate 文件；
2. 设置「最多解除轮数」（默认 5，用于多层伪装）；
3. 选择输出目录（留空时在输入文件旁边生成结果目录）；
4. 点击「开始处理」，查看日志与结果。

## 目录结构

```
apate_reveal/
├─ adapter.py            # 插件核心：detect / reveal / manifest 与主机模式 worker（GPL-3.0）
├─ plugin_host.py        # 独立运行 GUI 外壳与项目地址提示（GPL-3.0）
├─ plugin.json           # 主程序插件清单（id / name / entrypoint / 协议超时等）
├─ apate.exe             # 由 adapter.py 打包的单文件可执行程序
├─ build.py              # 一键重新打包 apate.exe
├─ LICENSE               # GNU GPL-3.0 许可证全文
├─ LICENSE-UPSTREAM.txt  # 上游署名与修改说明
├─ .gitignore
└─ README.md
```

## 插件协议

主程序以 `<entry> --serve` 启动 `apate.exe`，向 stdin 写入一行 UTF-8 JSON，从 stdout 读取一行 JSON 响应。

| action | 请求字段 | 说明 |
| --- | --- | --- |
| `manifest` | — | 返回同目录 `plugin.json` 的内容 |
| `detect` | `path` | 只读检测文件是否为 apate 伪装文件（尾部长度标记 + 伪装头） |
| `reveal` | `path`、`output`、`options` | 把 `path` 的副本还原写入 `output` |

请求 / 响应示例：

```json
{"action": "detect", "path": "D:\\a.mp4"}
{"ok": true, "matched": true, "confidence": 0.8, "reason": "apate 尾部标记 + 已知伪装头"}
```

```json
{"action": "reveal", "path": "D:\\a.mp4", "output": "D:\\tmp\\out.zip", "options": {"allow_non_archive": true}}
{"ok": true, "output": "D:\\tmp\\out.zip", "changed": true, "reason": "apate reveal + archive magic verified"}
```

- `options.allow_non_archive = true`：允许返回「还不是压缩包」的中间产物（链式/多层伪装逐轮解除时由主程序传入）；
- 失败时返回 `{"ok": false, "error": "..."}`，并清理临时输出。

## 从源码构建

环境要求：Windows 10/11、Python 3.10+（需带 `tkinter`——python.org 官方安装包默认自带，打包独立 GUI 必需）。

```bash
python -m pip install pyinstaller
python build.py
```

`build.py` 等价于执行：

```bash
python -m PyInstaller --onefile --console --name apate --clean adapter.py
```

构建产物会复制回仓库根目录的 `apate.exe`（`plugin_host.py` 与 tkinter 会被自动收集）。中间目录 `build/`、`dist/` 已加入 `.gitignore`。

> 若构建用的 Python 缺少 tkinter，生成的 exe 仍可用于 `--serve` 从机模式，但双击独立运行会报 `No module named 'tkinter'`；请换用官方完整安装的 Python 重新执行 `python build.py`。

## 安全说明

1. `detect` 只读；
2. `reveal` 仅在 `output` 副本上修改，**原文件永不改动**；
3. 还原结果用压缩包魔数二次校验，不合法则删除副本并返回失败；
4. 不会执行被还原文件中的任何内容。

## 许可证与致谢

- 本插件基于上游 [rippod/apate](https://github.com/rippod/apate) 公开的 `Program.Reveal` 算法改写，整体按 **GNU General Public License v3.0（GPL-3.0）** 发布，完整条款见 [`LICENSE`](LICENSE)。
- 相对上游的修改：用 Python 重写解除逻辑并封装为插件协议（`--serve`），新增独立运行外壳 `plugin_host.py`，使用 PyInstaller 打包；未包含上游源码或二进制文件。详见 [`LICENSE-UPSTREAM.txt`](LICENSE-UPSTREAM.txt)。
- 上游 README 的注意事项（使用前备份数据、不得用于非法用途等）请一并遵守。
- 依 GPL-3.0 分发或修改本插件时，请保留 `LICENSE`、`LICENSE-UPSTREAM.txt`、对应源码与上游署名，并标注修改。
