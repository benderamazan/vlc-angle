"""Check Shift selections and metadata rotation using the actual displayed pixels."""
import argparse
import gzip
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import ImageGrab
from check_windows_controls import send_key
from check_windows_effects import (
    NORMAL, CW, CCW, Player, classify, expect, gesture, set_dpi_aware,
    set_foreground, wait_for, viewport,
)
from check_windows_zoom_replay import drag, MK_SHIFT


def zoomed(player, target, label):
    observations = []

    def sample():
        hwnd = player.video()
        rect = viewport(hwnd) if hwnd else None
        if not rect:
            return False
        x, y, width, height = rect
        desktop = ImageGrab.grab()
        if (width, height) != desktop.size or abs(x) + abs(y) > 2:
            return False
        colors = ''.join(classify(desktop.getpixel((int(width*u), int(height*v))))
                         for u in (0.42, 0.5, 0.58) for v in (0.42, 0.5, 0.58))
        if not observations or colors != observations[-1]:
            observations.append(colors)
        return colors == target * 9

    try:
        wait_for(f"Lost the selected region after {label}", sample, timeout=5)
    finally:
        print(f"{label} expected {target}, center samples {observations[-4:]}", flush=True)


def verify(exe, movie, output, tagged):
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask", "--no-qt-updates-notif",
            "--no-qt-system-tray", "--no-video-title-show", "--no-osd", "--no-audio",
            "--fullscreen", "--autoscale", "--qt-continue=0", "--avcodec-hw=none",
            f"--vout={output}", "--d3d11-upscale-mode=linear", "--file-caching=100",
            "--no-loop", "--repeat", "--input-repeat=0", str(movie)]
    with subprocess.Popen(args, cwd=exe.parent) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("No Qt window", player.qt))
            first = CCW if tagged else NORMAL
            turned = NORMAL if tagged else CW
            expect(player, "Metadata orientation", first, True, timeout=12)
            time.sleep(0.4)
            gesture(player, "R", 1)
            expect(player, "One extra clockwise rotation", turned, True)
            # Select a patch entirely within the displayed upper left quadrant.
            drag(player.video(), (0.13, 0.13), (0.25, 0.23), MK_SHIFT)
            target = turned[0]
            zoomed(player, target, "Shift after R")
            gesture(player, "3", 1)
            zoomed(player, target, "3 + wheel up vertical flip")
            gesture(player, "R", double=True)
            zoomed(player, target, "rotation reset")
            gesture(player, "3", double=True)
            zoomed(player, target, "double 3 flip reset")
            gesture(player, "R", 1)
            zoomed(player, target, "second rotation")
            send_key(player.video(), ord("0"))
            expect(player, "Fit retains manual rotation", turned, True)
            gesture(player, "R", double=True)
            expect(player, "Restore file orientation", first, True)
            player.close()
            print(f"PASS: selected the same image region across turns and flips, metadata={tagged}", flush=True)
        finally:
            if process.poll() is None:
                process.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("--output", default="direct3d11")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-view-zoom-") as temp:
        for fixture, tagged in [("effects.mp4.gz", False), ("turned.mp4.gz", True)]:
            movie = Path(temp) / "A.mp4"
            movie.write_bytes(gzip.decompress((args.fixtures / fixture).read_bytes()))
            verify(args.vlc.resolve(), movie, args.output, tagged)


if __name__ == "__main__":
    main()
