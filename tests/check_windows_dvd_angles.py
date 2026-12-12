"""Verify the camera selected by 3+wheel using three interleaved DVD views."""
import argparse
import lzma
from pathlib import Path
import re
import subprocess
import tempfile
import time

from PIL import ImageGrab

from check_windows_controls import send_key
from check_windows_dvd_effects import menu
from check_windows_effects import (
    NORMAL, Player, classify, expect, gesture, set_dpi_aware, set_foreground,
    viewport, wait_for,
)


# Exercise the two wraparounds and reset to angle 1 from *both* alternatives.
# An incorrect reset implemented as one fixed relative step fails one case.
STEPS = ((1, 2), (1, 3), (1, 1), (-1, 3), (-1, 2), (0, 1), (-1, 3), (0, 1))


def view(player, angle):
    target = "RGB"[angle-1]
    samples = []
    def read():
        hwnd = player.video()
        if not hwnd or not (rect := viewport(hwnd)):
            return False
        x, y, w, h = rect
        if min(x, y) < 0 or min(w, h) < 80 or abs(w - 16*h/9) > 6:
            return False
        image = ImageGrab.grab(bbox=(x, y, x+w, y+h)).convert("RGB")
        def colors(points):
            return "".join(classify(image.getpixel((round(u*w), round(v*h)))) for u, v in points)

        corners = colors((u, v) for v in (.16, .84) for u in (.16, .84))
        center = colors((u, v) for v in (.43, .57) for u in (.43, .57))
        if not samples or samples[-1] != (corners, center):
            samples.append((corners, center))
        if corners in ("GRYB", "BYRG", "YBGR"):
            raise RuntimeError(f"3 flipped the image instead of selecting an angle: {corners}")
        return corners == NORMAL and center == target*4

    try:
        wait_for(f"DVD angle {angle} did not render its {target} center", read, timeout=5)
    finally:
        print(f"Angle {angle}, corners and center: {samples[-5:]}", flush=True)


def exercise(player, fullscreen):
    menu(player, timeout=15)
    gesture(player, "3", double=True)
    send_key(menu(player, timeout=4), 0x28)
    hwnd = menu(player, timeout=4, lower_selected=True)
    time.sleep(.18)
    send_key(hwnd, 0x0D)
    expect(player, "DVD title", NORMAL, fullscreen, timeout=12)
    view(player, 1)
    for direction, expected in STEPS:
        gesture(player, "3", wheel=direction, double=direction == 0)
        view(player, expected)
    # The disc returns to the interactive menu at the end of title 2.
    send_key(menu(player, timeout=30), 0x28)
    menu(player, timeout=5, lower_selected=True)
    print("PASS: all DVD camera views rendered upright and the menu remained usable", flush=True)


def verify_log(text):
    actual = [(int(a), int(b), int(n)) for a, b, n in
              re.findall(r"angle (\d+) -> (\d+) \(of (\d+)\)", text)]
    sequence = [1] + [angle for _, angle in STEPS]
    wanted = [(a, b, 3) for a, b in zip(sequence, sequence[1:])]
    if actual != wanted:
        raise RuntimeError(f"Wrong dvdnav transitions: expected {wanted}, got {actual}")
    print(f"PASS: libdvdnav selected {sequence} on a 3-angle title", flush=True)


def run(exe, disc, fullscreen):
    log = disc.with_suffix(".log")
    command = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
               "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
               "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
               "--no-osd", "--no-audio", "--fullscreen" if fullscreen else "--no-fullscreen",
               "--autoscale", "--qt-continue=0", "--avcodec-hw=none", "--vout=direct3d11",
               "--dvdnav-menu", "--dvdnav-angle=1", "--d3d11-upscale-mode=linear",
               "--disc-caching=80", "--file-caching=80", "--hotkeys-y-wheel-mode=4",
               "--no-repeat", "--no-loop", "--file-logging", f"--logfile={log}",
               "--verbose=2", str(disc)]
    with subprocess.Popen(command, cwd=exe.parent) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("No Qt window", player.qt))
            exercise(player, fullscreen)
            player.close()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            if log.exists():
                text = log.read_text(encoding="utf-8", errors="replace")
                print("\n".join(line for line in text.splitlines() if any(term in line.lower()
                      for term in ("angle ", "rotation", "voutdisplayevent 'key'",
                                   "error:", "dvdnav_vts_change")))[-2600:], flush=True)
    verify_log(log.read_text(encoding="utf-8", errors="replace"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path, help="angles.iso.xz")
    parser.add_argument("--fullscreen", action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-dvd-angles-") as temp:
        disc = Path(temp) / "Angles.iso"
        disc.write_bytes(lzma.decompress(args.fixture.read_bytes()))
        run(args.vlc.resolve(), disc, args.fullscreen)


if __name__ == "__main__":
    main()
