# Antigravity Chat Exporter

> **将本机 Google Antigravity 对话无损导出为 Markdown，支持 Linux / macOS / Windows，基于 `uv` 管理的 Python CLI 工具。**
>
> 直接以只读方式解析本机会话摘要库（`conversation_summaries.db`）与 `transcript_full.jsonl` / `transcript.jsonl` 日志，支持交互式列表点选与非交互式命令行参数，提供 **简洁模式** 与 **详尽模式（含 Thinking 推理过程、工具调用与工具输出）**。

---

## 核心特性

- **原生支持 Linux（兼顾 macOS / Windows）**：通过 `uv run` 或 `uv tool install` 运行，使用 Python `sqlite3` 只读查询摘要库。
- **优先读取无损日志**：优先读取 `transcript_full.jsonl`（未截断的完整记录），不存在时自动回退至 `transcript.jsonl`。
- **双模式导出**：
  - **简洁模式 (`-c` / 交互输入 `n`)**：仅保留用户提问与每轮最终模型回复（可加 `--all-responses` 保留每轮全部回复）。
  - **详尽模式 (`-d` / 交互输入 `y`)**：按时间线完整还原 `Thinking` 推理过程、工具调用参数（JSON）、工具输出以及模型中间/最终回复。
- **文件落盘 + 剪贴板自动同步**：默认写入 `~/Desktop`（无桌面目录时写入当前目录），文件名为 `<YYYY-MM-DD>-<会话标题>.md`，日期取自会话日志的最后修改时间，标题中的非法文件名字符替换为下划线。可用 `-o <path>` 指定路径，或用 `-o -` 输出到标准输出。剪贴板在 Linux 下自动适配 Wayland (`wl-copy`)、X11 (`xclip` / `xsel`) 与 WSL (`clip.exe`)；无图形界面的服务器环境自动优雅跳过。
- **100% 本地只读**：完全离线运行，只读打开 SQLite 与 `.jsonl` 日志，绝不修改任何 Antigravity 原始数据。

---

## 快速开始

### 1. 环境准备

