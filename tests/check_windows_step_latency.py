"""Time wheel-to-visible-frame latency on the active Windows desktop.

    python tests/check_windows_step_latency.py path/to/vlc.exe

Run the same command with each binary on the same desktop. Timings include
presentation, DWM and screen sampling. A wrong or missing frame fails the test,
but timing differences are reported without a machine-dependent cutoff.
"""
import argparse
import base64
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import statistics
import struct
import subprocess
import sys
import tempfile
import time

if sys.platform == "win32":
    from check_windows_controls import VIDEO_WINDOW_CLASS, bind, post_message, send_key, windows

FIXTURE = Path(__file__).with_name("step-frame-ids.mp4.b64")


def generate_fixture():
    """Reproduce the fixture with --generate and FFmpeg with libx264."""
    # 720p, B frames and long GOPs. The presentation ID is part of the video,
    # so an updated position counter or a repaint of an old frame cannot pass.
    with tempfile.TemporaryDirectory() as folder:
        mp4 = Path(folder) / "steps.mp4"
        command = ["ffmpeg", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt",
                   "yuv420p", "-s", "1280x720", "-r", "25", "-i", "-", "-c:v",
                   "libx264", "-threads", "1", "-qp", "12", "-g", "48", "-bf", "3",
                   "-x264-params", "scenecut=0:b-adapt=0", str(mp4)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for frame in range(120):
                # Reference white/gray, seven ID bits, black, then a textured
                # strip to confirm that the enhancement actually reached D3D.
                bits = [211 if frame & (1 << k) else 32 for k in range(7)]
                bars = b"".join(bytes([y]) * 40 for y in [211, 90, *bits, 32])
                texture = bytes([91, 101, 89, 97, 108, 96, 86, 99]) * 5
                row = bytes([64]) * 440 + bars + texture + bytes([64]) * 400
                encoder.stdin.write(row * 720 + bytes([128]) * (1280 * 360))
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError("FFmpeg could not encode test clip")
        FIXTURE.write_bytes(base64.encodebytes(mp4.read_bytes()))


@contextmanager
def read_screen_row(width, y):
    """Use one BitBlt per scan, so different bits never span two screenshots."""
    gdi = c.WinDLL("gdi32", use_last_error=True)

    def api(name, result, *types):
        fn = getattr(gdi, name)
        fn.restype, fn.argtypes = result, types
        return fn

    get_dc = bind("GetDC", w.HDC, w.HWND)
    release_dc = bind("ReleaseDC", w.INT, w.HWND, w.HDC)
    create_dc = api("CreateCompatibleDC", w.HDC, w.HDC)
    create_bitmap = api("CreateDIBSection", w.HANDLE, w.HDC, c.c_void_p, w.UINT,
                        c.POINTER(c.c_void_p), w.HANDLE, w.DWORD)
    select = api("SelectObject", w.HANDLE, w.HDC, w.HANDLE)
    blit = api("BitBlt", w.BOOL, w.HDC, w.INT, w.INT, w.INT, w.INT,
               w.HDC, w.INT, w.INT, w.DWORD)
    screen = get_dc(None)
    memory = create_dc(screen)
    data = c.c_void_p()
    header = struct.pack("<IiiHHIIiiII", 40, width, -1, 1, 32, 0, 0, 0, 0, 0, 0)
    bitmap = create_bitmap(screen, header, 0, c.byref(data), None, 0)
    old = select(memory, bitmap)

    def read():
        if not blit(memory, 0, 0, width, 1, screen, 0, y, 0x00CC0020) or not gdi.GdiFlush():
            raise c.WinError(c.get_last_error())
        return c.string_at(data, width * 4)[1::4]  # green channel, monochrome video

    try:
        if not (screen and memory and bitmap and old and data):
            raise c.WinError(c.get_last_error())
        yield read
    finally:
        if old:
            select(memory, old)
        api("DeleteObject", w.BOOL, w.HANDLE)(bitmap)
        api("DeleteDC", w.BOOL, w.HDC)(memory)
        release_dc(None, screen)


def decode(row, center, width):
    unit = width / 32
    bars = [row[round(center + (i - 4.5) * unit)] for i in range(10)]
    if bars[0] < 185 or not 55 < bars[1] < 165 or bars[9] > 55:
        return None
    if any(55 < level < 185 for level in bars[2:9]):
        return None
    number = sum(1 << i for i, level in enumerate(bars[2:9]) if level >= 185)
    texture = row[round(center + 5.15 * unit):round(center + 5.85 * unit)]
    return number, bars[1], texture


def wait_for(player, label, probe, timeout=8):
    until = time.perf_counter() + timeout
    while player.poll() is None and time.perf_counter() < until:
        value = probe()
        if value is not None:
            return value
        time.sleep(.002)
    raise RuntimeError(f"{label} timed out, VLC exit={player.poll()}")


def verify(player, sw, sh, read):
    def window(prefix):
        return max((entry for entry in windows(player.pid)
                    if entry[1].startswith(prefix) and entry[3] > 0 and entry[4]),
                   key=lambda entry: entry[3], default=(None,))[0]

    hwnd = wait_for(player, "video output", lambda: window(VIDEO_WINDOW_CLASS), 20)
    qt = wait_for(player, "Qt window", lambda: window("Qt"))
    bind("SetForegroundWindow", w.BOOL, w.HWND)(qt)
    cx, cy = sw // 2, sh // 2
    fit = min(sw, round(sh * 16 / 9))
    center, width = cx, fit

    def sample():
        return decode(read(), center, width)

    def current(label, accept=lambda value: True):
        def check():
            value = sample()
            if value and value[0] == frame and accept(value):
                return value
        return wait_for(player, f"{label}, expected frame {frame}", check)

    # Some decoders don't produce a first picture with --start-paused. Start
    # normally and pause after the initial pictures have actually appeared.
    def playing():
        value = sample()
        if value and value[0] >= 5:
            return value

    wait_for(player, "initial playback", playing, 16)
    send_key(hwnd, 0x20)  # Space
    time.sleep(.4)
    frame, _, _ = wait_for(player, "paused frame", sample)
    if frame >= 79:
        raise RuntimeError(f"Too few frames left after pausing at {frame}")
    time.sleep(.15)
    current("paused output")
    print(f"Desktop {sw}x{sh}, initial frame {frame}", flush=True)

    def post(event, flags, x, y):
        if not post_message(hwnd, event, flags, x | y << 16):
            raise c.WinError(c.get_last_error())

    def drag(modifier, start, end):
        post(0x0201, modifier | 1, *start)
        time.sleep(.05)
        post(0x0200, modifier | 1, *end)
        time.sleep(.05)
        post(0x0202, modifier, *end)

    def run(mode):
        nonlocal frame
        for label, direction in (("forward", 1), ("reverse", -1), ("return", 1)):
            durations = []
            start = frame
            for _ in range(10):
                previous = frame
                begin = time.perf_counter()
                post(0x020A, ((120 * direction) & 0xffff) << 16, cx, cy)

                def advanced():
                    observed = sample()
                    if observed and observed[0] != previous:
                        return observed[0]

                frame = wait_for(player, f"{mode} {label} from {previous}", advanced)
                durations.append(1000 * (time.perf_counter() - begin))
                if frame != previous + direction:
                    raise RuntimeError(f"{mode} {label}: {previous} -> {frame}")
            print(f"{mode} {label} {start}->{frame}: first={durations[0]:.1f} "
                  f"median={statistics.median(durations):.1f} max={max(durations):.1f} ms "
                  f"samples={[round(v, 1) for v in durations]}", flush=True)

    run("plain")
    drag(4, (cx - fit // 4, cy - sh // 12), (cx + fit // 4, cy + sh // 12))
    width = 2 * sw
    current("Shift zoom")
    drag(8, (cx, cy), (cx + sw // 16, cy))
    center += sw // 16
    _, gray, _ = current("Ctrl pan")
    send_key(hwnd, 0x7B)  # F12 bound to the normal +0.25 EV action
    _, exposed, _ = current("exposure", lambda value: value[1] >= gray + 3)
    print(f"Shift zoom, Ctrl pan and exposure verified, gray {gray}->{exposed}", flush=True)
    run("zoom+EV")

    def toggle(count):
        for _ in range(count):
            send_key(hwnd, ord("Q"))
            time.sleep(.09)
        time.sleep(.55)  # Keep shader warm-up and double-tap detection out of timings.

    def difference(a, b):
        return statistics.mean(abs(i - j) for i, j in zip(a, b))

    regular = None
    for mode, taps in (("Ultra", 1), ("Ultra+", 2)):
        _, _, off = current("unfiltered texture")
        toggle(taps)
        _, _, on = current(mode, lambda value: difference(value[2], off) > .3 and
                           (regular is None or difference(value[2], regular) > .2))
        if mode == "Ultra":
            regular = on
        print(f"{mode} visible texture change {difference(on, off):.2f}", flush=True)
        run("zoom+EV+" + mode)
        _, _, filtered = current(mode, lambda value: abs(value[1] - exposed) <= 2
                                  and difference(value[2], off) > .3)
        toggle(1)
        current(mode + " off", lambda value: difference(value[2], filtered) > .3)
    if not post_message(qt, 0x0010, 0, 0) or player.wait(timeout=10):
        raise RuntimeError("VLC did not close cleanly")
    print("PASS: 120 consecutive wheel steps verified on D3D11", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vlc", type=Path, nargs="?")
    parser.add_argument("--generate", action="store_true", help="rebuild fixture with FFmpeg")
    args = parser.parse_args()
    if args.generate:
        return generate_fixture()
    if not args.vlc:
        parser.error("vlc.exe is required")
    exe = args.vlc.resolve()
    bind("SetProcessDPIAware", w.BOOL)()
    metrics = bind("GetSystemMetrics", w.INT, w.INT)
    sw, sh = metrics(0), metrics(1)
    with tempfile.TemporaryDirectory(prefix="vlc-wheel-") as folder:
        path = Path(folder) / "steps.mp4"
        path.write_bytes(base64.b64decode(FIXTURE.read_bytes()))
        args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
                "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
                "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
                "--no-osd", "--no-audio", "--fullscreen", "--autoscale", "--qt-continue=0",
                "--avcodec-hw=none", "--vout=direct3d11", "--d3d11-upscale-mode=linear",
                "--hotkeys-y-wheel-mode=4", "--key-exposure-up=F12", str(path)]
        with subprocess.Popen(args, cwd=exe.parent) as player:
            try:
                with read_screen_row(sw, sh // 2) as read:
                    verify(player, sw, sh, read)
            finally:
                if player.poll() is None:
                    player.terminate()


if __name__ == "__main__":
    main()
