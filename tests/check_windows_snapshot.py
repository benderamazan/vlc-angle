"""Click the windowed Snapshot button and check the actual PNG in a portable VLC profile."""
import argparse
import gzip
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from PIL import Image

from check_windows_effects import (
    NORMAL, Player, expect, measure, mouse_event, move_cursor, set_dpi_aware,
    set_foreground, viewport, wait_for,
)


OLD_WINDOWS = "0-2;64;27;1;28;64;26;9;64;10;20;19;64-4;37;65;35-4"
OLD_STOCK = "0-2;64;3;1;4;64;7;9;64;10;20;19;64-4;37;65;35-4"


def click_snapshot(player, stock):
    bar = wait_for("No bottom toolbar", lambda: player.find("Qt", "ControlsWidgetClassWindow"))
    x, y, width, height = viewport(bar)
    # The former Shuffle button follows Repeat. Use the actual mouse, never
    # a hotkey or direct snapshot command, so a misplaced icon also fails.
    offset = 267 if stock else 281
    print(f"ControlsWidget at ({x}, {y}), {width}x{height}, clicking x={offset}", flush=True)
    if width <= offset or height < 20 or not move_cursor(x + offset, y + height // 2):
        raise RuntimeError("Cannot reach Snapshot on the bottom toolbar")
    time.sleep(.08)
    mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(.05)
    mouse_event(0x0004, 0, 0, 0, 0)


def verify_capture(folder, phase):
    def read():
        files = list(folder.glob("toolbar-*.png"))
        if not files:
            return None
        if len(files) != 1:
            raise RuntimeError(f"One click created multiple snapshots: {files}")
        try:
            with Image.open(files[0]) as image:
                if image.format != "PNG":
                    raise RuntimeError(f"Unexpected image format {image.format}")
                return measure(image.convert("RGB"))
        except OSError:  # The encoder may not have finished writing the file.
            return None

    result = wait_for("The former Shuffle button did not save a readable PNG", read, timeout=6)
    corners, size, marker, gray, _noise = result
    if (corners, size, marker) != (NORMAL, (256, 144), phase) or abs(gray - 128) > 6:
        raise RuntimeError(f"Snapshot does not match the loaded effects.mp4 frame: {result}")
    return result


def launch(exe, movie, name, layout):
    print(f"Checking {name} profile", flush=True)
    profile = exe.parent / "portable" / "vlc" / "vlc-qt-interface.ini"
    profile.unlink(missing_ok=True)
    if layout:
        # QSettings quotes values containing semicolons in INI files.
        profile.write_text(f'[MainWindow]\nMainToolbar2="{layout}"\n', encoding="utf-8")
    folder = movie.parent / name
    folder.mkdir()
    log = folder / "vlc.log"
    command = [str(exe), "-I", "qt", "--no-one-instance", "--no-one-instance-when-started-from-file",
               "--no-qt-privacy-ask", "--no-qt-updates-notif", "--no-qt-system-tray", "--qt-continue=0",
               "--no-video-title-show", "--no-audio", "--no-osd", "--no-fullscreen", "--autoscale",
               "--avcodec-hw=none", "--vout=direct3d11", "--d3d11-upscale-mode=linear",
               f"--snapshot-path={folder}", "--snapshot-format=png", "--snapshot-prefix=toolbar-",
               "--snapshot-sequential", "--no-snapshot-preview", "--file-logging", f"--logfile={log}",
               "--verbose=2", str(movie)]
    env = dict(os.environ, QT_AUTO_SCREEN_SCALE_FACTOR="0", QT_SCALE_FACTOR="1")
    with subprocess.Popen(command, cwd=exe.parent, env=env) as process:
        player = Player(process)
        try:
            set_foreground(wait_for("No main window", player.qt))
            frame = expect(player, "Source video", NORMAL, False, timeout=15, phase="start")
            time.sleep(.35)
            click_snapshot(player, layout == OLD_STOCK)
            result = verify_capture(folder, frame[2])
            player.close()
        except Exception:
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(term in line.lower()
                      for term in ("snapshot", "png", "error:", "random")))[-1800:], flush=True)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
    if len(list(folder.glob("*.png"))) != 1:
        raise RuntimeError(f"{name}: expected one PNG from one physical click")
    saved = profile.read_text(encoding="utf-8", errors="replace")
    if "bgSize=" not in saved:
        raise RuntimeError("VLC did not use the portable profile")
    if layout:
        updated = layout.rstrip(";").replace(";19;", ";11;")
        if updated not in saved:
            raise RuntimeError(f"{name}: snapshot migration did not preserve the other toolbar buttons")
    print(f"PASS: {name}, Snapshot after Repeat saved one source frame {result}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path, help="effects.mp4.gz")
    args = parser.parse_args()
    set_dpi_aware()
    with tempfile.TemporaryDirectory(prefix="vlc-snapshot-") as directory:
        work = Path(directory)
        # Windows VLC checks for a portable directory beside the executable.
        # Use a copy so testing a saved toolbar cannot edit a user's settings.
        player = work / "player"
        shutil.copytree(args.vlc.resolve().parent, player, ignore=shutil.ignore_patterns("portable"))
        (player / "portable" / "vlc").mkdir(parents=True)
        movie = work / "effects.mp4"
        movie.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        for name, layout in (("fresh", None), ("saved", OLD_WINDOWS),
                             ("saved-editor", OLD_WINDOWS + ";"), ("stock", OLD_STOCK)):
            launch(player / args.vlc.name, movie, name, layout)


if __name__ == "__main__":
    main()
