import argparse
import ctypes as c
import gzip
import os
import subprocess
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path


ENUM = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
USER = c.WinDLL("user32", use_last_error=True)
VIDEO_WINDOW_CLASS = "VLC video output "
LEFT, RIGHT, ESC = 0x25, 0x27, 0x1B
KEY_DOWN, KEY_UP = 0x0100, 0x0101


def bind(name, result, *args):
    function = getattr(USER, name)
    function.restype = result
    function.argtypes = args
    return function


enum_windows = bind("EnumWindows", w.BOOL, ENUM, w.LPARAM)
enum_children = bind("EnumChildWindows", w.BOOL, w.HWND, ENUM, w.LPARAM)
window_pid = bind("GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
is_visible = bind("IsWindowVisible", w.BOOL, w.HWND)
class_name = bind("GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
title_text = bind("GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
window_rect = bind("GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
map_key = bind("MapVirtualKeyW", w.UINT, w.UINT, w.UINT)
post_message = bind("PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


def windows(pid):
    found = []

    @ENUM
    def visit(hwnd, _data):
        process = w.DWORD()
        window_pid(hwnd, c.byref(process))
        if process.value == pid:
            kind = c.create_unicode_buffer(128)
            title = c.create_unicode_buffer(512)
            class_name(hwnd, kind, len(kind))
            title_text(hwnd, title, len(title))
            rect = w.RECT()
            window_rect(hwnd, c.byref(rect))
            area = (rect.right - rect.left) * (rect.bottom - rect.top)
            found.append((hwnd, kind.value, title.value, area, bool(is_visible(hwnd))))
        return True

    @ENUM
    def top(hwnd, _data):
        visit(hwnd, 0)
        process = w.DWORD()
        window_pid(hwnd, c.byref(process))
        if process.value == pid:
            enum_children(hwnd, visit, 0)
        return True

    enum_windows(top, 0)
    return found


def send_key(hwnd, key, repeat=False):
    flags = 1 | (map_key(key, 0) << 16)
    if key in (LEFT, RIGHT):
        flags |= 1 << 24
    if repeat:
        flags |= 1 << 30
    if not post_message(hwnd, KEY_DOWN, key, flags):
        raise c.WinError(c.get_last_error())
    if not post_message(hwnd, KEY_UP, key, flags | (3 << 30)):
        raise c.WinError(c.get_last_error())


def verify(exe, folder, order, expected, test_escape):
    log = folder / f"windows-{order}.log"
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance", "--no-one-instance-when-started-from-file",
            "--no-qt-privacy-ask", "--no-qt-updates-notif", "--qt-name-in-title", "--no-qt-system-tray",
            "--no-audio", "--avcodec-hw=none", "--vout=wingdi", "--input-repeat=-1",
            "--no-video-title-show", "--qt-continue=0", "--file-caching=100",
            f"--qt-fullscreen-folder-order={order}", "--key-jump+short=Right", "--key-jump-short=Left",
            "--key-nav-right=", "--key-nav-left=",
            "--file-logging", f"--logfile={log}", "--verbose=2", str(folder / "02-middle.MP4")]
    with subprocess.Popen(args, cwd=exe.parent) as player:
        def wait_for(label, check, timeout=12):
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                state = check(windows(player.pid))
                if state:
                    return state
                if player.poll() is not None:
                    break
                time.sleep(0.04)
            raise RuntimeError(f"{label}. Windows were {windows(player.pid)}")

        def video(items):
            return max((entry for entry in items if entry[1].startswith(VIDEO_WINDOW_CLASS)
                        and entry[4] and entry[3] > 0), key=lambda entry: entry[3], default=None)

        def stable_video(check=lambda _entry: True):
            last = None
            changed = time.monotonic()

            def stable(items):
                nonlocal last, changed
                entry = video(items)
                identity = (entry[0], entry[3]) if entry and check(entry) else None
                now = time.monotonic()
                if identity != last:
                    last, changed = identity, now
                # Windows can recreate the video child when the initial decoder negotiates its format.
                return entry if last is not None and now - changed >= 0.55 else None

            return wait_for("native video child did not stabilize", stable)

        def playing(stem):
            def matches(items):
                if not log.exists():
                    return None
                has_picture = False
                for line in reversed(log.read_text(encoding="utf-8", errors="replace").splitlines()):
                    if "Received first picture" in line:
                        has_picture = True
                    if "Creating an input for '" in line:
                        if not has_picture or stem not in line:
                            return None
                        return max((entry for entry in items if "Qt" in entry[1]
                                    and stem in entry[2]), key=lambda entry: entry[3], default=None)
                return None

            return wait_for(f"player never opened {stem}", matches)

        try:
            playing("02-middle")
            native = stable_video()
            send_key(native[0], RIGHT)
            send_key(playing(expected)[0], LEFT)
            playing("02-middle")
            print(f"PASS: folder order {order}, native Right and Qt Left with legacy seek bindings", flush=True)
            if test_escape:
                native = stable_video()
                initial_area = native[3]
                send_key(native[0], ord("F"))
                full = stable_video(lambda entry: entry[3] > initial_area * 1.6)
                send_key(full[0], RIGHT)
                playing(expected)
                full = stable_video(lambda entry: entry[3] > initial_area * 1.6)
                send_key(full[0], ESC)
                native = stable_video(lambda entry: entry[3] < initial_area * 1.4)
                time.sleep(0.3)
                send_key(native[0], ESC)
                send_key(native[0], ESC, repeat=True)
                time.sleep(0.75)
                if player.poll() is not None:
                    raise RuntimeError("auto-repeated Escape closed the player")
                qt = playing(expected)
                send_key(native[0], ESC)
                time.sleep(0.1)
                send_key(qt[0], ESC)
                if player.wait(timeout=6) != 0:
                    raise RuntimeError("player did not quit cleanly")
                print("PASS: fullscreen navigation and single, repeated, and double Escape", flush=True)
        except BaseException:
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                input_lines = [line for line in lines if any(word in line for word in (
                    "Creating an input", "control type", "hotkey", "VoutDisplayEvent 'key'",
                    "looking for a playlist item"))]
                print("\n".join(input_lines[-40:] + lines[-35:]))
            raise
        finally:
            if player.poll() is None:
                player.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture_gzip", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vlc-win-controls-") as directory:
        folder = Path(directory)
        clip = gzip.decompress(args.fixture_gzip.read_bytes())
        for name, seconds in (("01-first č", 200), ("02-middle", 100), ("03-last", 300)):
            sample = folder / (name + ".MP4")
            sample.write_bytes(clip)
            os.utime(sample, (1700000000 + seconds, 1700000000 + seconds))
        verify(args.vlc.resolve(), folder, 1, "03-last", True)
        verify(args.vlc.resolve(), folder, 2, "01-first", False)


if __name__ == "__main__":
    main()