- 已安装 [uv](https://docs.astral.sh/uv/)（Python >= 3.10）
- （可选，Linux 桌面剪贴板）安装 `wl-clipboard`（Wayland）或 `xclip` / `xsel`（X11）

### 2. 运行方式

在项目根目录直接运行（交互式菜单）：

```bash
uv run agy-export
# 或
uv run antigravity-chat-exporter
```

每条会话分多行显示，包含标题、时间、工作区、首句预览、来源和 ID。会话按最后修改时间从新到旧排列，先加载最新 10 条，向下翻到更旧的会话时每批加载 10 条。

- `↑` / `↓` 滚动一行，`PageUp` / `PageDown` 滚动半屏。
- 按 `:` 后输入编号、会话 ID 或 ID 前缀，按 `Enter` 确认，按 `Esc` 返回浏览。
- 在浏览时按 `q` 退出。

或者安装为全局 CLI 工具，随处调用：

```bash
uv tool install .
agy-export
```

### 3. 常用命令示例

```bash
# 列出最近的本地会话（默认前 30 条，--limit 0 显示全部）
uv run agy-export --list

# 非交互导出第 1 条会话（简洁模式）
uv run agy-export -s 1

# 按会话 ID 前缀导出详尽模式，并指定输出文件
uv run agy-export -s e890eede --detailed -o ./export.md

# 人类可读格式导出（❯ / ● 标记，直接输出原生 Markdown，便于 Obsidian 渲染）
uv run agy-export -s 1 --human-read -o ./chat.md

# 保留 Markdown 中的 file:// 本地文件链接（默认会去掉链接仅保留文本）
uv run agy-export -s 1 --no-strip-file-links -o ./chat.md

# 直接输出到标准输出（方便管道处理）
uv run agy-export -s 1 -o - --no-clipboard

# 指定自定义 Antigravity 数据目录
uv run agy-export --data-dir ~/.gemini/antigravity-cli --list
```

### 4. CLI 参数一览

| 参数 | 说明 |
| --- | --- |
| `-l, --list` | 列出可导出的本地会话后退出 |
| `-s, --session INDEX_OR_ID` | 非交互模式：按 1 开始的列表编号或会话 ID 前缀选择会话 |
| `-d, --detailed` | 详尽模式：包含 Thinking、工具调用与工具输出 |
| `-c, --concise` | 简洁模式：跳过交互模式询问，仅导出用户与模型对话 |
| `--all-responses` | 简洁模式下保留每轮所有模型回复（默认仅保留最后一条） |
| `--human-read` | 人类可读格式：使用 `❯` / `●` 标记对话并直接输出原生 Markdown（便于 Obsidian 等软件渲染） |
| `--strip-file-links` / `--no-strip-file-links` | 去掉 Markdown 中 `file://` 前缀的链接并保留纯文本（默认开启，使用 `--no-strip-file-links` 可关闭） |
| `-o, --output PATH` | 指定输出路径；传入 `-` 输出到 stdout |
| `-n, --limit N` | `--list` 和 `--session` 编号的范围（默认 `30`，`0` 表示全部） |
| `--data-dir PATH` | 指定 Antigravity 数据目录（可重复传入） |
| `--no-clipboard` | 导出后不尝试复制到系统剪贴板 |
| `-V, --version` | 显示版本号 |

---

## 本地扫描路径

默认自动扫描当前用户主目录下的以下位置：

```text
~/.gemini/antigravity
~/.gemini/antigravity-ide
~/.gemini/antigravity-cli
├── conversation_summaries.db
└── brain/<会话ID>/.system_generated/logs/
    ├── transcript_full.jsonl   (优先)
    └── transcript.jsonl        (回退)
```

---

## 开发与测试

```bash
# 同步开发环境依赖
uv sync

# 运行单元测试
uv run pytest -v
```

---

## 致谢

本项目派生自 [Curelove/antigravity-chat-exporter](https://github.com/Curelove/antigravity-chat-exporter)，感谢原作者提供 Antigravity 本地会话日志（`conversation_summaries.db` 与 `transcript*.jsonl`）的解析思路与基础实现。

相较于上游项目，本项目主要做了以下修改与扩展：

- **跨平台 Python 重写与 `uv` 工程化**：将原项目的 Windows PowerShell 脚本（`Export-AntigravityChat.ps1`）及 `.cmd` 启动器重写为基于 `uv` 管理的 Python CLI 工具（`agy-export` / `antigravity-chat-exporter`），使用内置 `sqlite3` 模块只读查询摘要库，原生支持 Linux、macOS 与 Windows。
- **Linux 与无头服务器环境适配**：剪贴板同步适配 Wayland（`wl-copy`）、X11（`xclip` / `xsel`）、WSL（`clip.exe`）、macOS（`pbcopy`）与 Windows，无图形界面时自动跳过；无 `~/Desktop` 目录时自动回退至当前目录写入。
- **完整的非交互式 CLI 参数**：新增 `--list`、`--session`、`-d/--detailed`、`-c/--concise`、`--all-responses`、`-o/--output`（支持 `-o -` 输出到 stdout）、`-n/--limit`、`--data-dir`、`--no-clipboard` 等选项，便于脚本化与管道处理。
- **新增 `--human-read` 人类可读格式**：支持以 `❯` / `●` 标记对话并直接输出原生 Markdown（不将回复包裹在代码块中），便于 Obsidian 等软件直接渲染，同时支持在交互式模式中选择是否启用。
- **补充自动化测试**：新增基于 `pytest` 的单元测试套件，覆盖会话发现、日志解析、多种导出模式及 CLI 交互流程。

---

## 隐私提醒与免责声明

导出的 Markdown（尤其是详尽模式）可能包含本地文件路径、终端命令或代码片段，公开分享前请注意脱敏。本项目采用 MIT 许可证开源，不隶属于 Google 或 Antigravity 团队。
