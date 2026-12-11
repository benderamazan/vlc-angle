import argparse
import ctypes as c
import gzip
import re
import socket
import subprocess
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path

from PIL import Image

from check_windows_controls import bind, post_message, send_key, windows, VIDEO_WINDOW_CLASS


GDI = c.WinDLL("gdi32", use_last_error=True)
HD = w.HDC
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEWHEEL = 0x0200, 0x0201, 0x0202, 0x020A
MK_LBUTTON, MK_SHIFT, MK_CONTROL = 1, 4, 8

get_dc = bind("GetDC", HD, w.HWND)
release_dc = bind("ReleaseDC", c.c_int, w.HWND, HD)
get_client_rect = bind("GetClientRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
client_to_screen = bind("ClientToScreen", w.BOOL, w.HWND, c.POINTER(w.POINT))
set_foreground = bind("SetForegroundWindow", w.BOOL, w.HWND)


def gdi(name, result, *args):
    function = getattr(GDI, name)
    function.argtypes = args
    function.restype = result
    return function


color_at = gdi("GetPixel", w.DWORD, HD, c.c_int, c.c_int)


def read_pixels(hwnd, samples):
    rect = w.RECT()
    if not get_client_rect(hwnd, c.byref(rect)) or min(rect.right, rect.bottom) < 10:
        return None
    origin = w.POINT(0, 0)
    if not client_to_screen(hwnd, c.byref(origin)):
        return None
    context = get_dc(None)
    if not context:
        return None
    try:
        colors = tuple(color_at(context, origin.x + int(rect.right * x), origin.y + int(rect.bottom * y))
                       for x, y in samples)
        return colors if all(color != 0xffffffff for color in colors) else None
    finally:
        release_dc(None, context)


def snapshot_pixels(path, samples):
    with Image.open(path) as picture:
        frame = picture.convert("RGB")
    colors = []
    for x, y in samples:
        red, green, blue = frame.getpixel((int(x * frame.width), int(y * frame.height)))
        colors.append(red | (green << 8) | (blue << 16))
    return tuple(colors)


BITS = tuple(((25 + 28 * bit) / 256, 64 / 144) for bit in range(8))
GRID = tuple((x / 12, y / 8) for y in range(1, 8) for x in range(1, 12))


def remote_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def remote_connect(port):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            connection = socket.create_connection(('127.0.0.1', port), timeout=0.5)
            return connection
        except OSError:
            time.sleep(0.05)
    raise RuntimeError('VLC control socket did not open')


def frame_number(pixels):
    if pixels is None or any(abs((color & 255) - ((color >> 8) & 255)) > 35 or
                             abs((color & 255) - ((color >> 16) & 255)) > 35 for color in pixels):
        return None
    return sum(1 << bit for bit, color in enumerate(pixels) if color & 255 > 128)


def point(hwnd, location):
    rect = w.RECT()
    if not get_client_rect(hwnd, c.byref(rect)):
        raise c.WinError(c.get_last_error())
    return w.POINT(int(rect.right * location[0]), int(rect.bottom * location[1]))


def message(hwnd, event, flags, p):
    if not post_message(hwnd, event, flags, (p.x & 0xffff) | ((p.y & 0xffff) << 16)):
        raise c.WinError(c.get_last_error())


def wheel(hwnd, direction):
    p = point(hwnd, (0.5, 0.5))
    if not client_to_screen(hwnd, c.byref(p)):
        raise c.WinError(c.get_last_error())
    message(hwnd, WM_MOUSEWHEEL, ((direction * 120) & 0xffff) << 16, p)


def drag(hwnd, start, end, modifier):
    start, end = point(hwnd, start), point(hwnd, end)
    message(hwnd, WM_LBUTTONDOWN, MK_LBUTTON | modifier, start)
    time.sleep(0.04)
    message(hwnd, WM_MOUSEMOVE, MK_LBUTTON | modifier, end)
    time.sleep(0.04)
    message(hwnd, WM_LBUTTONUP, modifier, end)


def verify(exe, disc, output, viewport, disc_mode):
    log = disc.parent / f"{output}.log"
    port = remote_port()
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
            "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
            "--no-osd", "--disc-caching=80", "--file-caching=80", "--no-audio",
            "--avcodec-hw=none", f"--vout={output}", "--hotkeys-y-wheel-mode=4",
            f"--snapshot-path={disc.parent}", "--snapshot-format=png", "--snapshot-sequential",
            "--snapshot-width=256", "--snapshot-height=144", "--no-snapshot-preview",
            "--extraintf=rc", "--rc-quiet", f"--rc-host=127.0.0.1:{port}",
            "--file-logging", f"--logfile={log}", "--verbose=2"]
    if output == "direct3d11":
        args.append("--d3d11-upscale-mode=processor")
    args.append(disc.as_uri().replace('file:', 'dvdsimple:', 1) + '#2' if disc_mode == "simple" else str(disc))
    with subprocess.Popen(args, cwd=exe.parent) as player:
        try:
            remote = remote_connect(port)
        except RuntimeError:
            player.terminate()
            raise
        def visible(class_start, title_end=None):
            return max((win for win in windows(player.pid) if win[1].startswith(class_start) and
                        win[4] and win[3] > 0 and (title_end is None or win[2].endswith(title_end))),
                        key=lambda win: win[3], default=(None,))[0]

        def wait_for(label, probe, timeout=8):
            deadline = time.monotonic() + timeout
            while player.poll() is None and time.monotonic() < deadline:
                result = probe()
                if result:
                    return result
                time.sleep(0.02)
            raise RuntimeError(f"{label}; current windows: {windows(player.pid)}")

        def video():
            return visible(VIDEO_WINDOW_CLASS)

        def snapshot(samples):
            before = set(disc.parent.glob('*.png'))
            remote.sendall(b'snapshot\n')

            def loaded():
                for path in set(disc.parent.glob('*.png')) - before:
                    try:
                        return snapshot_pixels(path, samples)
                    except (OSError, ValueError):
                        continue
                return None

            try:
                return wait_for('rendered snapshot', loaded, 0.75)
            except RuntimeError:
                return None  # Output can briefly disappear when leaving the menu.

        def frame():
            return frame_number(snapshot(BITS))

        def is_frame(value):
            return value is not None and 8 <= value < 120

        trace = []

        def expect(number):
            trace.append(wait_for(f"frame {number} after {trace}", lambda: frame() == number) and number)
            time.sleep(0.10)
            if frame() != number:
                raise RuntimeError(f"DVD did not stay paused on frame {number}, showed {frame()}")

        try:
            qt = wait_for("VLC main window", lambda: visible("Qt", "VLC media player"))
            set_foreground(qt)
            wait_for("first native DVD window", video)
            if disc_mode == "iso":
                wait_for("initial DVD snapshot", lambda: snapshot(GRID))
                send_key(video(), 0x28)
                time.sleep(0.18)
                send_key(video(), 0x0D)
            wait_for("title frame IDs", lambda: n if is_frame(n := frame()) else None, 12)
            time.sleep(0.14)
            send_key(video(), ord("E"))
            time.sleep(0.22)
            current = frame()
            if not is_frame(current):
                raise RuntimeError(f"invalid frame after E: {current}")
            trace.append(current)
            if frame() != current:
                raise RuntimeError(f"E failed to pause the DVD title at {current}, now {frame()}")
            send_key(video(), ord("E"))
            expect(current + 1)
            wheel(video(), +1)
            expect(current + 2)
            wheel(video(), -1)
            expect(current + 1)
            wheel(video(), -1)
            expect(current)
            print(f"PASS: {output} Windows DVD UI ({disc_mode}) showed {trace}", flush=True)

            if viewport:
                can_read_display = frame_number(read_pixels(video(), BITS)) == current
                original = read_pixels(video(), GRID) if can_read_display else None
                drag(video(), (0.13, 0.15), (0.62, 0.68), MK_SHIFT)
                time.sleep(0.3)
                zoomed = read_pixels(video(), GRID) if can_read_display else None
                drag(video(), (0.48, 0.50), (0.70, 0.55), MK_CONTROL)
                time.sleep(0.3)
                panned = read_pixels(video(), GRID) if can_read_display else None
                remote.sendall(b'quit\n')
                player.wait(timeout=5)
                logs = log.read_text(encoding="utf-8", errors="replace")
                changes = re.findall(r'video inspection (?:zoom|pan) source (-?\d+,-?\d+ \d+x\d+)', logs)
                if len(changes) != 2 or changes[0] == changes[1]:
                    raise RuntimeError(f"DVD Shift selection or Control drag was ignored: {changes}")
                if original is not None and (original == zoomed or zoomed == panned):
                    raise RuntimeError("DVD viewport did not change the sampled on-screen pixels")
                print(f"PASS: {output} DVD native Shift zoom and Control pan updated source rectangles {changes}",
                      flush=True)
        except Exception:
            if player.poll() is None:
                remote.sendall(b'quit\n')
            try:
                player.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                relevant = [line for line in lines if any(needle in line for needle in
                            ("using vout display", " 'key'", "control type", "DVDNAV_", "hardware",
                             "interactive", "using access_demux", "could not", "error:", "snapshot", "image encoder"))]
                print("\n".join(relevant[-40:]), flush=True)
            raise
        finally:
            remote.close()
            if player.poll() is None:
                player.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", default="direct3d11")
    parser.add_argument("--keys-only", action="store_true")
    parser.add_argument("--disc-mode", choices=("iso", "simple", "bov"), default="iso")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vlc-dvd-ui-") as temporary:
        disc = Path(temporary) / "Numbered DVD frames.iso"
        disc.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        verify(args.vlc.resolve(), disc, args.output, not args.keys_only, args.disc_mode)


if __name__ == "__main__":
    main()
