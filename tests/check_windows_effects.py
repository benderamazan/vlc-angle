"""Check held gestures, denoising, repeat and clip changes on the Windows desktop."""
import argparse
from ctypes import wintypes as w
import gzip
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from PIL import ImageGrab, ImageStat

from check_windows_controls import RIGHT, bind, map_key, send_key
from check_windows_toolbar_resources import Player
from check_windows_zoom_replay import set_dpi_aware, set_foreground, viewport, wait_for

foreground = bind("GetForegroundWindow", w.HWND)
key_event = bind("keybd_event", None, w.BYTE, w.BYTE, w.DWORD, w.WPARAM)
mouse_event = bind("mouse_event", None, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.WPARAM)
move_cursor = bind("SetCursorPos", w.BOOL, w.INT, w.INT)
RGB = {"R": (240, 20, 20), "G": (20, 240, 20), "B": (20, 20, 240), "Y": (240, 240, 20)}
NORMAL, CW, CCW, HALF, HFLIP, VFLIP = "RGBY", "BRYG", "GYRB", "YBGR", "GRYB", "BYRG"
DIAGONALS = ("YGBR", "RBGY")
PORTRAIT = (CW, CCW, *DIAGONALS)


def gesture(player, key, wheel=0, double=False):
    # GetKeyState/Qt modifiers need real keyboard input, not a posted key.
    window = player.qt()
    set_foreground(window)
    wait_for("VLC did not gain focus", lambda: foreground() == window, timeout=4)
    if wheel:
        x, y, width, height = viewport(player.video())
        if not move_cursor(x + width // 2, y + height // 2):
            raise RuntimeError("Failed to center the wheel on the video")
        time.sleep(0.06)
    vk = ord(key)
    for index in range(2 if double else 1):
        if index:
            time.sleep(0.08)
        key_event(vk, map_key(vk, 0), 0, 0)
        try:
            if wheel:
                time.sleep(0.09)
                mouse_event(0x0800, 0, 0, 120 * wheel, 0)
                time.sleep(0.12)
            else:
                time.sleep(0.04)
        finally:
            key_event(vk, map_key(vk, 0), 2, 0)
    # Separate unrelated presses from the double-tap interval.
    time.sleep(0.44)


def classify(pixel):
    distances = {name: sum((a - b) ** 2 for a, b in zip(pixel, target)) for name, target in RGB.items()}
    return min(distances, key=distances.get) if min(distances.values()) < 90 ** 2 else "?"


def measure(image):
    w, h = image.size
    corners = "".join(classify(image.getpixel((int(w * u), int(h * v))))
                      for v in (0.16, 0.84) for u in (0.16, 0.84))
    # The white marker turns black halfway through playback. Look for it
    # on any edge, regardless of the current rotation or reflection.
    markers = [image.getpixel((int(w * u), int(h * v)))[:3]
               for u, v in ((0.5, 1/9), (0.5, 8/9), (1/9, 0.5), (8/9, 0.5))]
    phase = ("start" if any(min(pixel) > 205 for pixel in markers) else
             "end" if any(max(pixel) < 45 for pixel in markers) else "?")
    gray = image.crop((w // 3, h // 3, w * 2 // 3, h * 2 // 3)).convert("L")
    stats = ImageStat.Stat(gray)
    return corners, (w, h), phase, round(stats.mean[0], 2), round(stats.stddev[0], 3)


def expect(player, label, expected, fullscreen, timeout=7, phase=None):
    seen = []
    screen_width, screen_height = ImageGrab.grab().size
    valid = expected if isinstance(expected, tuple) else (expected,)

    def read():
        hwnd = player.video()
        if not hwnd or not (rect := viewport(hwnd)):
            return None
        x, y, w, h = rect
        if min(w, h) < 80 or min(x, y) < 0 or x + w > screen_width or y + h > screen_height:
            return None
        result = measure(ImageGrab.grab(bbox=(x, y, x + w, y + h)))
        if not seen or seen[-1] != result:
            seen.append(result)
        if fullscreen and min(abs(w - screen_width), abs(h - screen_height)) > 5:
            return None
        if phase and result[2] != phase:
            return None
        ratio = 9 / 16 if result[0] in PORTRAIT else 16 / 9
        return result if result[0] in valid and abs(w - h * ratio) <= 6 else None

    try:
        return wait_for(f"{label} did not show {expected} ({phase})", read, timeout=timeout)
    finally:
        print(f"{label} (corners, size, phase, gray mean, noise): {seen[-3:]}", flush=True)


def orientation(player, fullscreen):
    def check(label, expected, key, wheel=0, double=False):
        gesture(player, key, wheel, double)
        expect(player, label, expected, fullscreen)

    check("R alone", NORMAL, "R")
    check("3 alone", NORMAL, "3")
    check("R+up", CW, "R", 1)
    check("R+up x2", HALF, "R", 1)
    check("R+down from 180", CW, "R", -1)
    check("R twice", NORMAL, "R", double=True)
    check("R+down", CCW, "R", -1)
    check("R+up after R+down", NORMAL, "R", 1)
    check("3+up", VFLIP, "3", 1)
    check("3+up again", NORMAL, "3", 1)
    check("3+down", HFLIP, "3", -1)
    check("Legacy double Y keeps flip", HFLIP, "Y", double=True)
    check("Combined", DIAGONALS, "R", 1)
    check("R twice retains flip", HFLIP, "R", double=True)
    check("Combined again", DIAGONALS, "R", 1)
    check("3 twice retains rotation", CW, "3", double=True)
    check("R twice restores image", NORMAL, "R", double=True)
    print("PASS: holding R or 3 with both wheel directions and independent double-tap resets", flush=True)


def noise(player, fullscreen, label, expected=NORMAL, expected_level=128):
    samples = []
    for _ in range(3):
        _, _, _, level, deviation = expect(player, label, expected, fullscreen)
        if abs(level - expected_level) > 6:
            raise RuntimeError(f"{label}: gray patch changed brightness to {level}")
        samples.append(deviation)
        time.sleep(0.07)
    return statistics.median(samples)


def restored(before, after, label):
    if abs(after - before) > max(0.2, before * 0.04):
        raise RuntimeError(f"{label}: noise changed from {before} to {after}")


def test_effects(player, fullscreen, before, orientation_only, ultra_only, second, output):
    if not orientation_only:
        if before < 1.8:
            raise RuntimeError(f"Insufficient noise in source patch: {before}")
        values = [before]
        for index, enabled in enumerate((True, False, True)):
            if index == 0:
                send_key(player.video(), ord("Q"))
            else:
                gesture(player, "Q")
            time.sleep(2.1)
            value = noise(player, fullscreen, "Ultra on" if enabled else "Ultra off")
            if enabled and value >= before * 0.95:
                raise RuntimeError(f"Q did not reduce visible noise: {before} -> {value}")
            if not enabled:
                restored(before, value, "Q off")
            values.append(value)
        print(f"PASS: Q noise deviations OFF/ON/OFF/ON {values}", flush=True)
    if not ultra_only:
        orientation(player, fullscreen)
        gesture(player, "R", 1)
        gesture(player, "3", -1)
        expected = expect(player, "Combined before EOF", DIAGONALS, fullscreen)[0]
    else:
        expected = NORMAL
    level = 128
    if output == "direct3d11" and not orientation_only and not ultra_only:
        gesture(player, "2", 1)
        level = 139
    initial = noise(player, fullscreen, "Before repeat", expected, level)
    expect(player, "Second half", expected, fullscreen, timeout=24, phase="end")
    expect(player, "Actual EOF repeat", expected, fullscreen, timeout=24, phase="start")
    time.sleep(0.45)
    repeated = noise(player, fullscreen, "After repeat", expected, level)
    restored(initial, repeated, "Loop should preserve both orientation and Ultra")
    print("PASS: retained enabled effects across actual EOF", flush=True)

    send_key(player.qt(), RIGHT)
    wait_for("Right did not switch to the second movie",
             lambda: player.find("Qt", f"{second.name} - VLC media player"), timeout=7)
    expect(player, "New clip", NORMAL, fullscreen, phase="start")
    time.sleep(0.5)
    restored(before, noise(player, fullscreen, "New clip"), "New clip should start unfiltered")
    print("PASS: switching to a new file restored orientation and baseline noise", flush=True)
    if not orientation_only:
        gesture(player, "Q")
        time.sleep(2.1)
        if noise(player, fullscreen, "Ultra before exit") >= before * 0.95:
            raise RuntimeError("Could not enable Ultra on new clip")


def launch(exe, movie, second, output, fullscreen, orientation_only, ultra_only, baseline=None):
    log = movie.with_suffix(".log")
    args = [str(exe), "-I", "qt", f"--config={movie.with_suffix('.vlcrc')}", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask", "--no-qt-updates-notif",
            "--no-qt-system-tray", "--qt-name-in-title", "--no-video-title-show", "--no-osd", "--no-audio",
            "--fullscreen" if fullscreen else "--no-fullscreen", "--autoscale", "--qt-continue=0",
            "--avcodec-hw=none", f"--vout={output}", "--d3d11-upscale-mode=linear", "--file-caching=100",
            "--no-loop", "--repeat", "--input-repeat=0", "--file-logging", f"--logfile={log}", "--verbose=2", str(movie)]
    # Existing VLC profiles may still bind plain R to shuffle.
    args.insert(-1, "--key-random=r")
    with subprocess.Popen(args, cwd=exe.parent) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("No Qt window", player.qt))
            expect(player, "Startup", NORMAL, fullscreen, timeout=14)
            time.sleep(0.5)
            before = noise(player, fullscreen, "Startup noise")
            if baseline is not None:
                restored(baseline, before, "Relaunch should reset Ultra")
                print(f"PASS: after exiting with Ultra enabled, startup restored {baseline} -> {before}", flush=True)
            else:
                test_effects(player, fullscreen, before, orientation_only, ultra_only, second, output)
            player.close()
            return before
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(
                    term in line.lower() for term in ("using vout display module", "ultra", "voutdisplayevent 'key'",
                                                      "error:", "rotation", "orientation")))[-2200:], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", default="direct3d11")
    parser.add_argument("--fullscreen", action="store_true")
    part = parser.add_mutually_exclusive_group()
    part.add_argument("--orientation-only", action="store_true")
    part.add_argument("--ultra-only", action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-effects-") as temp:
        movie = Path(temp) / "A.mp4"
        second = Path(temp) / "B-next.mp4"
        data = gzip.decompress(args.fixture.read_bytes())
        movie.write_bytes(data)
        second.write_bytes(data)
        movie.with_suffix(".vlcrc").write_text("[qt]\n", encoding="utf-8")
        params = (args.vlc.resolve(), movie, second, args.output, args.fullscreen, args.orientation_only, args.ultra_only)
        baseline = launch(*params)
        if not args.orientation_only:
            launch(*params, baseline=baseline)


if __name__ == "__main__":
    main()
