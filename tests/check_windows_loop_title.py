"""Check the default title timeout, same-clip loops and folder navigation on Windows."""
import argparse
import gzip
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import ImageGrab

from check_windows_controls import RIGHT, send_key
from check_windows_toolbar_resources import Player
from check_windows_zoom_replay import set_dpi_aware, set_foreground, viewport, wait_for


MODES = {
    "repeat": ["--repeat", "--no-loop", "--input-repeat=0"],
    "loop": ["--no-repeat", "--loop", "--input-repeat=0"],
    "input": ["--no-repeat", "--no-loop", "--input-repeat=1"],
}


def screen_sample(player):
    """Read the video marker and the title from the very same desktop frame."""
    hwnd = player.video()
    if not hwnd or not (rect := viewport(hwnd)):
        return None
    x, y, width, height = rect
    if width < 300 or height < 120:
        return None
    image = ImageGrab.grab(bbox=(x, y, x + width, y + height))
    red, green, blue = image.getpixel((width // 2, height // 2))[:3]
    # Synthetic fixture: dark gray at the top. The lower area is blue
    # for the first 2.25 s, then green until EOF at 4.5 s.
    if red < 60 and blue > 155 and green < 120:
        phase = "start"
    elif red < 60 and green > 155 and blue < 120:
        phase = "end"
    else:
        return None

    top = image.crop((0, 0, width, height // 3)).convert("L")
    ink = top.point(lambda value: 255 if value > 160 else 0)
    box = ink.getbbox()
    title_width = 0
    if box and box[0] < width // 6 and sum(ink.histogram()[1:]) >= 60:
        title_width = box[2] - box[0]
    return phase, title_width


def verify(player, first, second, mode):
    qt = wait_for("VLC main window did not appear", player.qt)
    set_foreground(qt)

    def opening():
        sample = screen_sample(player)
        return sample if sample and sample[0] == "start" and sample[1] > 30 else None

    _, first_width = wait_for("Missing initial opening title", opening, timeout=8)
    start = time.monotonic()
    print(f"{mode}: {first.name} opening title width {first_width}", flush=True)
    last_title = 0.0
    first_clear = None
    seen_end = False
    restart = None
    clear_samples = 0
    while time.monotonic() - start < 12:
        time.sleep(0.048)
        sample = screen_sample(player)
        if not sample:
            continue
        phase, title_width = sample
        elapsed = time.monotonic() - start
        if phase == "end":
            seen_end = True
        elif seen_end and restart is None:
            restart = elapsed
            print(f"{mode}: witnessed actual EOF wrap at {restart:.3f}s", flush=True)

        if title_width > 0:
            if restart is not None:
                raise RuntimeError(f"{mode}: title appeared again on replay at {elapsed:.3f}s")
            last_title = elapsed
            first_clear = None
        elif first_clear is None:
            first_clear = elapsed
        if restart is not None:
            clear_samples += 1
            if elapsed - restart >= 1.4 and clear_samples >= 6:
                break
    else:
        raise RuntimeError(f"{mode}: incomplete replay, seen_end={seen_end}, "
                           f"restart={restart}, clear_samples={clear_samples}")

    print(f"{mode}: last title at {last_title:.3f}s, first clear at {first_clear:.3f}s, "
          f"{clear_samples} title-free samples on replay", flush=True)
    if not (1.45 <= last_title <= 2.30 and 1.50 <= first_clear <= 2.50):
        raise RuntimeError(f"{mode}: expected title for approximately 2s")

    send_key(player.qt(), RIGHT)
    wait_for(f"Right did not open {second.name}",
             lambda: player.find("Qt", f"{second.name} - VLC media player"), timeout=6)

    def switched():
        sample = screen_sample(player)
        return sample if sample and sample[0] == "start" and sample[1] > 1.5 * first_width else None

    _, second_width = wait_for(f"Missing new title for {second.name}", switched, timeout=5)
    print(f"PASS: {mode} showed a single 2s opening title, suppressed it on replay "
          f"and displayed {second.name} ({second_width}px wide) after Right", flush=True)


def run(exe, first, second, mode):
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
            "--no-qt-updates-notif", "--no-qt-system-tray", "--qt-name-in-title",
            "--no-audio", "--no-fullscreen", "--qt-continue=0", "--avcodec-hw=none",
            "--vout=direct3d11", "--file-caching=100", *MODES[mode], str(first)]
    with subprocess.Popen(args, cwd=exe.parent) as process:
        player = Player(process)
        try:
            verify(player, first, second, mode)
            player.close()
        finally:
            if process.poll() is None:
                process.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--mode", choices=["both", "all", *MODES], default="both")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-loop-title-") as temp:
        first = Path(temp) / "A.mp4"
        second = Path(temp) / "B-next-clip.mp4"
        data = gzip.decompress(args.fixture.read_bytes())
        first.write_bytes(data)
        second.write_bytes(data)
        modes = {"both": ["repeat", "loop"], "all": list(MODES)}.get(args.mode, [args.mode])
        for mode in modes:
            run(args.vlc.resolve(), first, second, mode)


if __name__ == "__main__":
    main()
