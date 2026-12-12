"""Verify actual decoded pictures before and after timeline seeks in a long-GOP M2TS."""
import argparse
from ctypes import wintypes as w
import gzip
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time
from PIL import ImageGrab

from check_windows_controls import bind, windows
from check_windows_toolbar_resources import Player
from check_windows_zoom_replay import connect_rc, set_dpi_aware, set_foreground, viewport, wait_for

move = bind("SetCursorPos", w.BOOL, w.INT, w.INT)
mouse = bind("mouse_event", None, w.DWORD, w.DWORD, w.DWORD, w.DWORD, w.WPARAM)


def frame(player):
    hwnd = player.video()
    if not hwnd or not (rect := viewport(hwnd)):
        return None
    x, y, width, height = rect
    if min(width, height) < 180:
        return None
    # Some outputs give us the complete client area including pillarboxes.
    fit = min(width, round(height*8/7))
    x += (width-fit)//2
    width = fit
    row = ImageGrab.grab(bbox=(x, y+height//2, x+width, y+height//2+2)).convert("L")
    values = [row.getpixel((round(width*(58+48*i)/548), 0)) for i in range(10)]
    frame.values = values
    if values[0] < 200 or values[9] > 55 or any(55 < v < 200 for v in values):
        return None
    number = sum((v > 150) << i for i,v in enumerate(values[1:-1]))
    return number if number < 160 else None


def expect(player, label, lo, hi, timeout=5):
    previous = []
    def check():
        n = frame(player)
        if not previous or n != previous[-1]:
            previous.append(n)
        return (n,) if n is not None and lo <= n <= hi else None
    start = time.monotonic()
    try:
        return wait_for(f"{label} did not reach frames {lo}..{hi}", check, timeout=timeout)[0]
    except RuntimeError:
        print("Last observed luminance samples:", getattr(frame, "values", None), flush=True)
        raise
    finally:
        print(f"{label} in {time.monotonic()-start:.2f}s, displayed frames {previous[-12:]}", flush=True)


def length(remote):
    remote.settimeout(.4)
    received = b""
    for _ in range(6):
        remote.sendall(b"get_length\n")
        try:
            received += remote.recv(32768)
        except TimeoutError:
            pass
        values = re.findall(rb"(?:^|\n)([0-9]+)\r?\n", received)
        if values and int(values[-1]) > 0:
            return int(values[-1])
        time.sleep(.1)
    raise RuntimeError(f"VLC did not report a usable length: {received[-260:]!r}")


def audio_track(remote):
    remote.sendall(b"atrack\n")
    lines = b""
    for _ in range(6):
        try:
            lines += remote.recv(8192)
        except TimeoutError:
            continue
        match = re.search(rb"\| ([0-9]+) - [^\r\n]+ \*\r?\n",lines)
        if match:
            print(f"PASS: VLC selected audio track {int(match.group(1))} from private AAC PID",flush=True)
            return
        if b"atrack: returned" in lines:
            break
    raise RuntimeError(f"Missing active AAC track: {lines[-320:]!r}")


def slider(player):
    width, height = ImageGrab.grab().size
    move(width//2, height//2)
    time.sleep(.2)
    move(width//2, height-12)
    def strip():
        for hwnd, kind, title, area, visible in windows(player.process.pid):
            if kind.startswith("Qt") and visible and (rect := viewport(hwnd)):
                x, y, w, h = rect
                if w >= width-4 and 18 <= h <= 48 and abs(y+h-height) <= 4:
                    return rect
    rect = wait_for("No visible fullscreen timeline at bottom of screen", strip, timeout=4)
    print(f"Fullscreen timeline {rect}", flush=True)
    return rect


def point_at(strip, fraction):
    x, y, width, height = strip
    # Non-DVD strip reserves 160 logical pixels for volume, 16 for the gap.
    usable = width - round(176 * height/24)
    if not move(x+round((usable-1)*fraction), y+height//2):
        raise RuntimeError("Could not position cursor on seekbar")
    time.sleep(.060)


def click(strip, fraction, path=()):
    point_at(strip, fraction)
    mouse(2,0,0,0,0)
    try:
        for pos in path:
            point_at(strip, pos)
        time.sleep(.045)
    finally:
        mouse(4,0,0,0,0)


def check(player, remote, require_audio):
    set_foreground(wait_for("No video window", player.video))
    first = expect(player, "Start", 0, 38, timeout=12)
    expect(player, "Progress", first+4, first+16)
    seconds = length(remote)
    print(f"VLC length {seconds}s for 160 frames at 10 fps", flush=True)
    if seconds != 16:
        raise RuntimeError(f"Unexpected VLC duration {seconds}s")
    if require_audio:
        audio_track(remote)
    for target in (11,4,9,13):
        remote.sendall(f"seek {target}\n".encode())
        expect(player, f"Playing seek to {target}s", target*10-4, target*10+5)
    remote.sendall(b"pause\n")
    time.sleep(.4)
    strip = slider(player)
    for fraction in (.25,.75,.5,.95,.125):
        click(strip,fraction)
        target = round(160*fraction)
        actual = expect(player, f"Paused slider to {fraction:.1%}", target-4,target+3)
        time.sleep(.32)
        held = frame(player)
        if held is None or abs(held-actual) > 1:
            raise RuntimeError(f"Did not hold paused frame {actual}, now showing {held}")
    click(strip, .1, (.4,.8,.94,.5,.18,.625))
    actual = expect(player, "Paused scrub across both keyframes", 97,103)
    time.sleep(.35)
    if frame(player) != actual:
        raise RuntimeError("Old scrub request replaced the selected frame")
    remote.sendall(b"pause\n")
    expect(player, "Resume from last paused position", actual+5, actual+17)
    print("PASS: valid M2TS duration, visual progression, 4 running seeks, 5 paused seekbar clicks, drag and resume", flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--demux")
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--require-audio", action="store_true")
    args=parser.parse_args()
    set_dpi_aware()
    exe=args.vlc.resolve()
    with tempfile.TemporaryDirectory(prefix="vlc-m2ts-") as folder:
        movie=Path(folder)/"Chart.m2ts"
        log=movie.with_suffix(".log")
        movie.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1",0))
            port=reservation.getsockname()[1]
        command=[str(exe),"-I","qt","--ignore-config","--no-one-instance",
            "--no-one-instance-when-started-from-file","--no-qt-privacy-ask","--no-qt-updates-notif",
            "--no-qt-system-tray","--no-video-title-show","--no-osd","--fullscreen","--autoscale",
            "--qt-continue=0","--no-audio" if args.silent else "--aout=dummy",
            "--avcodec-hw=none","--vout=direct3d11",
            "--no-loop","--no-repeat","--input-repeat=0","--extraintf=rc","--rc-quiet",
            f"--rc-host=127.0.0.1:{port}","--verbose=2","--file-logging",f"--logfile={log}"]
        if args.silent:
            command.append("--file-caching=100")
        if args.demux:
            command.append(f"--demux={args.demux}")
        with subprocess.Popen(command+[str(movie)],cwd=exe.parent) as proc:
            player=Player(proc)
            try:
                with connect_rc(port) as remote:
                    check(player,remote,args.require_audio)
                    remote.sendall(b"quit\n")
                    if proc.wait(timeout=6):
                        raise RuntimeError("VLC process failed to exit cleanly")
            finally:
                if proc.poll() is None:
                    print("Last visible windows:", [t for t in windows(proc.pid) if t[4]][-10:],flush=True)
                    proc.terminate()
                    proc.wait(timeout=5)
                if log.exists():
                    lines=log.read_text(encoding="utf8",errors="replace").splitlines()
                    print("\n".join(line for line in lines if any(x in line.lower() for x in (
                        "using demux module", "m2ts", "length", "seek", "using vout", "error:", "pcr discont")))[-3000:], flush=True)


if __name__ == "__main__":
    main()
