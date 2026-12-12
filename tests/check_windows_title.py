import argparse
import gzip
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from PIL import ImageGrab

from check_windows_controls import VIDEO_WINDOW_CLASS, windows
from check_windows_zoom_replay import set_dpi_aware, set_foreground, viewport


def verify(exe, sample, output, fullscreen):
    arguments = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
                 "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
                 "--no-qt-updates-notif", "--no-qt-system-tray", f"--vout={output}",
                 "--no-audio", "--avcodec-hw=none", "--fullscreen" if fullscreen else "--no-fullscreen", "--video-title-show",
                 "--qt-continue=0", "--osd", str(sample)]
    with subprocess.Popen(arguments, cwd=exe.parent) as player:
        try:
            deadline = time.monotonic() + 12
            foreground = False
            boxes = []
            first_ink = None
            while time.monotonic() < deadline and player.poll() is None:
                visible = [win for win in windows(player.pid) if win[4] and win[3] > 0]
                if not foreground:
                    windows_qt = [win for win in visible if win[1].startswith("Qt") and
                                  win[2].endswith("VLC media player")]
                    if windows_qt:
                        set_foreground(windows_qt[0][0])
                        foreground = True
                video = max((win for win in visible if win[1].startswith(VIDEO_WINDOW_CLASS)),
                            key=lambda win: win[3], default=(None,))[0]
                if video and (view := viewport(video)):
                    x, y, width, height = view
                    if ((fullscreen and width > 700 and height > 350) or
                            (not fullscreen and 300 < width < 650 and height > 120)):
                        image = ImageGrab.grab(bbox=(x, y, x + width, y + height))
                        box = image.convert("L").point(lambda value: 255 if value > 160 else 0).getbbox()
                        if box is not None:
                            if first_ink is None:
                                first_ink = time.monotonic()
                            elapsed = time.monotonic() - first_ink
                            if not boxes or box != boxes[-1]:
                                print(f"  {elapsed:.3f}s: bounds {box} in {(width, height)}", flush=True)
                                boxes.append(box)
                            left, top, right, bottom = box
                            if (elapsed >= 0.65 and 0.006 * width <= left < 0.15 * width and
                                    0.008 * height <= top < 0.18 * height and
                                    0.005 * height <= bottom - top < 0.12 * height):
                                crop = image.convert("L").crop(box)
                                bright = sum(crop.histogram()[160:])
                                density = bright / (crop.width * crop.height)
                                print(f"Title {output} {box} in {(width, height)}. "
                                      f"{bright} bright pixels, peak {crop.getextrema()[1]}, "
                                      f"density {density:.4f}", flush=True)
                                if density < 0.17:
                                    raise RuntimeError("Text coverage has not improved over the previous 14%")
                                if not 14 <= crop.height <= 28:
                                    raise RuntimeError("Rendered title height out of range")
                                for left1, top1, right1, bottom1 in boxes:
                                    if abs((bottom1 - top1) - crop.height) > 4 or abs((right1 - left1) - crop.width) > 26:
                                        raise RuntimeError(f"Opening geometry changed during launch: {boxes}")
                                return (crop.width, crop.height)
                time.sleep(0.015)
            raise RuntimeError(f"No compact opening title on the display, observed rectangles {boxes[:12]}")
        finally:
            if player.poll() is None:
                player.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("--output", default="direct3d11")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-title-osd-") as scratch:
        sizes = []
        sample = Path(scratch) / "GoPro – Četvrti kadar.mp4"
        for fixture in ["matte-640x360", "matte-1280x720", "matte", "matte-3840x2160", "matte-7680x4320", "matte", "matte"]:
            sample.write_bytes(gzip.decompress((args.fixtures / (fixture + ".mp4.gz")).read_bytes()))
            for fullscreen in (True, False):
                print(f"{fixture}, fullscreen={fullscreen}", flush=True)
                sizes.append(verify(args.vlc.resolve(), sample, args.output, fullscreen))
        widths, heights = zip(*sizes)
        print("Measured title bounds:", sizes, flush=True)
        if max(heights) - min(heights) > 4:
            raise RuntimeError("Title height changed with video resolution")
        if max(widths) - min(widths) > 0.13 * statistics.median(widths):
            raise RuntimeError("Title width changed with video resolution")
        print("PASS: bold opening title is consistent from 360p to 8K, fullscreen and windowed", flush=True)


if __name__ == "__main__":
    main()
