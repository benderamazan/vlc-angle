"""Check Ctrl+wheel, bare double Ctrl and double R in the Windows player."""
import argparse
import gzip
import lzma
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import ImageChops, ImageGrab

from check_windows_controls import map_key, send_key
from check_windows_dvd_effects import menu
from check_windows_effects import (
    CCW, CW, HALF, NORMAL, Player, expect, foreground, gesture, key_event,
    mouse_event, move_cursor, set_dpi_aware, set_foreground, viewport, wait_for,
)


def ctrl(player, *steps):
    """Each step presses and releases real Ctrl. Zero means a bare tap."""
    qt = player.qt()
    set_foreground(qt)
    wait_for("No keyboard focus", lambda: foreground() == qt, timeout=4)
    x, y, width, height = viewport(player.video())
    if not move_cursor(x + width // 2, y + height // 2):
        raise RuntimeError("Could not center the wheel over the video")
    time.sleep(.07)
    vk = 0x11  # VK_CONTROL
    scan = map_key(vk, 0)
    # Keep inputs in a pair together, without waiting for screenshots or
    # refocusing the window while the video changes orientation.
    for index, step in enumerate(steps):
        if index:
            time.sleep(.07)
        key_event(vk, scan, 0, 0)
        try:
            time.sleep(.05)
            if step:
                mouse_event(0x0800, 0, 0, 120 * step, 0)
                time.sleep(.07)
        finally:
            key_event(vk, scan, 2, 0)
    time.sleep(.50)


def caption(player):
    """Measure the visible SRT text on the unrotated colored background."""
    def read():
        hwnd = player.video()
        if not hwnd or not (rect := viewport(hwnd)):
            return None
        x, y, w, h = rect
        box = (x + w//4, y + h*3//4, x + w*3//4, y + h - 2)
        r, g, b = ImageGrab.grab(bbox=box).convert("RGB").split()
        white = ImageChops.darker(r, ImageChops.darker(g, b))
        bounds = white.point(lambda v: 255 if v > 170 else 0).getbbox()
        if bounds:
            width, height = bounds[2]-bounds[0], bounds[3]-bounds[1]
            if width >= 12 and height >= 4:
                return width, height
        return None

    return wait_for("No subtitle in the lower video area", read, timeout=4)


def check_caption(player, before):
    if before is None:
        return
    # Compare at the same orientation after two same-direction wheel events.
    # Opposite directions could cancel an accidental text scale change.
    after = caption(player)
    if any(abs(b-a) > max(2, .04*a) for a, b in zip(before, after)):
        raise RuntimeError(f"Ctrl+wheel resized the subtitle: {before} -> {after}")
    print(f"PASS: subtitle size unchanged {before} -> {after}", flush=True)


def exercise(player, fullscreen, dvd):
    if dvd:
        hwnd = menu(player, timeout=15)
        send_key(hwnd, 0x28)
        hwnd = menu(player, timeout=4, lower_selected=True)
        time.sleep(.18)
        send_key(hwnd, 0x0D)
    expect(player, "Startup", NORMAL, fullscreen, timeout=15)
    time.sleep(.5)
    baseline = None if dvd else caption(player)

    ctrl(player, 1, 1)
    expect(player, "Two quick Ctrl+up gestures", HALF, fullscreen)
    ctrl(player, 0, 0)
    expect(player, "Double bare Ctrl", NORMAL, fullscreen)
    check_caption(player, baseline)

    ctrl(player, -1, 0)
    expect(player, "Ctrl+down then one bare Ctrl", CCW, fullscreen)
    ctrl(player, -1)
    expect(player, "Second Ctrl+down", HALF, fullscreen)
    gesture(player, "R", double=True)
    expect(player, "Double R", NORMAL, fullscreen)
    check_caption(player, baseline)

    ctrl(player, 1)
    expect(player, "Ctrl+up clockwise", CW, fullscreen)
    if dvd:
        # Leave the title rotated. At EOF the menu must be upright and usable.
        hwnd = menu(player, timeout=32)
        send_key(hwnd, 0x28)
        menu(player, timeout=5, lower_selected=True)
        print("PASS: interactive DVD title and menu return", flush=True)
    else:
        ctrl(player, 0, 0)
        expect(player, "Double Ctrl from portrait", NORMAL, fullscreen)
    print("PASS: both Ctrl+wheel directions, two rapid turns, consumed wheel "
          "gesture, double Ctrl and double R", flush=True)


def launch(exe, source, output, fullscreen, legacy=False):
    dvd = source.suffix == ".iso"
    label = "DVD" if dvd else ("fullscreen" if fullscreen else "windowed")
    print(f"Testing {label}, {'legacy bindings' if legacy else 'defaults'}", flush=True)
    log = source.with_name(label + ".log")
    settings = "--ignore-config"
    if legacy:
        profile = source.with_suffix(".vlcrc")
        profile.write_bytes(b"[core]\nkey-random=r\n"
                            b"key-subtitle-text-scale-up=Ctrl+Mouse Wheel Up\n"
                            b"key-subtitle-text-scale-down=Ctrl+Mouse Wheel Down\n")
        settings = f"--config={profile}"
    command = [str(exe), "-I", "qt", settings, "--no-one-instance",
               "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
               "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
               "--no-osd", "--no-audio", "--fullscreen" if fullscreen else "--no-fullscreen",
               "--autoscale", "--qt-continue=0", "--avcodec-hw=none", f"--vout={output}",
               "--d3d11-upscale-mode=linear", "--disc-caching=80", "--file-caching=100",
               "--no-loop", "--no-repeat", "--file-logging", f"--logfile={log}", "--verbose=2"]
    if not dvd:
        command.extend([f"--sub-file={source.with_suffix('.srt')}", "--freetype-rel-fontsize=12"])
    with subprocess.Popen([*command, str(source)], cwd=exe.parent) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("No Qt window", player.qt))
            exercise(player, fullscreen, dvd)
            player.close()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(term in line.lower() for term in
                      ("using vout display module", "voutdisplayevent 'key'", "error:",
                       "subtitle text scale", "rotation", "dvdnav_vts_change")))[-2100:], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vlc", type=Path)
    parser.add_argument("movie", type=Path, help="effects.mp4.gz")
    parser.add_argument("disc", type=Path, help="effects.iso.xz")
    parser.add_argument("--output", default="direct3d11")
    args = parser.parse_args()
    set_dpi_aware()
    exe = args.vlc.resolve()
    with tempfile.TemporaryDirectory(prefix="vlc-ctrl-rotate-") as temp:
        movie = Path(temp) / "Effects.mp4"
        movie.write_bytes(gzip.decompress(args.movie.read_bytes()))
        # Refresh the caption every second so even a cached subtitle has to
        # be rendered again after the same-direction rotation gestures.
        movie.with_suffix(".srt").write_text("".join(
            f"{n+1}\n00:00:{n:02},000 --> 00:00:{n+1:02},000\nTEST\n\n"
            for n in range(35)), encoding="utf-8")
        launch(exe, movie, args.output, fullscreen=False)
        launch(exe, movie, args.output, fullscreen=True, legacy=True)
        disc = Path(temp) / "Title.iso"
        disc.write_bytes(lzma.decompress(args.disc.read_bytes()))
        launch(exe, disc, args.output, fullscreen=True)


if __name__ == "__main__":
    main()
