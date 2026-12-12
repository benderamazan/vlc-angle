import argparse
import gzip
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image

from check_windows_dvd_ui import remote_connect, remote_port


def find_title_picture(snapshot_directory, remote):
    for _attempt in range(8):
        before = set(snapshot_directory.glob("vlcsnap-*.png"))
        remote.sendall(b"snapshot\n")
        deadline = time.monotonic() + 0.60
        while time.monotonic() < deadline:
            for path in set(snapshot_directory.glob("vlcsnap-*.png")) - before:
                try:
                    with Image.open(path) as snapshot:
                        white = snapshot.convert("L").point(lambda value: 255 if value > 160 else 0)
                        if box := white.getbbox():
                            return white.size, box
                except OSError:
                    pass
            time.sleep(0.03)
    raise RuntimeError("No visible name on the opening video")


def verify(exe, sample, snapshot_directory):
    port = remote_port()
    arguments = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
                 "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
                 "--no-qt-updates-notif", "--no-qt-system-tray", "--vout=wingdi",
                 "--no-audio", "--avcodec-hw=none", "--fullscreen", "--video-title-show",
                 "--video-title-timeout=8000", "--osd", "--extraintf=rc",
                 "--rc-quiet", f"--rc-host=127.0.0.1:{port}",
                 f"--snapshot-path={snapshot_directory}", "--snapshot-format=png",
                 "--snapshot-sequential", "--no-snapshot-preview", str(sample)]
    with subprocess.Popen(arguments, cwd=exe.parent) as player:
        try:
            with remote_connect(port) as remote:
                (width, height), (left, top, right, bottom) = find_title_picture(snapshot_directory, remote)
                print(f"Opening title box {(left, top, right, bottom)} in {(width, height)}", flush=True)
                if not (0.01 * width <= left < 0.15 * width and
                        0.01 * height <= top < 0.15 * height and
                        0.005 * height <= bottom - top < 0.06 * height):
                    raise RuntimeError("Opening title is outside the expected upper-left compact bounds")
                print("PASS: opening filename appeared in a compact upper-left title", flush=True)
        finally:
            if player.poll() is None:
                player.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vlc-title-osd-") as scratch:
        directory = Path(scratch)
        sample = directory / "GoPro – Četvrti kadar.mp4"
        sample.write_bytes(gzip.decompress(args.fixture.read_bytes()))
        verify(args.vlc.resolve(), sample, directory)


if __name__ == "__main__":
    main()
