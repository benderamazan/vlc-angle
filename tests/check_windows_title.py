import argparse
import gzip
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import ImageGrab

from check_windows_controls import VIDEO_WINDOW_CLASS, windows
from check_windows_zoom_replay import set_dpi_aware, set_foreground, viewport


def verify(exe, sample, output, fullscreen, legacy):
    arguments = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
                 "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
                 "--no-qt-updates-notif", "--no-qt-system-tray", f"--vout={output}",
                 "--no-audio", "--avcodec-hw=none", "--fullscreen" if fullscreen else "--no-fullscreen", "--video-title-show",
                 "--video-title-timeout=8000", "--osd", str(sample)]
    with subprocess.Popen(arguments, cwd=exe.parent) as player:
        try:
            deadline = time.monotonic() + 12
            foreground = False
            boxes = []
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
                            if box not in boxes:
                                boxes.append(box)
                            left, top, right, bottom = box
                            if (0.006 * width <= left < 0.15 * width and
                                    0.008 * height <= top < 0.18 * height and
                                    0.005 * height <= bottom - top < 0.12 * height):
                                crop = image.convert("L").crop(box)
                                bright = sum(crop.histogram()[160:])
                                density = bright / (crop.width * crop.height)
                                print(f"Title {output} {box} in {(width, height)}. "
                                      f"{bright} bright pixels, peak {crop.getextrema()[1]}, "
                                      f"density {density:.4f}", flush=True)
                                if not legacy and fullscreen and density < 0.185:
                                    raise RuntimeError("Text coverage has not improved over the previous 14%")
                                if not legacy and not fullscreen and crop.height < 11:
                                    raise RuntimeError("Small-window title is still undersized")
                                return
                time.sleep(0.08)
            raise RuntimeError(f"No compact opening title on the display, observed rectangles {boxes[:12]}")
        finally:
            if player.poll() is None:
                player.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", default="direct3d11")
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-title-osd-") as scratch:
        sample = Path(scratch) / "GoPro – Četvrti kadar.mp4"
        sample.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        for fullscreen in (True, False):
            verify(args.vlc.resolve(), sample, args.output, fullscreen, args.legacy)
        print("PASS: both fullscreen and compact window title rendered", flush=True)


if __name__ == "__main__":
    main()
