import argparse
import ctypes as c
import gzip
import os
import subprocess
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path

from check_windows_controls import LEFT, RIGHT, VIDEO_WINDOW_CLASS, bind, post_message, send_key, windows
from check_windows_zoom_replay import (
    GDI, get_dc, release_dc, set_dpi_aware, set_foreground, viewport, wait_for,
)


SIZE = c.c_size_t
PSAPI = c.WinDLL("psapi", use_last_error=True)
KERNEL = c.WinDLL("kernel32", use_last_error=True)
get_gui_resources = bind("GetGuiResources", w.DWORD, w.HANDLE, w.DWORD)
get_handle_count = KERNEL.GetProcessHandleCount
get_handle_count.argtypes = (w.HANDLE, c.POINTER(w.DWORD))
get_handle_count.restype = w.BOOL

WM_CLOSE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0010, 0x0201, 0x0202
NAMES = {"01-first": 0, "02-middle": 1, "03-last": 2}
MIB = 1024 * 1024


class MemoryCounters(c.Structure):
    _fields_ = [("cb", w.DWORD), ("PageFaultCount", w.DWORD)] + [
        (name, SIZE) for name in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                 "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                 "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
                                 "PrivateUsage")]


get_memory = PSAPI.GetProcessMemoryInfo
get_memory.argtypes = (w.HANDLE, c.POINTER(MemoryCounters), w.DWORD)
get_memory.restype = w.BOOL


def sample_resources(process):
    handle = w.HANDLE(int(process._handle))
    counters = MemoryCounters()
    counters.cb = c.sizeof(counters)
    count = w.DWORD()
    if not get_memory(handle, c.byref(counters), counters.cb) or not get_handle_count(handle, c.byref(count)):
        raise c.WinError(c.get_last_error())
    return counters.PrivateUsage, count.value, get_gui_resources(handle, 0), get_gui_resources(handle, 1)


