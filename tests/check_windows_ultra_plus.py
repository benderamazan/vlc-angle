"""Measure OFF / Q / double Q on D3D11, interactive DVD and legacy D3D9."""
import argparse
import gzip
import lzma
import math
from pathlib import Path
import socket
import subprocess
import tempfile
import time
from typing import NamedTuple

from PIL import ImageGrab, ImageStat

from check_windows_controls import RIGHT, map_key, send_key
from check_windows_dvd_effects import menu
from check_windows_effects import (
    NORMAL, Player, expect, foreground, gesture, key_event, noise, restored,
    set_dpi_aware, set_foreground, viewport, wait_for,
)
from check_windows_zoom_replay import connect_rc


class Reading(NamedTuple):
    mean: float
    grain: float
    chroma: float
    stripes: float
    darkest: int
    lightest: int


def sample(image):
    """Measure inside each patch, leaving eight source pixels around its border."""
    w, h = image.size

    def crop(left, top):
        return image.crop((round(left*w/320), round(top*h/180),
                           round((left+120)*w/320), round((top+48)*h/180)))

    gray = ImageStat.Stat(crop(24, 28).convert("L"))
    uv = ImageStat.Stat(crop(176, 28).convert("YCbCr")).stddev
    stripes = ImageStat.Stat(crop(24, 104).convert("L")).stddev[0]
    edge = crop(176, 104).convert("L").getextrema()
    return Reading(round(gray.mean[0], 3), round(gray.stddev[0], 3),
                   round(math.hypot(uv[1], uv[2]), 3), round(stripes, 3), *edge)


def capture(player):
    hwnd = player.video()
    if not hwnd or not (rect := viewport(hwnd)):
        return None
    x, y, width, height = rect
    if width < 300 or height < 160 or min(x, y) < 0 or abs(width-height*16/9) > 6:
        return None
    return ImageGrab.grab(bbox=(x, y, x+width, y+height)).convert("RGB")


def markers(player):
    image = capture(player)
    if image is None:
        return None
    w, h = image.size
    left, center, right = [min(image.getpixel((round(x*w/320), round(9*h/180)))) > 205
                           for x in (18, 160, 302)]
    return (1 if left else 2, int(center)) if left != right else None


def measure(player, label):
    def read():
        image = capture(player)
        if image is None:
            return None
        value = sample(image)
        return value if value.lightest-value.darkest > 100 else None

    value = wait_for(f"No test pattern during {label}", read, timeout=6)
    print(f"{label}: {value}", flush=True)
    return value


def tap_q(player, double=False):
    # The helper sends real key-down/up pairs ~120 ms apart. Never wait for
    # a screenshot or shader compilation in between the two physical taps.
    gesture(player, "Q", double=double)
    # gesture already waited 440 ms after the last release. Leave additional
    # time for the first draw with a newly compiled shader on software D3D.
    time.sleep(.35)


def triple_q(player):
    qt = player.qt()
    set_foreground(qt)
    wait_for("VLC did not gain focus", lambda: foreground() == qt, timeout=4)
    q = ord("Q")
    scan = map_key(q, 0)
    for _ in range(3):
        key_event(q, scan, 0, 0)
        try:
            time.sleep(.04)
        finally:
            key_event(q, scan, 2, 0)
        time.sleep(.075)
    time.sleep(.55)


def hold_q(player, regular):
    qt = player.qt()
    set_foreground(qt)
    wait_for("VLC did not gain focus", lambda: foreground() == qt, timeout=4)
    q = ord("Q")
    scan = map_key(q, 0)
    key_event(q, scan, 0, 0)
    try:
        # Simulate typematic repeat explicitly. Windows injected keystrokes
        # need repeated key-downs with no intervening key-up.
        time.sleep(.18)
        key_event(q, scan, 0, 0)
        time.sleep(.35)
        same(regular, measure(player, "Q held, first repeat"), "Repeated key-down")
        for _ in range(3):
            key_event(q, scan, 0, 0)
            time.sleep(.07)
        time.sleep(.25)
        same(regular, measure(player, "Q held, later repeats"), "Typematic repeat")
    finally:
        key_event(q, scan, 2, 0)
    time.sleep(.5)
    same(regular, measure(player, "Q released"), "Held key release")


