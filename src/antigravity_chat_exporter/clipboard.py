"""Cross-platform clipboard helpers with Linux Wayland/X11/WSL support."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess


def _candidate_commands() -> list[tuple[list[str], str]]:
    system = platform.system().lower()
    candidates: list[tuple[list[str], str]] = []

    if system == "linux":
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
            candidates.append((["wl-copy"], "wl-copy"))
        if os.environ.get("DISPLAY"):
            if shutil.which("xclip"):
                candidates.append(
                    (["xclip", "-selection", "clipboard"], "xclip")
                )
            if shutil.which("xsel"):
                candidates.append(
                    (["xsel", "--clipboard", "--input"], "xsel")
                )
        if shutil.which("clip.exe"):
            candidates.append((["clip.exe"], "clip.exe"))
    elif system == "darwin":
        if shutil.which("pbcopy"):
            candidates.append((["pbcopy"], "pbcopy"))
    elif system == "windows":
        if shutil.which("clip"):
            candidates.append((["clip"], "clip"))

    return candidates


def copy_to_clipboard(text: str) -> tuple[bool, str]:
    """Copy UTF-8 text to the system clipboard.

    Returns (success, detail_message). Never raises on headless environments.
    """
    candidates = _candidate_commands()
    if not candidates:
        return (
            False,
            "未检测到可用的系统剪贴板工具（Linux 可安装 wl-clipboard / xclip / xsel），已跳过剪贴板复制。",
        )

    payload = text.encode("utf-8")
    last_error = ""

    for cmd, label in candidates:
        try:
            result = subprocess.run(
                cmd,
                input=payload,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=5,
                check=False,
            )
            if result.returncode == 0:
                return True, f"内容已复制到剪贴板（{label}）。"
            err = result.stderr.decode("utf-8", errors="replace").strip()
            last_error = f"{label}: {err or f'exit code {result.returncode}'}"
        except (OSError, subprocess.SubprocessError) as exc:
            last_error = f"{label}: {exc}"

    return False, f"复制到剪贴板失败（{last_error}），已跳过。"
