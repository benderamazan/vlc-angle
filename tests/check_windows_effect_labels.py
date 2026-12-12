"""Check the overlay after turning a landscape video into a portrait video."""
import gzip
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from PIL import ImageChops, ImageGrab
from check_windows_effects import (
    CW, NORMAL, Player, expect, gesture, set_dpi_aware, set_foreground,
    viewport, wait_for,
)


def inspect(player):
    samples = []
    def read():
        win = player.video()
        if not win or not (rect := viewport(win)):
            return None
        x, y, w, h = rect
        r, g, b = ImageGrab.grab(bbox=(x,y,x+w,y+h)).convert("RGB").split()
        min_rgb = ImageChops.darker(r, ImageChops.darker(g,b))
        white = min_rgb.point(lambda z: 255 if z > 165 else 0)
        label = white.crop((w//2,0,w,h//4)).getbbox()
        subtitle = white.crop((w//6,3*h//4,w*5//6,h)).getbbox()
        sample = (label,subtitle,(w,h))
        if not samples or samples[-1] != sample:
            samples.append(sample)
        if label and subtitle and label[2]-label[0] >= 22 and subtitle[2]-subtitle[0] >= 28:
            return sample
        return None
    try:
        return wait_for("Expected the Ultra status at the top and the subtitle at the bottom", read, timeout=2)
    finally:
        print(f"Portrait Ultra label, caption, screen size: {samples[-5:]}", flush=True)


def main():
    set_dpi_aware()
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="vlc-screen-label-") as folder:
        movie = Path(folder)/"Movie.mp4"
        movie.write_bytes(gzip.decompress(Path(sys.argv[2]).read_bytes()))
        subs = movie.with_suffix(".srt")
        subs.write_text("1\n00:00:00,000 --> 00:00:34,000\nTest caption\n\n",encoding="utf-8")
        args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
                "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask", "--no-qt-updates-notif",
                "--no-qt-system-tray", "--no-video-title-show", "--osd", "--no-audio",
                "--fullscreen", "--autoscale", "--qt-continue=0", "--avcodec-hw=none",
                "--vout=direct3d11", "--d3d11-upscale-mode=linear", "--file-caching=100",
                "--no-loop", "--no-repeat", f"--sub-file={subs}", str(movie)]
        with subprocess.Popen(args, cwd=exe.parent) as p:
            player = Player(p)
            try:
                set_foreground(wait_for("No Qt window", player.qt))
                expect(player, "Startup", NORMAL, True, timeout=12)
                time.sleep(.4)
                gesture(player,"R",1)
                expect(player, "Portrait", CW, True)
                gesture(player,"Q")
                inspect(player)
                player.close()
                print("PASS: Ultra indicator and subtitles use the rotated viewport",flush=True)
            finally:
                if p.poll() is None:
                    p.terminate()


if __name__ == "__main__":
    main()