def same(expected, observed, label):
    for field in ("mean", "grain", "chroma", "stripes"):
        if abs(getattr(expected, field)-getattr(observed, field)) > .20:
            raise RuntimeError(f"{label}: {field} changed from {expected} to {observed}")


def quality(off, regular, plus):
    if min(off.grain, off.chroma, off.stripes) < 2 or regular.grain >= off.grain * .95:
        raise RuntimeError("Chart or standard Q did not show sufficient measurable variation")
    if abs(plus.mean-off.mean) > 1:
        raise RuntimeError("Ultra+ shifted the mean brightness")
    if plus.grain >= regular.grain or plus.chroma >= regular.chroma:
        raise RuntimeError("Ultra+ did not improve both gray and chroma noise compared with Q")
    if plus.stripes <= regular.stripes or plus.stripes < off.stripes * .65:
        raise RuntimeError("Ultra+ did not retain enough fine stripe contrast")
    if plus.darkest < off.darkest-3 or plus.lightest > off.lightest+3:
        raise RuntimeError("Ultra+ produced overshoot at the sharp diagonal")
    print("PASS: Ultra+ vs Q, "
          f"gray noise {100*(plus.grain/regular.grain-1):+.1f}%, "
          f"color noise {100*(plus.chroma/regular.chroma-1):+.1f}%, "
          f"fine stripe contrast {100*(plus.stripes/regular.stripes-1):+.1f}%", flush=True)


def test_chart(player, remote):
    initial = wait_for("No chart", lambda: markers(player), timeout=16)
    wait_for("No playback", lambda: (m := markers(player)) and m[1] != initial[1], timeout=4)
    remote.sendall(b"pause\n")
    time.sleep(.4)
    paused = wait_for("Missing pause marker", lambda: markers(player))
    for _ in range(10):
        time.sleep(.09)
        if markers(player) != paused:
            raise RuntimeError("Could not pause chart")
    off = measure(player, "Paused, original")
    tap_q(player)
    regular = measure(player, "Paused, single Q, Ultra")
    tap_q(player)
    same(off, measure(player, "Delayed Q after Ultra"), "Disable standard Ultra")
    tap_q(player, double=True)
    plus = measure(player, "Paused, double Q, Ultra+")
    quality(off, regular, plus)
    gesture(player, "2", 1)
    brighter = measure(player, "Ultra+ with exposure +0.25")
    ev = 2.2 * math.log2(brighter.mean/plus.mean)
    if abs(ev-.25) > .06:
        raise RuntimeError(f"Unexpected exposure change {ev:+.3f} EV")
    gesture(player, "2", double=True)
    same(plus, measure(player, "Ultra+ exposure reset"), "Exposure reset")
    tap_q(player)
    same(off, measure(player, "Q after Ultra+"), "Disable Ultra+")
    hold_q(player, regular)
    tap_q(player)
    same(off, measure(player, "Q after held Q"), "Disable held Ultra")
    triple_q(player)
    same(off, measure(player, "Three rapid Q presses"), "Third tap should disable Ultra+")
    if markers(player) != paused:
        raise RuntimeError("Effect changes did not stay paused")
    print("PASS: paused redraw, exposure, Q, double Q, off, triple and held Q", flush=True)
    tap_q(player, double=True)
    same(plus, measure(player, "Double Q again"), "Reactivate Ultra+")
    remote.sendall(b"pause\n")
    wait_for("No second half", lambda: (m := markers(player)) and m[0] == 2, timeout=15)
    wait_for("No repeat", lambda: (m := markers(player)) and m[0] == 1, timeout=12)
    time.sleep(.5)
    same(plus, measure(player, "After repeat"), "Repeat")
    send_key(player.qt(), RIGHT)
    wait_for("No next movie", lambda: player.find("Qt", "B-next.mp4 - VLC media player"), timeout=8)
    time.sleep(.6)
    same(off, measure(player, "After switching clips"), "New clip")
    print("PASS: Ultra+ retained across EOF, next clip unfiltered", flush=True)


