"""Verify quarter-stop exposure changes on a fixed SDR patch in the packaged Windows player."""
import argparse
import ctypes as c
import gzip
import math
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from check_windows_controls import KEY_DOWN, KEY_UP, map_key, post_message
from check_windows_effects import (
    DIAGONALS, HFLIP, NORMAL, Player, expect, gesture, restored,
    set_dpi_aware, set_foreground, wait_for,
)


def auto_repeat(player):
    """Send one physical press with repeated WM_KEYDOWNs, not separate taps."""
    hwnd = player.video()
    key = ord("2")
    flags = 1 | (map_key(key, 0) << 16)
    if not post_message(hwnd, KEY_DOWN, key, flags):
        raise c.WinError(c.get_last_error())
    try:
        for _ in range(4):
            time.sleep(0.06)
            if not post_message(hwnd, KEY_DOWN, key, flags | (1 << 30)):
                raise c.WinError(c.get_last_error())
    finally:
        if not post_message(hwnd, KEY_UP, key, flags | (3 << 30)):
            raise c.WinError(c.get_last_error())
    time.sleep(0.48)


def sample(player, fullscreen, label, orientation=NORMAL):
    # Average across the patch, then use a temporal median to tolerate
    # presentation of an in-flight frame after a key event.
    readings = []
    for _ in range(3):
        readings.append(expect(player, label, orientation, fullscreen)[3:])
        time.sleep(0.07)
    return tuple(statistics.median(channel) for channel in zip(*readings))


def verify(player, fullscreen):
    set_foreground(wait_for("No Qt window", player.qt))
    expect(player, "Opening", NORMAL, fullscreen, timeout=14)
    time.sleep(0.5)
    reference, original_noise = sample(player, fullscreen, "Baseline")
    if not 115 < reference < 140 or original_noise < 1.8:
        raise RuntimeError(f"Unexpected reference patch: {(reference, original_noise)}")

    def check(label, expected_ev, orientation=NORMAL):
        level, noise = sample(player, fullscreen, label, orientation)
        # The fixture is SDR, displayed through VLC's 2.2 gamma approximation.
        # 0.25 EV therefore raises encoded gray by roughly 8.2%, not 18.9%.
        measured_ev = 2.2 * math.log2(level / reference)
        print(f"{label}: measured {measured_ev:+.3f} EV, expected {expected_ev:+.2f} EV", flush=True)
        if abs(measured_ev - expected_ev) > 0.055:
            raise RuntimeError(f"Incorrect exposure change on {label}: {reference} -> {level}")
        return noise

    gesture(player, "2")
    check("2 alone", 0)
    for step, ev in [(1, 0.25), (1, 0.50), (-1, 0.25)]:
        gesture(player, "2", step)
        check(f"2 + wheel {step:+d}", ev)
    auto_repeat(player)
    check("2 autorepeat keeps the current level", 0.25)
    gesture(player, "2", double=True)
    restored(original_noise, check("Double 2", 0), "Reset should restore original noise")

    gesture(player, "2", -1)
    off_noise = check("2 + wheel down", -0.25)
    gesture(player, "Q")
    time.sleep(1.7)
    on_noise = check("Q retains exposure", -0.25)
    if on_noise >= 0.95 * off_noise:
        raise RuntimeError(f"Ultra did not reduce noise at -0.25 EV: {off_noise} -> {on_noise}")

    gesture(player, "2", -1)
    check("Ultra + 2 + wheel down", -0.50)
    gesture(player, "2", 1)
    check("Ultra + 2 + wheel up", -0.25)
    gesture(player, "3", -1)
    flipped_noise = check("3 + wheel down retains exposure", -0.25, HFLIP)
    restored(on_noise, flipped_noise, "3 + wheel down should retain Ultra")
    gesture(player, "R", 1)
    check("R + wheel up retains exposure", -0.25, DIAGONALS)
    gesture(player, "2", double=True)
    check("Double 2 keeps orientation", 0, DIAGONALS)
    gesture(player, "2", 1)
    check("2 + wheel up keeps orientation", 0.25, DIAGONALS)
    gesture(player, "R", double=True)
    check("Double R keeps exposure and flip", 0.25, HFLIP)
    gesture(player, "3", double=True)
    check("Double 3 keeps exposure", 0.25)

    gesture(player, "2", double=True)
    new_noise = check("Double 2 retains Ultra", 0)
    if new_noise >= 0.95 * original_noise:
        raise RuntimeError("Resetting 2, R or 3 disabled Ultra")
    gesture(player, "Q")
    restored(original_noise, check("Q off after exposure reset", 0), "Q off")
    print("PASS: +/-0.25 EV, autorepeat, double 2, independent Q, rotation and flip", flush=True)


def run(exe, movie, fullscreen):
    log = movie.with_suffix(".log")
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask", "--no-qt-updates-notif",
            "--no-qt-system-tray", "--no-video-title-show", "--no-osd", "--no-audio",
            "--fullscreen" if fullscreen else "--no-fullscreen", "--autoscale", "--qt-continue=0",
            "--avcodec-hw=none", "--vout=direct3d11", "--d3d11-upscale-mode=linear", "--file-caching=100",
            "--hotkeys-y-wheel-mode=4", "--no-loop", "--repeat", "--input-repeat=0",
            "--file-logging", f"--logfile={log}", "--verbose=2", str(movie)]
    with subprocess.Popen(args, cwd=exe.parent) as process:
        player = Player(process)
        try:
            verify(player, fullscreen)
            player.close()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(
                    term in line.lower() for term in ("using vout display module", "ultra", "exposure",
                                                      "voutdisplayevent 'key'", "error:")))[-2400:], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--fullscreen", action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-ev-") as temp:
        movie = Path(temp) / "Exposure.mp4"
        movie.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        run(args.vlc.resolve(), movie, args.fullscreen)


if __name__ == "__main__":
    main()
