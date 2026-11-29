"""Self-update: check GitHub Releases, download the new exe, swap it in.

Only the frozen Windows exe can replace itself; from source the check still
works but installing is reported as unsupported. Downloads are verified
against the release's ``SHA256SUMS.txt`` before anything is replaced.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

from . import __version__

REPO = "imhamiddev/vpn-bypass"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
GUI_ASSET = "AccountRecordCleaner.exe"
SUMS_ASSET = "SHA256SUMS.txt"
TIMEOUT = 10
USER_AGENT = f"AccountRecordCleaner/{__version__}"


class UpdateError(Exception):
    pass


@dataclass
class Release:
    version: str
    url: str
    sums_url: Optional[str]
    notes: str = ""


def parse_version(text: str) -> Tuple[int, ...]:
    """'v1.2.3' -> (1, 2, 3). Raises ValueError when there are no numbers."""
    nums = re.findall(r"\d+", text.split("-")[0])
    if not nums:
        raise ValueError(f"bad version: {text!r}")
    return tuple(int(n) for n in nums)


def is_newer(candidate: str, current: str = __version__) -> bool:
    try:
        return parse_version(candidate) > parse_version(current)
    except ValueError:
        return False


def can_self_update() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _open(url: str, accept: str = "application/octet-stream"):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def parse_release(data: dict) -> Optional[Release]:
    """Build a Release from the GitHub API payload, or None if it has no exe."""
    if data.get("draft") or data.get("prerelease"):
        return None
    assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets", [])}
    url = assets.get(GUI_ASSET)
    if not url:
        return None
    return Release(
        version=str(data.get("tag_name", "")).lstrip("v"),
        url=url,
        sums_url=assets.get(SUMS_ASSET),
        notes=str(data.get("body") or ""),
    )


def check_latest(opener: Callable = _open) -> Optional[Release]:
    """Return the newest release if it is newer than this build, else None."""
    try:
        with opener(API_LATEST, "application/vnd.github+json") as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # offline, rate limited, bad JSON ...
        raise UpdateError(f"Could not check for updates: {exc}") from exc
    release = parse_release(data)
    if release and is_newer(release.version):
        return release
    return None


def expected_hash(sums_text: str, name: str = GUI_ASSET) -> Optional[str]:
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower()
    return None


def download(
    release: Release,
    dest_dir: Optional[Path] = None,
    progress: Optional[Callable[[int, int], None]] = None,
    opener: Callable = _open,
) -> Path:
    """Download and verify the new exe; returns its path."""
    folder = Path(dest_dir) if dest_dir else Path(tempfile.mkdtemp(prefix="arc-update-"))
    target = folder / f"AccountRecordCleaner-{release.version}.exe"
    sha = hashlib.sha256()
    try:
        with opener(release.url) as resp, open(target, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise UpdateError(f"Download failed: {exc}") from exc

    if release.sums_url:
        try:
            with opener(release.sums_url) as resp:
                want = expected_hash(resp.read().decode("utf-8", "replace"))
        except Exception as exc:
            target.unlink(missing_ok=True)
            raise UpdateError(f"Could not fetch checksums: {exc}") from exc
        if want and want != sha.hexdigest():
            target.unlink(missing_ok=True)
            raise UpdateError("Checksum mismatch - the download was discarded.")
    if target.stat().st_size < 1024 * 100:
        target.unlink(missing_ok=True)
        raise UpdateError("Downloaded file is too small to be valid.")
    return target


def build_swap_script(new_exe: Path, current_exe: Path, pid: int) -> str:
    """Batch script: wait for this process to exit, replace the exe, relaunch."""
    return (
        "@echo off\r\n"
        "setlocal\r\n"
        "set /a tries=0\r\n"
        ":wait\r\n"
        f'tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  set /a tries+=1\r\n"
        "  if %tries% GEQ 60 goto fail\r\n"
        "  timeout /t 1 /nobreak >nul\r\n"
        "  goto wait\r\n"
        ")\r\n"
        "set /a tries=0\r\n"
        ":copy\r\n"
        f'move /Y "{new_exe}" "{current_exe}" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        "  set /a tries+=1\r\n"
        "  if %tries% GEQ 30 goto fail\r\n"
        "  timeout /t 1 /nobreak >nul\r\n"
        "  goto copy\r\n"
        ")\r\n"
        f'start "" "{current_exe}"\r\n'
        ":fail\r\n"
        '(goto) 2>nul & del "%~f0"\r\n'
    )


def install(new_exe: Path) -> None:
    """Spawn the swap script. The caller must exit the app right after."""
    if not can_self_update():
        raise UpdateError("Automatic install only works in the packaged Windows exe.")
    current = Path(sys.executable).resolve()
    script = Path(tempfile.mkdtemp(prefix="arc-swap-")) / "swap.bat"
    script.write_text(build_swap_script(Path(new_exe), current, os.getpid()), encoding="ascii")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(["cmd", "/c", str(script)], creationflags=flags, close_fds=True)
