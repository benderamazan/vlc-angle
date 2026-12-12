"""Exercise double-tap Shift to exit the actual Windows Qt player."""
import argparse
import gzip
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import ImageGrab

from check_windows_controls import map_key, windows
from check_windows_effects import (
    NORMAL, Player, classify, expect, foreground, gesture, key_event,
    mouse_event, move_cursor, set_dpi_aware, set_foreground, viewport, wait_for,
)

SHIFT, F15 = 0x10, 0x7E


def tap(vk=SHIFT, while_held=None):
    scan = map_key(vk, 0)
    key_event(vk, scan, 0, 0)
    try:
        time.sleep(.045)
        if while_held:
            while_held()
    finally:
        key_event(vk, scan, 2, 0)


def repeat_shift():
    # Inject typematic key-downs without lifting the key, then keep holding.
    for _ in range(2):
        time.sleep(.11)
        key_event(SHIFT, map_key(SHIFT, 0), 0, 0)
    time.sleep(.38)


def still_open(player, label):
    time.sleep(.65)
    if player.process.poll() is not None or not player.qt():
        raise RuntimeError(f"VLC exited after {label}")
    print(f"PASS: still open after {label}", flush=True)


def begin(player):
    qt = player.qt()
    if not qt:
        raise RuntimeError("Missing Qt window")
    set_foreground(qt)
    wait_for("VLC did not gain focus", lambda: foreground() == qt, timeout=4)
    # Break up independent scenarios so Windows never receives five
    # consecutive Shift taps (Sticky Keys). F15 has no default VLC action.
    tap(F15)
    time.sleep(.06)


def check_drag(player, fullscreen):
    begin(player)
    x, y, width, height = viewport(player.video())

    def position(percent):
        if not move_cursor(x + width*percent//100, y + height*percent//100):
            raise RuntimeError("Could not move the cursor over the video")
        time.sleep(.045)

    def drag():
        mouse_event(0x0002, 0, 0, 0, 0)  # Left button down.
        try:
            time.sleep(.04)
            position(22)
        finally:
            mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(.045)

    def zoomed():
        hwnd = player.video()
        if not hwnd or not (rect := viewport(hwnd)):
            return False
        left, top, w, h = rect
        image = ImageGrab.grab(bbox=(left, top, left+w, top+h)).convert("RGB")
        return all(classify(image.getpixel((int(u*w), int(v*h)))) == "R"
                   for u, v in ((.4, .4), (.6, .6), (.8, .2), (.2, .8)))

    # Select a region wholly inside the red quadrant. A quick bare tap
    # immediately afterwards must not pair with the modifier used to drag.
    position(5)
    tap(while_held=drag)
    time.sleep(.065)
    tap()
    still_open(player, "Shift+drag then one bare Shift")
    wait_for("The Shift drag did not zoom the red patch", zoomed, timeout=4)
    gesture(player, "0")
    expect(player, "Fit after Shift selection", NORMAL, fullscreen)


def exercise(player, label, fullscreen, idle):
    begin(player)
    tap()
    still_open(player, "one Shift")
    tap()
    still_open(player, "two slow Shift taps")

    begin(player)
    tap(while_held=repeat_shift)
    still_open(player, "held Shift with repeated key-downs")

    begin(player)
    # The chord must cancel a preceding tap and not count as a new one.
    tap()
    time.sleep(.055)
    tap(while_held=lambda: tap(F15))
    time.sleep(.055)
    tap()
    still_open(player, "Shift, Shift+F15, Shift")

    if fullscreen and not idle:
        check_drag(player, fullscreen)

    begin(player)
    tap()
    time.sleep(.075)
    tap()
    start = time.monotonic()
    try:
        code = player.process.wait(timeout=6)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"{label}: double Shift did not quit VLC") from error
    if code != 0 or windows(player.process.pid):
        raise RuntimeError(f"{label}: unclean shutdown, exit code {code}")
    print(f"PASS: {label}, double Shift closed VLC cleanly in "
          f"{time.monotonic()-start:.3f} s after release", flush=True)


def launch(exe, movie, fullscreen=False, idle=False):
    label = "idle" if idle else ("fullscreen" if fullscreen else "windowed")
    print(f"Testing {label}", flush=True)
    log = movie.with_name(label + ".log")
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
            "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
            "--no-osd", "--no-audio", "--fullscreen" if fullscreen else "--no-fullscreen",
            "--autoscale", "--qt-continue=0", "--avcodec-hw=none", "--vout=direct3d11",
            "--d3d11-upscale-mode=linear", "--file-caching=100", "--no-loop", "--no-repeat",
            "--file-logging", f"--logfile={log}", "--verbose=2"]
    if not idle:
        args.append(str(movie))
    with subprocess.Popen(args, cwd=exe.parent) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("No Qt window", player.qt))
            if not idle:
                expect(player, "Startup", NORMAL, fullscreen, timeout=15)
            time.sleep(.5)
            exercise(player, label, fullscreen, idle)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(term in line.lower() for term in
                      ("using vout display module", "video inspection zoom", "quit",
                       "error:", "voutdisplayevent 'key'")))[-1600:], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path, help="effects.mp4.gz")
    parser.add_argument("--idle", action="store_true", help="also test VLC with no clip open")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-shift-exit-") as temp:
        movie = Path(temp) / "Effects.mp4"
        movie.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        exe = args.vlc.resolve()
        launch(exe, movie)
        launch(exe, movie, fullscreen=True)
        if args.idle:
            launch(exe, movie, idle=True)


if __name__ == "__main__":
    main()
