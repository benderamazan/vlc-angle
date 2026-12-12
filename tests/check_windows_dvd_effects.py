"""Measure an ordinary DVD title reached through an interactive, selectable menu."""
import argparse
import lzma
import math
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import ImageGrab

from check_windows_controls import send_key
from check_windows_effects import (
    CW, NORMAL, Player, expect, gesture, noise,
    restored, set_dpi_aware, set_foreground, viewport, wait_for,
)


def menu(player, timeout, lower_selected=False):
    samples = []

    def read():
        hwnd = player.video()
        if not hwnd or not (rect := viewport(hwnd)):
            return None
        x, y, w, h = rect
        if min(w, h) < 90 or min(x, y) < 0:
            return None
        image = ImageGrab.grab(bbox=(x, y, x + w, y + h))
        background = image.getpixel((w * 4 // 5, h // 5))[:3]
        # Some renderers show only the selected button. Check its authored position.
        def ink(top, bottom):
            box = (w // 8, h * top // 100, w * 66 // 100, h * bottom // 100)
            return sum(image.crop(box).convert("L").histogram()[130:])
        upper, lower = ink(24, 39), ink(48, 64)
        sample = ((w, h), background, upper, lower)
        if not samples or samples[-1] != sample:
            samples.append(sample)
        if (abs(w - h * 4 / 3) < 8 and (lower if lower_selected else max(upper, lower)) > 25 and
                all(abs(value - ref) < 32 for value, ref in zip(background, (32, 48, 80)))):
            return hwnd
        return None

    try:
        return wait_for("No visible 4:3 VMGM menu or highlight", read, timeout=timeout)
    finally:
        print("DVD menu (size, background, upper and lower button ink):", samples[-3:], flush=True)


def test_title(player, fullscreen, orientation_only, ultra_only, output):
    expect(player, "16:9 DVD title", NORMAL, fullscreen, timeout=12)
    time.sleep(0.55)
    before = noise(player, fullscreen, "Unfiltered DVD")
    if before < 1.0:
        raise RuntimeError(f"DVD patch is missing its authored noise: {before}")
    if output == "direct3d11" and not orientation_only and not ultra_only:
        base = expect(player, "DVD reference", NORMAL, fullscreen)[3]
        for step in (1, -1):
            gesture(player, "2", step)
            level = expect(player, "DVD exposure", NORMAL, fullscreen)[3]
            ev = 2.2 * math.log2(level/base)
            if abs(ev - step*0.25) > 0.06:
                raise RuntimeError(f"DVD exposure not a quarter-stop from baseline: {ev:+.3f}")
            gesture(player, "2", double=True)
            reset = expect(player, "DVD exposure after reset", NORMAL, fullscreen)[3]
            if abs(reset-base) > 0.75:
                raise RuntimeError(f"DVD exposure did not reset: {base} -> {reset}")
            print(f"PASS: DVD exposure measured {ev:+.3f} EV, spot {base} -> {level} -> {reset}", flush=True)
    if not orientation_only:
        for index, enabled in enumerate((True, False, True)):
            if index == 0:
                send_key(player.video(), ord("Q"))
            else:
                gesture(player, "Q")
            time.sleep(2.1)
            value = noise(player, fullscreen, "DVD Q on" if enabled else "DVD Q off")
            if enabled and value >= before * 0.95:
                raise RuntimeError(f"Q did not reduce visible DVD noise: {before} -> {value}")
            if not enabled:
                restored(before, value, "Q off on DVD")
        print(f"PASS: DVD Q reduced noise from {before} to {value} and restored it when off", flush=True)
    if not ultra_only:
        gesture(player, "3", 1)
        expect(player, "Single angle DVD 3+up stays upright", NORMAL, fullscreen)
        gesture(player, "3", -1)
        expect(player, "Single angle DVD 3+down stays upright", NORMAL, fullscreen)
        gesture(player, "R", 1)
        expect(player, "DVD R+up", CW, fullscreen)
        gesture(player, "3", double=True)
        expect(player, "First DVD angle preserves rotation", CW, fullscreen)
        gesture(player, "R", double=True)
        expect(player, "DVD double R restores image", NORMAL, fullscreen)
        # Leave rotation active at EOF to check the interactive menu is usable.
        gesture(player, "R", 1)
        expect(player, "DVD rotated again", CW, fullscreen)
        print("PASS: single-angle DVD never flips on 3 and still rotates with R", flush=True)


def run(exe, disc, args):
    log = disc.with_suffix(".log")
    source = disc.as_uri().replace("file:", "dvdsimple:", 1) + "#2" if args.simple else str(disc)
    command = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
               "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask", "--no-qt-updates-notif",
               "--no-qt-system-tray", "--no-video-title-show", "--no-osd", "--no-audio",
               "--fullscreen" if args.fullscreen else "--no-fullscreen", "--autoscale", "--qt-continue=0",
               "--avcodec-hw=none", f"--vout={args.output}", "--d3d11-upscale-mode=linear",
               "--disc-caching=80", "--file-caching=80", "--hotkeys-y-wheel-mode=4",
               "--no-repeat", "--no-loop", "--file-logging", f"--logfile={log}", "--verbose=2", source]
    with subprocess.Popen(command, cwd=exe.parent) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("No Qt window", player.qt))
            if not args.simple:
                hwnd = menu(player, timeout=15)
                send_key(hwnd, 0x28)
                hwnd = menu(player, timeout=4, lower_selected=True)
                time.sleep(0.18)
                send_key(hwnd, 0x0D)
            test_title(player, args.fullscreen, args.orientation_only, args.ultra_only, args.output)
            if not args.simple:
                menu(player, timeout=30)
                print("PASS: authored 4:3 DVD menu appeared upright again after title EOF", flush=True)
            player.close()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(
                    term in line.lower() for term in ("using vout display module", "using access_demux",
                                                      "ultra", "voutdisplayevent 'key'", "error:",
                                                      "rotation", "orientation", "alternate camera angles", "dvdnav_vts_change")))[-2600:], flush=True)

        if not args.simple and not args.ultra_only:
            text = log.read_text(encoding="utf-8", errors="replace")
            if text.count("no alternate camera angles in this title") < 3:
                raise RuntimeError("Expected three single-angle notices for 3+up, 3+down and double 3")
            print("PASS: all three gestures reached dvdnav on the single-angle DVD", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", default="direct3d11")
    parser.add_argument("--fullscreen", action="store_true")
    parser.add_argument("--simple", action="store_true")
    part = parser.add_mutually_exclusive_group()
    part.add_argument("--orientation-only", action="store_true")
    part.add_argument("--ultra-only", action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-dvd-effects-") as temp:
        disc = Path(temp) / "Test disc.iso"
        disc.write_bytes(lzma.decompress(args.fixture.read_bytes()))
        run(args.vlc.resolve(), disc, args)


if __name__ == "__main__":
    main()