def test_dvd(player):
    hwnd = menu(player, timeout=15)
    send_key(hwnd, 0x28)
    hwnd = menu(player, timeout=4, lower_selected=True)
    send_key(hwnd, 0x0D)
    expect(player, "DVD title", NORMAL, True, timeout=12)
    time.sleep(.6)
    off = noise(player, True, "DVD unfiltered")
    tap_q(player)
    regular = noise(player, True, "DVD Ultra")
    tap_q(player)
    restored(off, noise(player, True, "DVD delayed Q"), "DVD disable standard Ultra")
    tap_q(player, double=True)
    plus = noise(player, True, "DVD Ultra+")
    if off < 1 or regular >= off*.95 or plus >= regular:
        raise RuntimeError(f"Insufficient DVD noise reduction {off} -> {regular} -> {plus}")
    tap_q(player)
    restored(off, noise(player, True, "DVD Ultra+ off"), "DVD disable")
    tap_q(player, double=True)
    restored(plus, noise(player, True, "DVD Ultra+ again"), "DVD reactivate")
    # The menu must still work when the title returns with its effect active.
    hwnd = menu(player, timeout=32)
    send_key(hwnd, 0x28)
    menu(player, timeout=5, lower_selected=True)
    print(f"PASS: DVD Q and double Q, gray noise {off} -> {regular} -> {plus}, "
          "interactive menu return", flush=True)


def test_unsupported(player):
    expect(player, "Direct3D 9 startup", NORMAL, True, timeout=15)
    time.sleep(.6)
    off = noise(player, True, "Unfiltered")
    tap_q(player)
    regular = noise(player, True, "Standard Ultra")
    if off < 1 or regular >= .95 * off:
        raise RuntimeError(f"Expected Q to remain available: {off} -> {regular}")
    tap_q(player)
    restored(off, noise(player, True, "Delayed Q off"), "Disable standard Ultra")
    tap_q(player, double=True)
    restored(off, noise(player, True, "Double Q off"), "D3D9 two ordinary toggles")
    tap_q(player)
    restored(regular, noise(player, True, "Q on again"), "Re-enable standard Ultra")
    print("PASS: Direct3D 9 toggles Ultra once per Q, including rapid presses", flush=True)


def run(exe, movie, dvd, windowed, unsupported):
    log = movie.with_suffix(".log")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    command = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
               "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
               "--no-qt-updates-notif", "--no-qt-system-tray", "--qt-name-in-title",
               "--no-video-title-show", "--no-osd", "--no-audio",
               "--no-fullscreen" if windowed else "--fullscreen",
               "--autoscale", "--qt-continue=0", "--avcodec-hw=none", "--vout=direct3d9" if unsupported else "--vout=direct3d11",
               "--d3d11-upscale-mode=linear", "--file-caching=100", "--disc-caching=80",
               "--no-loop", "--no-repeat" if dvd else "--repeat", "--input-repeat=0",
               "--extraintf=rc", "--rc-quiet", f"--rc-host=127.0.0.1:{port}",
               "--verbose=2", "--file-logging", f"--logfile={log}", str(movie)]
    with subprocess.Popen(command, cwd=exe.parent) as process:
        player = Player(process)
        try:
            with connect_rc(port) as remote:
                set_foreground(wait_for("No Qt window", player.qt))
                if dvd:
                    test_dvd(player)
                elif unsupported:
                    test_unsupported(player)
                else:
                    test_chart(player, remote)
                player.close()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(term in line.lower() for term in
                      ("using vout display module", "ultra", "voutdisplayevent 'key'",
                       "error:", "shader", "dvdnav_vts_change")))[-2200:], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    mode = parser.add_mutually_exclusive_group()
    for option in ("--dvd", "--windowed", "--unsupported"):
        mode.add_argument(option, action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-ultra-plus-") as temp:
        movie = Path(temp) / ("Effects.iso" if args.dvd else "A.mp4")
        data = (lzma if args.dvd else gzip).decompress(args.fixture.read_bytes())
        movie.write_bytes(data)
        if not args.dvd:
            movie.with_name("B-next.mp4").write_bytes(data)
        run(args.vlc.resolve(), movie, args.dvd, args.windowed, args.unsupported)


if __name__ == "__main__":
    main()
