"""Exercise the packaged Qt window with a previously visible docked playlist."""
import argparse
import shutil
import subprocess
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path

from check_windows_controls import bind, map_key, post_message, windows
from check_windows_zoom_replay import (
    GDI, get_dc, release_dc, set_dpi_aware, set_foreground, viewport, wait_for,
)


root_window = bind("GetAncestor", w.HWND, w.HWND, w.UINT)
foreground = bind("GetForegroundWindow", w.HWND)
key_event = bind("keybd_event", None, w.BYTE, w.BYTE, w.DWORD, w.WPARAM)


def toggle_playlist(hwnd):
    # Posted messages alone do not set the keyboard's Ctrl modifier for Qt.
    set_foreground(hwnd)
    wait_for("VLC did not gain keyboard focus", lambda: foreground() == hwnd, timeout=4)
    for key, flags in ((0x11, 0), (ord("L"), 0), (ord("L"), 2), (0x11, 2)):
        key_event(key, map_key(key, 0), flags, 0)


def expect_view(hwnd, playlist):
    # The idle view has an orange cone centered on black. The playlist's art
    # is on the left and its two panes have non-black backgrounds.
    samples = []

    def probe():
        if not (rect := viewport(hwnd)):
            return False
        x, y, width, height = rect
        dc = get_dc(None)
        if not dc:
            return False
        try:
            center = [GDI.GetPixel(dc, x + width // 2 + dx, y + height * row // 32)
                      for dx in (-16, 0, 16) for row in range(8, 21)]
            edges = [GDI.GetPixel(dc, x + width * column // 10, y + height * row // 10)
                     for column in (1, 9) for row in (3, 4, 5, 6)]
        finally:
            release_dc(None, dc)
        if 0xFFFFFFFF in center + edges:
            return False
        orange = sum((p & 255) > 155 and (p & 255) > (p >> 8 & 255) + 28 and (p >> 16 & 255) < 110
                     for p in center)
        black = sum(p == 0 for p in edges)
        samples.append((width, height, orange, black))
        if playlist:
            return orange <= 1 and black <= 1
        return orange >= 5 and black >= 7

    label = "docked playlist" if playlist else "centered VLC cone"
    try:
        wait_for(f"Expected {label}", probe, timeout=6)
    finally:
        print(f"{label} (width, height, orange center, black edges): {samples[-3:]}", flush=True)


def launch(exe, legacy, first):
    args = [str(exe), "-I", "qt", "--no-one-instance", "--no-one-instance-when-started-from-file",
            "--no-qt-privacy-ask", "--no-qt-updates-notif", "--no-qt-system-tray", "--no-qt-icon-change"]
    with subprocess.Popen(args, cwd=exe.parent) as process:
        try:
            def main_window():
                return next((h for h, kind, _, area, visible in windows(process.pid)
                             if visible and kind.startswith("Qt") and area > 70000
                             and root_window(h, 2) == h), None)

            hwnd = wait_for("No main player window", main_window)
            set_foreground(hwnd)
            time.sleep(0.65)  # let the initial Qt layout and cone fade settle
            expect_view(hwnd, playlist=legacy)
            if first:
                if legacy:
                    toggle_playlist(hwnd)
                    expect_view(hwnd, playlist=False)
                toggle_playlist(hwnd)
                expect_view(hwnd, playlist=True)
            if not post_message(hwnd, 0x0010, 0, 0) or process.wait(timeout=8) != 0:
                raise RuntimeError("Closing VLC failed")
        finally:
            if process.poll() is None:
                process.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("--legacy", action="store_true", help="expect the pre-fix startup regression")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-start-") as temp:
        # An adjacent portable directory overrides SHGetFolderPath for this copy only.
        player = Path(temp) / "player"
        shutil.copytree(args.vlc.resolve().parent, player, ignore=shutil.ignore_patterns("portable"))
        ini = player / "portable" / "vlc" / "vlc-qt-interface.ini"
        ini.parent.mkdir(parents=True)
        ini.write_text("[MainWindow]\npl-dock-status=true\nplaylist-visible=true\n", encoding="utf-8")
        launch(player / args.vlc.name, args.legacy, first=True)
        if "bgSize=" not in ini.read_text(encoding="utf-8", errors="replace"):
            raise RuntimeError("VLC did not use the seeded portable Qt profile")
        launch(player / args.vlc.name, args.legacy, first=False)
        status = "legacy playlist reproduced" if args.legacy else "player view restored"
        print(f"PASS: {status} from saved state and after exiting with Ctrl+L playlist open", flush=True)


if __name__ == "__main__":
    main()