def color_channel(hwnd):
    if not hwnd or not (rect := viewport(hwnd)):
        return None
    x, y, width, height = rect
    dc = get_dc(None)
    if not dc:
        return None
    try:
        pixel = GDI.GetPixel(dc, x + width // 2, y + height // 2)
    finally:
        release_dc(None, dc)
    parts = [(pixel >> shift) & 255 for shift in (0, 8, 16)]
    channel = max(range(3), key=parts.__getitem__)
    return channel if parts[channel] > 150 and sum(parts) - parts[channel] < 100 else None


class Player:
    def __init__(self, process):
        self.process = process

    def find(self, category, title=None):
        return max((item for item in windows(self.process.pid) if item[1].startswith(category)
                    and item[4] and item[3] > 0 and (title is None or title in item[2])),
                   key=lambda item: item[3], default=(None,))[0]

    def qt(self):
        return self.find("Qt", "VLC media player")

    def video(self):
        return self.find(VIDEO_WINDOW_CLASS)

    def playing(self, name):
        wait_for(f"did not open {name}", lambda: self.find("Qt", f"{name}.mp4 - VLC media player")
                 and color_channel(self.video()) == NAMES[name], timeout=7)
        return time.monotonic()

    def click(self, x):
        toolbar = wait_for("bottom toolbar not found", lambda: self.find("Qt", "ControlsWidgetClassWindow"))
        _, _, _, height = viewport(toolbar)
        pos = x | (height // 2) << 16
        if not post_message(toolbar, WM_LBUTTONDOWN, 1, pos) or not post_message(toolbar, WM_LBUTTONUP, 0, pos):
            raise c.WinError(c.get_last_error())

    def close(self):
        if not post_message(self.qt(), WM_CLOSE, 0, 0):
            raise c.WinError(c.get_last_error())
        if self.process.wait(timeout=8) != 0:
            raise RuntimeError(f"VLC quit with status {self.process.returncode}")
        if windows(self.process.pid):
            raise RuntimeError("VLC left a window behind")


def toolbar(player, second_launch):
    play, previous, stop, next_file, date_toggle = 22, 59, 85, 111, 161
    player.click(next_file)
    player.playing("03-last")
    player.click(previous)
    player.playing("02-middle")
    if second_launch:
        print("PASS: restarting VLC restored name order after Date was selected", flush=True)
        return
    player.click(date_toggle)
    player.click(next_file)
    player.playing("01-first")
    send_key(player.qt(), LEFT)
    player.playing("02-middle")
    player.click(stop)
    wait_for("Stop did not remove the video window", lambda: player.video() is None, timeout=7)
    player.click(previous)
    player.playing("03-last")
    player.click(stop)
    wait_for("Stop did not remove the video window", lambda: player.video() is None, timeout=7)
    player.click(play)
    player.playing("03-last")
    print("PASS: Windows toolbar Play/Prev/Stop/Next and Date share name/date order with arrows", flush=True)


def resources(player):
    samples = []
    checkpoints = (8, 32, 64, 128, 256, 384, 512)
    for index in range(checkpoints[-1]):
        next_name = "03-last" if index % 2 == 0 else "02-middle"
        send_key(player.qt(), RIGHT if index % 2 == 0 else LEFT)
        player.playing(next_name)
        if index + 1 in checkpoints:
            samples.append(sample_resources(player.process))
    print(f"Windows resource counters at switches {checkpoints} "
          "(private MiB, handles, GDI, USER): "
          + str([(round(m / MIB, 1), h, g, u) for m, h, g, u in samples]), flush=True)
    growth = tuple(max(b[index] for b in samples[2:]) - max(a[index] for a in samples[:2]) for index in range(4))
    limits = (85 * MIB, 60, 10, 16)
    if any(increase > limit for increase, limit in zip(growth, limits)):
        raise RuntimeError(f"sustained Windows resource growth: {growth}")
    player.click(85)
    wait_for("Stop did not remove the last video window", lambda: player.video() is None, timeout=7)
    time.sleep(0.55)
    memory, handles, gdi, user = sample_resources(player.process)
    print(f"After closing the video output with Stop: {(round(memory / MIB, 1), handles, gdi, user)}", flush=True)
    player.click(22)
    player.playing("02-middle")
    print(f"PASS: resources stayed bounded across {checkpoints[-1]} mixed-resolution switches", flush=True)


def launch(exe, folder, check, second_launch=False):
    log = folder / f"vlc-{check.__name__}-{int(second_launch)}.log"
    config = folder / "saved-vlcrc"
    config.write_text("[qt]\nqt-fullscreen-folder-order=2\n", encoding="utf-8")
    args = [str(exe), "-I", "qt", f"--config={config}", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
            "--no-qt-updates-notif", "--no-qt-system-tray", "--qt-name-in-title",
            "--no-audio", "--qt-continue=0",
            "--avcodec-hw=none", "--vout=direct3d11", "--d3d11-upscale-mode=linear",
            "--file-logging", f"--logfile={log}", "--verbose=2", str(folder / "02-middle.mp4")]
    if check is resources:
        args.insert(-1, "--qt-fullscreen-folder-order=1")
        args.insert(-1, "--ignore-config")
    profile = folder / "profile"
    profile.mkdir(exist_ok=True)
    env = dict(os.environ, APPDATA=str(profile), LOCALAPPDATA=str(profile))
    with subprocess.Popen(args, cwd=exe.parent, env=env) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("VLC main window did not open", player.qt))
            player.playing("02-middle")
            check(player, second_launch) if check is toolbar else check(player)
            player.close()
            print("PASS: Windows close action exited with status 0 and no VLC windows", flush=True)
        finally:
            if process.poll() is None:
                process.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("--resources", action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-toolbar-") as directory:
        folder = Path(directory)
        for name, seconds in (("01-first", 300), ("02-middle", 200), ("03-last", 100)):
            fixture = args.fixtures / f"sample-{name[3:]}.mp4.gz"
            movie = folder / f"{name}.mp4"
            movie.write_bytes(gzip.decompress(fixture.read_bytes()))
            os.utime(movie, (1700000000 + seconds, 1700000000 + seconds))
        check = resources if args.resources else toolbar
        launch(args.vlc.resolve(), folder, check)
        if check is toolbar:
            launch(args.vlc.resolve(), folder, check, second_launch=True)


if __name__ == "__main__":
    main()
