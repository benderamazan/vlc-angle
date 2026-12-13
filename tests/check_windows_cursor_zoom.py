"""Exercise 1 and 0 using the real Windows cursor and rendered desktop colors."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import subprocess
import tempfile
import time

from check_windows_controls import VIDEO_WINDOW_CLASS, bind, post_message, send_key, windows

move = bind("SetCursorPos", w.BOOL, w.INT, w.INT)
position = bind("GetCursorPos", w.BOOL, c.POINTER(w.POINT))
metrics = bind("GetSystemMetrics", w.INT, w.INT)
get_dc = bind("GetDC", w.HDC, w.HWND)
release_dc = bind("ReleaseDC", w.INT, w.HWND, w.HDC)
get_pixel = c.WinDLL("gdi32").GetPixel
get_pixel.argtypes = (w.HDC, w.INT, w.INT)
get_pixel.restype = w.DWORD


def make_movie(path, width, height):
    # U increases left to right, V top to bottom. A blue/red sample therefore
    # locates a source pixel without depending on private variables or logs.
    def ramp(n):
        return bytes(78 + round(100 * i / (n - 1)) for i in range(n))

    chroma_x = ramp(width // 2) * (height // 2)
    chroma_y = b"".join(bytes([v]) * (width // 2) for v in ramp(height // 2))
    y = bytes([128]) * (width * height)
    with path.open("wb") as stream:
        stream.write(f"YUV4MPEG2 W{width} H{height} F1:1 Ip A1:1 C420jpeg\n".encode())
        for _ in range(6):
            stream.writelines((b"FRAME\n", y, chroma_x, chroma_y))


def verify(player, screen, movie):
    sw, sh = screen
    mw, mh = movie
    full = (0, 0, sw, sh)
    fit = (0, (sh - round(sw * mh / mw)) // 2, sw, round(sw * mh / mw))

    def window(prefix):
        return max((item for item in windows(player.pid)
                    if item[1].startswith(prefix) and item[4]),
                   key=lambda item: item[3], default=(None,))[0]

    def expect(label, area, crop, timeout=5):
        x, y, width, height = area
        left, top, cw, ch = crop
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline and player.poll() is None:
            hwnd = window(VIDEO_WINDOW_CLASS)
            if hwnd:
                dc = get_dc(None)
                try:
                    errors = []
                    for i, j in ((4, 4), (width - 5, 4), (width // 2, height // 2),
                                 (4, height - 5), (width - 5, height - 5)):
                        color = get_pixel(dc, x + i, y + j)
                        u = (left + i * cw / width) / mw
                        v = (top + j * ch / height) / mh
                        # Allow BT.601 vs BT.709 differences and YUV rounding.
                        errors.extend((abs((color >> 16 & 255) - (130 + 206 * (u - .5))),
                                       abs((color & 255) - (130 + 170 * (v - .5)))))
                    last = round(max(errors), 1)
                finally:
                    release_dc(None, dc)
                if last <= 13:
                    print(f"{label}: crop {crop}, max channel error {last}", flush=True)
                    return hwnd
            time.sleep(.05)
        raise RuntimeError(f"{label}: expected {crop}, max channel error {last}, exit {player.poll()}")

    hwnd = expect("Initial letterbox", fit, (0, 0, mw, mh), timeout=16)
    qt = window("Qt")
    bind("SetForegroundWindow", w.BOOL, w.HWND)(qt)
    time.sleep(.35)
    for label, u, v, repeat in (("Center", .5, .5, False),
                                 ("Recenter at 100%", .9, .9, True),
                                 ("Bottom edge", .5, .995, False),
                                 ("Upper left", .005, .005, False),
                                 ("Lower right", .995, .995, False),
                                 ("Off-center", .3, .35, False)):
        x, y, width, height = full if repeat else fit
        if not move(x + int(u * width), y + int(v * height)):
            raise c.WinError(c.get_last_error())
        time.sleep(.08)
        send_key(hwnd, ord("1"))
        # The second press acts within the existing central 1:1 crop.
        if repeat:
            cx, cy = mw / 2 + (u - .5) * sw, mh / 2 + (v - .5) * sh
        else:
            cx, cy = u * mw, v * mh
        left = round(max(0, min(cx - sw / 2, mw - sw)))
        top = round(max(0, min(cy - sh / 2, mh - sh)))
        hwnd = expect(label, full, (left, top, sw, sh))
        if label != "Center":
            send_key(hwnd, ord("0"))
            hwnd = expect("Reset", fit, (0, 0, mw, mh))
    post_message(qt, 0x0010, 0, 0)  # WM_CLOSE
    if player.wait(timeout=8):
        raise RuntimeError("VLC failed to close cleanly")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("--output", default="direct3d11")
    args = parser.parse_args()
    exe = args.vlc.resolve()
    bind("SetProcessDPIAware", w.BOOL)()
    screen = metrics(0), metrics(1)
    movie = (3 * screen[0] & ~1), 2 * screen[1]
    saved = w.POINT()
    if not position(c.byref(saved)):
        raise c.WinError(c.get_last_error())
    with tempfile.TemporaryDirectory(prefix="vlc-cursor-") as directory:
        path = Path(directory) / "coordinates.y4m"
        make_movie(path, *movie)
        command = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
                   "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
                   "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
                   "--no-osd", "--no-audio", "--fullscreen", "--autoscale", "--qt-continue=0",
                   "--avcodec-hw=none", f"--vout={args.output}", "--rawvid-fps=1/1", "--repeat", str(path)]
        with subprocess.Popen(command, cwd=exe.parent) as player:
            try:
                verify(player, screen, movie)
            finally:
                if player.poll() is None:
                    player.terminate()
                move(saved.x, saved.y)


if __name__ == "__main__":
    main()
