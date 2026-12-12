"""Measure a real Shift drag on a fullscreen vertical Story using desktop pixels."""
import argparse
import gzip
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import ImageGrab

from check_windows_controls import send_key
from check_windows_toolbar_resources import Player
from check_windows_zoom_replay import MK_SHIFT, MK_CTRL, drag, set_dpi_aware, set_foreground, viewport, wait_for

# The portrait movie has eight equal horizontal bands, plus two white side
# rails. The top half includes all four first bands, from red through yellow.
RGB = {"R": (255, 0, 0), "G": (0, 255, 0), "B": (0, 0, 255), "Y": (255, 255, 0),
       "C": (0, 255, 255), "M": (255, 0, 255), "O": (253, 129, 0), "S": (128, 128, 128),
       "W": (255, 255, 255), "K": (0, 0, 0)}


def color(pixel):
    return min(RGB, key=lambda name: sum((a - b) ** 2 for a, b in zip(pixel, RGB[name])))


def observe(desktop, rect, state):
    x, y, w, h = rect
    sw, sh = desktop.size
    if min(w, h) < 100 or min(x, y) < 0 or x + w > sw or y + h > sh:
        return None
    if abs(h - sh) > 4 or abs(y) > 3 or abs(x + w / 2 - sw / 2) > 4:
        return None

    def at(u, v):
        return color(desktop.getpixel((x + round((w - 1) * u), y + round((h - 1) * v))))

    stripes = ''.join(at(0.54, (i + 0.5) / 8) for i in range(8))
    edges = ''.join(at(0.54, v) for v in (0.218, 0.782))
    rails = ''.join(at(u, 0.30) for u in (0.016, 0.984))
    margins = ''.join(color(desktop.getpixel((u, sh // 2))) for u in (x - 10, x + w + 10) if 0 <= u < sw)
    summary = (rect, stripes, edges, rails, margins)
    if state == "legacy":
        # Old code zoomed the 9:8 selection until it covered all horizontal
        # pixels, losing the outer rows of red and yellow.
        return (abs(w - sw) <= 4 and edges == "GB" and rails == "WW"), summary
    expected_width = h * (9 / 16 if state == "fit" else 9 / 8)
    expected = ("RGBYCMOS", "GO") if state == "fit" else ("RRGGBBYY", "RY")
    if state == "bottom half":
        expected = ("CCMMOOSS", "CS")
    return (abs(w - expected_width) <= 8 and (stripes, edges) == expected and
            rails == "WW" and margins == "KK"), summary


def verify(exe, movie, output, legacy):
    log = movie.with_suffix(".log")
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
            "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show",
            "--no-osd", "--no-audio", "--fullscreen", "--autoscale", "--qt-continue=0",
            "--avcodec-hw=none", f"--vout={output}", "--d3d11-upscale-mode=linear",
            "--file-caching=100", "--no-loop", "--no-repeat", "--file-logging", f"--logfile={log}", "--verbose=2", str(movie)]
    with subprocess.Popen(args, cwd=exe.parent) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("No Qt window", player.qt))
            sw, sh = ImageGrab.grab().size
            print(f"Fullscreen {sw}x{sh}, {output}, 540x960 portrait source", flush=True)
            if sw / sh < 1.30:
                raise RuntimeError("Need a landscape display to expose the original overzoom")

            def expect(state):
                seen = []
                def probe():
                    hwnd = player.video()
                    rect = viewport(hwnd) if hwnd else None
                    if not rect:
                        return False
                    result = observe(ImageGrab.grab(), rect, state)
                    if not result:
                        return False
                    ok, summary = result
                    if not seen or summary != seen[-1]:
                        seen.append(summary)
                    return hwnd if ok else None
                try:
                    return wait_for(f"Did not display {state}", probe, timeout=7)
                finally:
                    print(f"{state}: rectangle, rows, boundary probes, rails, margins {seen[-4:]}", flush=True)

            for reverse in (False, True):
                hwnd = expect("fit")
                time.sleep(0.18)
                start, end = (0.003, 0.002), (0.998, 0.5)
                drag(hwnd, end if reverse else start, start if reverse else end, MK_SHIFT)
                hwnd = expect("legacy" if legacy else "top half")
                if not legacy and reverse:
                    drag(hwnd, (0.5, 0.999), (0.5, 0.001), MK_CTRL)
                    hwnd = expect("bottom half")
                send_key(hwnd, ord("0"))
            expect("fit")
            player.close()
            print("PASS: " + ("reproduced original overzoom" if legacy else
                  "complete centered top half at 2x, both drag directions, Ctrl pan and reset"), flush=True)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if "using vout display module" in line or
                                "video inspection" in line or "error:" in line)[-1800:], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", default="direct3d11")
    parser.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-portrait-") as temp:
        movie = Path(temp) / "story.mp4"
        movie.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        verify(args.vlc.resolve(), movie, args.output, args.legacy)


if __name__ == "__main__":
    main()
