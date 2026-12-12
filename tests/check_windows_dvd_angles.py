"""Check plain 3 on a three-camera DVD, including a legacy angle binding on U."""
import argparse
import lzma
from pathlib import Path
import re
import subprocess
import tempfile
import time

from PIL import ImageGrab

from check_windows_controls import map_key, send_key
from check_windows_dvd_effects import menu
from check_windows_effects import (
    NORMAL, Player, classify, expect, gesture, key_event, set_dpi_aware, set_foreground,
    viewport, wait_for,
)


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
    gesture(player, "3")
    gesture(player, "U")
    send_key(menu(player, timeout=4), 0x28)
    hwnd = menu(player, timeout=4, lower_selected=True)
    time.sleep(.18)
    send_key(hwnd, 0x0D)
    expect(player, "DVD title", NORMAL, fullscreen, timeout=12)
    view(player, 1)
    # The new binding must act at key-down, without waiting for a wheel
    # event, a second press, or a release. Observe the actual DVD image.
    vk = ord("3")
    scan = map_key(vk, 0)
    key_event(vk, scan, 0, 0)
    try:
        view(player, 2)
    finally:
        key_event(vk, scan, 2, 0)
    print("PASS: first 3 selected angle 2 before key-up", flush=True)

    # An old VLC profile might still have key-angle-next=u. Test the native
    # video path and the ordinary Qt keyboard path independently.
    send_key(player.video(), ord("U"))
    time.sleep(.8)
    view(player, 2)
    gesture(player, "3")
    view(player, 3)
    gesture(player, "3")
    view(player, 1)
    gesture(player, "3", double=True)
    view(player, 3)
    print("PASS: separate presses wrap 3 to 1, two rapid presses advance 1 to 3", flush=True)

    # Key-down still counts once. Neither wheel direction can select an
    # additional camera, reverse the cycle, or mirror the decoded picture.
    gesture(player, "3", wheel=-1)
    view(player, 1)
    gesture(player, "3", wheel=1)
    view(player, 2)
    gesture(player, "U")
    time.sleep(.8)
    view(player, 2)
    # The disc returns to the interactive menu at the end of title 2.
    send_key(menu(player, timeout=30), 0x28)
    menu(player, timeout=5, lower_selected=True)
    print("PASS: all DVD camera views rendered upright and the menu remained usable", flush=True)


def verify_log(text):
    actual = [(int(a), int(b), int(n)) for a, b, n in
              re.findall(r"angle (\d+) -> (\d+) \(of (\d+)\)", text)]
    # libdvdnav processes an atomic batch once per demux iteration. Only
    # the rapid pair may legitimately appear as a single +2 transition.
    sequences = ([1, 2, 3, 1, 2, 3, 1, 2], [1, 2, 3, 1, 3, 1, 2])
    for sequence in sequences:
        if actual == [(a, b, 3) for a, b in zip(sequence, sequence[1:])]:
            print(f"PASS: libdvdnav selected {sequence}; U and wheel added no steps", flush=True)
            return
    raise RuntimeError(f"Incorrect DVD camera transitions: {actual}")


def run(exe, disc, fullscreen):
    mode = "fullscreen" if fullscreen else "windowed"
    print(f"Testing DVD camera key in {mode} mode", flush=True)
    log = disc.with_suffix(f".{mode}.log")
    command = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
               "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
               "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
               "--no-osd", "--no-audio", "--fullscreen" if fullscreen else "--no-fullscreen",
               "--autoscale", "--qt-continue=0", "--avcodec-hw=none", "--vout=direct3d11",
               "--dvdnav-menu", "--dvdnav-angle=1", "--d3d11-upscale-mode=linear",
               "--disc-caching=80", "--file-caching=80", "--hotkeys-y-wheel-mode=4",
               "--no-repeat", "--no-loop", "--file-logging", f"--logfile={log}",
               "--verbose=2", str(disc)]
    if fullscreen:
        # Cover the previously saved U shortcut in both VLC key maps.
        command[1:1] = ["--key-angle-next=u", "--global-key-angle-next=u"]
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fullscreen", action="store_true")
    mode.add_argument("--both", action="store_true", help="check windowed then fullscreen")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-dvd-angles-") as temp:
        disc = Path(temp) / "Angles.iso"
        disc.write_bytes(lzma.decompress(args.fixture.read_bytes()))
        for fullscreen in (False, True) if args.both else (args.fullscreen,):
            run(args.vlc.resolve(), disc, fullscreen)


if __name__ == "__main__":
    main()
