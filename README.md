# apate-reveal

> apate 解除伪装插件（GPL-3.0）——为「批量自动解压」提供 apate 伪装文件的一键还原，也可独立运行。

- 原软件项目地址（上游）：<https://github.com/rippod/apate>
- 本插件项目地址：<https://github.com/qwbuleicewp/apate_reveal>

插件界面（双击 `apate_reveal.exe`）与主程序的 apate 插件页都会显示这两行地址；独立 GUI 中可点击打开。

## 简介

[apate](https://github.com/rippod/apate) 把伪装数据写到文件开头，并在文件尾部按「原始文件头逆序 + int32 面具长度」记录还原信息，使文件看起来像 `xxx.7Z.mp4`（伪装后缀写在末尾）。本插件只实现**解除伪装（还原）**：

- 读取文件尾部的 `int32 小端 面具长度 M`，先做结构与内容双重校验：`[面具 M 字节][原始内容][逆序原始头 L 字节][M]`（`L = min(M, 原始长度)`）；
- 校验面具文件头（mp4 / mov / jpg / png / pdf / exe / zip / rar / 7z / 文本等常见文件头，支持简易伪装的短特征头和自定义面具）与逆序还原出的原始文件头，**两者都成立才判定为 apate 伪装文件**，普通文件（例如仅改了后缀的 `xxx.zip.jpg`）不会被误判；
- 还原在临时副本上完成：把逆序原始头反转写回开头并截断尾部；
- 还原结果分三种：**压缩包**（zip / rar / 7z / gz / bz2 / xz / zstd / cab / tar）、**普通文件**（如被伪装的 `新建文本文档.txt.mp4` → `新建文本文档.txt`）、**仍是另一层 apate 伪装**（多层伪装，可继续下一轮解除）；
- **不修改原文件**：还原都在临时副本上进行；仅当开启「解除伪装后将文件移入回收站」（默认开启）且解除成功时，才把原伪装文件移入回收站（可还原），关闭该选项或解除失败时原文件保持不动。

## 功能

- **双模运行**：双击 `apate_reveal.exe` 是独立 GUI；被主程序带 `--serve` 调用时走 stdin/stdout 单行 JSON 协议
- **准确识别**：`detect` 只读校验尾部长度标记 + 面具头 + 原始文件头；主程序 apate 插件页拖入非 apate 文件（如 `新建3.zip.jpg`）会直接转回主程序主队列走正常解压流程，插件不处理
- **压缩包 / 普通文件都能解除**：压缩包还原后自动投递主程序解压；普通文件（如 `.txt`、图片）直接还原到源文件旁，不再因「不是压缩包」而失败
- **多层伪装**：`reveal` 返回 `intermediate=true` 表示内层仍是 apate 伪装，主程序按「最多解除轮数」逐层剥离
- **独立 GUI**：选择文件、输出目录、最多解除轮数（默认 5，用于多层伪装）、实时日志，无控制台黑框
- **解除后清理原文件**：界面提供「解除伪装后将文件移入回收站」选项（默认开启，可取消）
- **零依赖**：`apate_reveal.exe` 为 PyInstaller 单文件打包，目标电脑无需 Python；`adapter.py`、`plugin_host.py` 源码随仓库提供

## 使用方法

**作为「批量自动解压」的插件**

1. 把本目录整个放到主程序目录的 `mod/apate_reveal/` 下（保证 `plugin.json` 与 `apate_reveal.exe` 存在）
2. 主程序「设置 → 插件」中开启插件总开关
3. 队列旁插件下拉选择「apate 解除伪装」，把 `xxx.7Z.mp4`、`xxx.txt.mp4` 这类 apate 伪装文件拖入插件队列
4. 插件页按需勾选「解除伪装后将文件移入回收站」（默认开启）；还原出的压缩包会自动投递给主程序解压，产物按清理后的主干名命名（如 `xxx.7Z.mp4` → `xxx.7z` → 解压出 `xxx`）；还原出的普通文件直接放到源文件旁（如 `新建文本文档.txt.mp4` → `新建文本文档.txt`）
5. 拖入的若不是 apate 伪装文件（例如只是给 `.zip` 加了 `.jpg` 的 `新建3.zip.jpg`），主程序会把它转回主队列按正常流程处理，apate 插件不接手
6. 多层伪装文件按「最多解除轮数」逐轮剥离；若某轮解除后仍是 apate 伪装层，会继续下一轮，轮数用尽仍未解除完则判失败

**独立运行**

直接双击 `apate_reveal.exe`：选择文件 → 设置最多解除轮数 → 按需勾选「解除伪装后将文件移入回收站」→ 选择输出目录（留空则在输入文件旁生成结果目录）→ 开始处理。

## 目录结构

```
apate_reveal/
├─ adapter.py            # 插件核心：manifest / detect / reveal 与 worker（GPL-3.0）
├─ plugin_host.py        # 独立运行 GUI 外壳与项目地址提示（GPL-3.0）
├─ plugin.json           # 主程序插件清单
├─ apate_reveal.exe      # 由 adapter.py 打包的单文件可执行程序
├─ build.py              # 一键重新打包 apate_reveal.exe
├─ LICENSE               # GNU GPL-3.0 全文
├─ LICENSE-UPSTREAM.txt  # 上游署名与修改说明
└─ README.md
```

## 插件协议

主程序以 `apate_reveal.exe --serve` 启动，向 stdin 写入一行 UTF-8 JSON，从 stdout 读取一行 JSON 响应：

| action | 请求字段 | 说明 |
| --- | --- | --- |
| `manifest` | — | 返回同目录 `plugin.json` 的内容 |
| `detect` | `path` | 只读检测是否为 apate 伪装文件（尾部长度标记 + 伪装头） |
| `reveal` | `path`、`output`、`options` | 把 `path` 的副本还原写入 `output` |

```json
{"action": "detect", "path": "D:\\a.mp4"}
{"ok": true, "matched": true, "confidence": 0.95, "reason": "apate 尾部长度标记 + 面具头与原文件头均有效", "mask_kind": "mp4", "orig_kind": "7z", "orig_is_archive": true}
```

- `reveal` 成功响应带 `output`、`archive`、`intermediate`、`kind`：
  - `archive=true`：还原结果是压缩包（`kind` 为 zip / rar / 7z / gz / bz2 / xz / zstd / cab / tar）
  - `intermediate=true`：还原结果仍是 apate 伪装层，需要继续下一轮解除
  - 两者皆 `false`：还原结果是普通文件（`kind` 如 txt / jpg / png…，`guess_ext` 为建议扩展名）
- 旧参数 `options.allow_non_archive` 仅为兼容旧调用保留，不再影响结果；是否为压缩包以响应字段为准
- 非 apate 文件或损坏文件返回 `{"ok": false, "error": "..."}` 并清理临时输出

## 从源码构建

需要 Windows 10/11、Python 3.10+（需带 `tkinter`，python.org 官方安装包自带）：

```bash
python -m pip install pyinstaller
python build.py
```

等价于 `python -m PyInstaller --onefile --console --name apate_reveal --clean adapter.py`，产物会复制回仓库根目录的 `apate_reveal.exe`。若构建用的 Python 缺少 tkinter，exe 仍可用于 `--serve` 从机模式，但双击独立运行会报 `No module named 'tkinter'`。

## 安全说明

1. `detect` 只读；`reveal` 仅在 `output` 副本上修改，不改写原文件（仅开启回收站选项且成功时回收原伪装文件，可还原）
2. 仅对通过结构 + 面具头 + 原始文件头校验的 apate 伪装文件执行还原；还原结果按压缩包魔数分类（压缩包 / 普通文件 / 内层伪装），不做任何执行
3. 不会执行被还原文件中的任何内容

## 许可证与致谢

- 本插件基于上游 [rippod/apate](https://github.com/rippod/apate) 公开的 `Program.Reveal` 算法用 Python 重写并封装为插件协议，整体按 **GNU GPL-3.0** 发布，全文见 [`LICENSE`](LICENSE)；修改说明与上游署名见 [`LICENSE-UPSTREAM.txt`](LICENSE-UPSTREAM.txt)。
- 未包含上游源码或二进制文件。上游 README 的注意事项（使用前备份数据、不得用于非法用途等）请一并遵守。
- 依 GPL-3.0 分发或修改本插件时，请保留 `LICENSE`、`LICENSE-UPSTREAM.txt`、对应源码与上游署名，并标注修改。
