"""Exercise real input after natural focus changes. Never refocus VLC between gestures."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import gzip
from pathlib import Path
import subprocess
import tempfile
import time
import traceback

from PIL import ImageGrab

from check_windows_controls import RIGHT, bind, class_name, map_key, window_pid, windows
from check_windows_effects import (
    CW, NORMAL, Player, expect, foreground, key_event, mouse_event,
    move_cursor, set_dpi_aware, set_foreground, viewport, wait_for,
)


class GuiInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("flags", w.DWORD)] + [
        (k, w.HWND) for k in ("active", "focus", "capture", "menu", "sizeMove", "caret")
    ] + [("caretBox", w.RECT)]


gui_info = bind("GetGUIThreadInfo", w.BOOL, w.DWORD, c.POINTER(GuiInfo))
CTRL, SHIFT = 0xA2, 0xA0  # Physical left modifiers
SCENARIOS = ("play", "click", "fullscreen", "return", "switch", "stop")


def details(player, label):
    def describe(hwnd):
        if not hwnd:
            return "-"
        owner = w.DWORD()
        tid = window_pid(hwnd, c.byref(owner))
        if owner.value != player.process.pid:
            return "external"
        name = c.create_unicode_buffer(160)
        class_name(hwnd, name, len(name))
        return f"{hwnd:#x} {name.value!r} tid={tid}"

    gi = GuiInfo()
    gi.size = c.sizeof(gi)
    gui_info(0, c.byref(gi))
    print(f"{label}: foreground={describe(foreground())} focus={describe(gi.focus)} "
          f"capture={describe(gi.capture)} Qt={describe(player.qt())} "
          f"video={describe(player.video())}", flush=True)


def center(player):
    x, y, width, height = viewport(player.video())
    if not move_cursor(x + width // 2, y + height // 2):
        raise RuntimeError("Cannot center pointer over video")
    time.sleep(.08)


def click(player, count):
    center(player)
    for _ in range(count):
        mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(.045)
        mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(.075)
    time.sleep(.60)
    details(player, f"{count} left click(s)")


def key(vk, count=1, wheel=False):
    scan = map_key(vk, 0)
    flags = 1 if vk == RIGHT else 0
    for _ in range(count):
        key_event(vk, scan, flags, 0)
        try:
            time.sleep(.06)
            if wheel:
                mouse_event(0x0800, 0, 0, 120, 0)
                time.sleep(.08)
        finally:
            key_event(vk, scan, flags | 2, 0)
        time.sleep(.09)


def verify_rotation(player, fullscreen, label):
    center(player)
    details(player, f"Before {label} Ctrl+wheel")
    key(CTRL, wheel=True)
    expect(player, label + " Ctrl+wheel", CW, fullscreen, timeout=4)
    time.sleep(.45)
    details(player, f"Before {label} double Ctrl")
    key(CTRL, 2)
    expect(player, label + " double Ctrl", NORMAL, fullscreen, timeout=4)
    print(f"PASS: {label} rotation and reset", flush=True)


def verify_exit(player, label):
    details(player, f"Before {label} double Shift")
    key(SHIFT, 2)
    try:
        code = player.process.wait(timeout=5)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Double Shift failed after {label}") from exc
    if code != 0 or windows(player.process.pid):
        raise RuntimeError(f"Unclean exit after {label}, code {code}")
    print(f"PASS: {label} closed on double Shift", flush=True)


def exercise(player, scenario):
    expect(player, "Playing", NORMAL, False, timeout=18)
    time.sleep(.65)
    details(player, "Initial playback")
    fullscreen = False
    errors = []
    if scenario in ("click", "switch", "stop"):
        click(player, 1)  # Pause, retaining whatever window now owns input.
        if scenario == "click":
            try:
                verify_rotation(player, False, "paused by click")
            except RuntimeError as exc:
                errors.append(str(exc))
                details(player, "Paused Ctrl failed")
        click(player, 1)  # Resume.
    if scenario in ("fullscreen", "return"):
        click(player, 2)
        expect(player, "Double click to fullscreen", NORMAL, True, timeout=6)
        fullscreen = True
        if scenario == "return":
            click(player, 2)
            screen = ImageGrab.grab().size

            def windowed():
                hwnd = player.video()
                rect = viewport(hwnd) if hwnd else None
                return rect and all(n < lim-8 for n, lim in zip(rect[2:], screen))

            wait_for("Second double click did not exit fullscreen", windowed, timeout=6)
            expect(player, "Returned to window", NORMAL, False)
            fullscreen = False
    if scenario == "switch":
        key(RIGHT)
        wait_for("Right did not change clips", lambda: player.find("Qt", "B-next.mp4 - VLC media player"), timeout=8)
        expect(player, "Next clip", NORMAL, False, timeout=8)
        time.sleep(.55)
    if scenario == "stop":
        key(ord("S"))
        wait_for("Stop did not release video", lambda: not player.video(), timeout=7)
        time.sleep(.5)
    else:
        try:
            verify_rotation(player, fullscreen, scenario)
        except RuntimeError as exc:
            errors.append(str(exc))
            details(player, "Ctrl failed")
    # Even when the rotation check fails, test Shift independently.
    try:
        verify_exit(player, scenario)
    except RuntimeError as exc:
        errors.append(str(exc))
    if errors:
        raise RuntimeError(", ".join(errors))


def launch(exe, movie, scenario, output):
    print("Case", scenario, flush=True)
    log = movie.with_name(scenario + ".log")
    command = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
               "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
               "--no-qt-updates-notif", "--no-qt-system-tray", "--qt-name-in-title",
               "--no-video-title-show", "--no-osd", "--no-audio", "--no-fullscreen",
               "--autoscale", "--qt-continue=0", "--avcodec-hw=none", f"--vout={output}",
               "--d3d11-upscale-mode=linear", "--file-caching=100",
               "--no-loop", "--no-repeat", "--input-repeat=0",
               "--file-logging", f"--logfile={log}", "--verbose=2", str(movie)]
    with subprocess.Popen(command, cwd=exe.parent) as process:
        player = Player(process)
        try:
            # Intentionally set foreground only once, before the first playback check.
            set_foreground(wait_for("No Qt window", player.qt))
            exercise(player, scenario)
        except Exception:
            details(player, "Failure")
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(term in line.lower() for term in
                      ("using vout display module", "voutdisplayevent 'key'", "error:",
                       "modifier", "fullscreen", "quit")))[-1500:], flush=True)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path, help="effects.mp4.gz")
    parser.add_argument("--output", default="direct3d11")
    parser.add_argument("--case", choices=SCENARIOS, action="append")
    args = parser.parse_args()
    set_dpi_aware()
    failures = []
    with tempfile.TemporaryDirectory(prefix="vlc-playback-focus-") as temp:
        movie = Path(temp) / "A.mp4"
        movie.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        movie.with_name("B-next.mp4").write_bytes(movie.read_bytes())
        for scenario in args.case or SCENARIOS:
            try:
                launch(args.vlc.resolve(), movie, scenario, args.output)
            except Exception as exc:
                traceback.print_exc()
                failures.append(f"{scenario}: {exc}")
    if failures:
        raise RuntimeError(" | ".join(failures))


if __name__ == "__main__":
    main()
