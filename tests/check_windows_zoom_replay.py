import argparse
import ctypes as c
import socket
import statistics
import subprocess
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path

from check_windows_controls import VIDEO_WINDOW_CLASS, bind, post_message, send_key, windows


GDI = c.WinDLL("gdi32", use_last_error=True)
GDI.GetPixel.argtypes = [w.HDC, c.c_int, c.c_int]
GDI.GetPixel.restype = w.DWORD
get_dc = bind("GetDC", w.HDC, w.HWND)
release_dc = bind("ReleaseDC", c.c_int, w.HWND, w.HDC)
get_client_rect = bind("GetClientRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
client_to_screen = bind("ClientToScreen", w.BOOL, w.HWND, c.POINTER(w.POINT))
set_foreground = bind("SetForegroundWindow", w.BOOL, w.HWND)
set_dpi_aware = bind("SetProcessDPIAware", w.BOOL)

WIDTH, HEIGHT = 320, 180
PHASE_FIRST, PHASE_END = "first", "end"
MK_SHIFT, MK_CTRL = 4, 8
INPUT_POINTS = tuple((0.059 + index * 0.084, 0.52) for index in range(11))


def wait_for(description, probe, timeout=18):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = probe()
        if result:
            return result
        time.sleep(0.035)
    raise RuntimeError(description)


def viewport(hwnd):
    origin = w.POINT()
    rect = w.RECT()
    if not get_client_rect(hwnd, c.byref(rect)) or not client_to_screen(hwnd, c.byref(origin)):
        return None
    return origin.x, origin.y, rect.right, rect.bottom


def read_frame(hwnd):
    if not hwnd or not (view := viewport(hwnd)):
        return None
    left, top, width, height = view
    if min(width, height) < 20:
        return None
    dc = get_dc(None)
    if not dc:
        return None
    try:
        colors = [GDI.GetPixel(dc, left + int(width * x), top + int(height * y))
                  for x, y in INPUT_POINTS]
    finally:
        release_dc(None, dc)

    if any(pixel == 0xFFFFFFFF or not 75 <= (pixel >> 8 & 255) <= 153 for pixel in colors):
        return None

    phase = PHASE_FIRST if statistics.median(pixel >> 16 & 255 for pixel in colors) < 128 else PHASE_END
    bands = tuple(round(((pixel & 255) - 32) / 27) for pixel in colors)
    return phase, (width, height), bands


def distance(first, second):
    return sum(a != b for a, b in zip(first, second))


def drag(hwnd, from_point, to_point, modifier):
    _, _, width, height = viewport(hwnd)

    def send(event, flags, coordinates):
        x, y = int(coordinates[0] * width), int(coordinates[1] * height)
        if not post_message(hwnd, event, flags, x | y << 16):
            raise c.WinError(c.get_last_error())
        time.sleep(0.045)

    send(0x0201, modifier | 1, from_point)
    send(0x0200, modifier | 1, to_point)
    send(0x0202, modifier, to_point)


def connect_rc(port):
    def connect():
        try:
            return socket.create_connection(("127.0.0.1", port), timeout=0.35)
        except OSError:
            return None
    return wait_for("VLC did not expose its local transport interface", connect, timeout=7)


def verify(exe, fixture, log, repeat):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
            "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
            "--no-osd", "--no-audio", "--fullscreen", "--autoscale", "--qt-continue=0",
            "--avcodec-hw=none", "--vout=direct3d11", "--d3d11-upscale-mode=linear",
            "--file-caching=100", "--no-loop", "--input-repeat=0", "--extraintf=rc",
            "--repeat" if repeat else "--no-repeat", "--rc-quiet", f"--rc-host=127.0.0.1:{port}",
            "--verbose=2", "--file-logging", f"--logfile={log}", str(fixture)]

    process = subprocess.Popen(args, cwd=exe.parent)
    try:
        def control_window(prefix):
            return max((entry for entry in windows(process.pid)
                        if entry[1].startswith(prefix) and entry[3] > 0 and entry[4]),
                       key=lambda entry: entry[3], default=(None,))[0]

        def video():
            return control_window(VIDEO_WINDOW_CLASS)

        def frame(description, accept=lambda frame: True, timeout=18):
            def sample():
                value = read_frame(video())
                return value if value and accept(value) else None
            return wait_for(description, sample, timeout)

        with connect_rc(port) as remote:
            qt = wait_for("QWidget window did not appear", lambda: control_window("Qt"))
            set_foreground(qt)
            _, fit_size, fit = frame("first stripe phase did not display",
                                     lambda f: f[0] == PHASE_FIRST and f[1][0] > WIDTH and f[1][1] > HEIGHT)

            drag(video(), (0.24, 0.22), (0.63, 0.62), MK_SHIFT)
            _, _, zoom = frame("shift selection did not change screen pixels",
                               lambda f: f[0] == PHASE_FIRST and distance(f[2], fit) >= 5)

            drag(video(), (0.68, 0.50), (0.40, 0.50), MK_CTRL)
            _, pan_size, panned = frame("Ctrl pan did not move the selected crop",
                                        lambda f: f[0] == PHASE_FIRST and distance(f[2], zoom) >= 5)
            end = frame("clip never reached its last temporal phase", lambda f: f[0] == PHASE_END)
            if distance(end[2], panned) > 1:
                raise RuntimeError(f"viewport changed before EOF: pan={panned}, EOF={end[2]}")

            if not repeat:
                wait_for("video output did not close at manual EOF", lambda: not video())
                remote.sendall(b"play\n")

            replay = frame("clip did not show its beginning on restart", lambda f: f[0] == PHASE_FIRST)
            if replay[1] != pan_size or distance(replay[2], panned) > 1:
                raise RuntimeError(f"replay lost pan or zoom: expected {(pan_size, panned)}, got {replay[1:]}")
            print(f"PASS: {'automatic repeat' if repeat else 'manual playback after EOF'} retained viewport {panned}", flush=True)

            def expect_fit(key):
                send_key(video(), ord(key))
                frame(f"{key} did not restore the full frame at fit size",
                      lambda f: f[1] == fit_size and distance(f[2], fit) <= 1, timeout=5)

            def expect_native(key):
                send_key(video(), ord(key))
                frame(f"{key} did not display the frame at exact source-pixel size",
                      lambda f: f[1] == (WIDTH, HEIGHT) and distance(f[2], fit) <= 1, timeout=5)

            expect_native("1")
            expect_fit("0")
            expect_native("O")
            expect_fit("0")
            expect_native("O")
            expect_fit("O")
            print("PASS: 1 native size, 0 fit, O stock autoscale toggle", flush=True)
            remote.sendall(b"quit\n")
            process.wait(timeout=6)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--manual", action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-win-zoom-") as directory:
        log = Path(directory) / "vlc.log"
        try:
            verify(args.vlc.resolve(), args.fixture.resolve(), log, not args.manual)
        except Exception:
            if log.exists():
                diagnostics = (line for line in log.read_text(encoding="utf-8", errors="replace").splitlines()
                               if any(key in line for key in ("inspection", "direct3d11", "switch", "repeat")))
                print("\n".join(diagnostics), flush=True)
            raise


if __name__ == "__main__":
    main()
