import argparse
import gzip
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from check_windows_controls import LEFT, RIGHT, VIDEO_WINDOW_CLASS, send_key, windows
from check_windows_dvd_ui import MK_LBUTTON, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE
from check_windows_dvd_ui import message, point, read_pixels, remote_connect, remote_port, set_foreground, snapshot_pixels


def color_family(color):
    channels = [(color >> shift) & 255 for shift in (0, 8, 16)]
    return tuple(index for index, value in enumerate(channels) if value >= max(channels) * 0.65)


def wait_for(label, probe, timeout=6.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := probe():
            return result
        time.sleep(0.018)
    raise RuntimeError(label)


class Player:
    def __init__(self, process, folder, remote):
        self.process = process
        self.folder = folder
        self.remote = remote

    def find(self, kind, title=""):
        return max((entry for entry in windows(self.process.pid) if entry[1].startswith(kind)
                    and (not title or title in entry[2]) and entry[3] > 0 and entry[4]),
                   key=lambda entry: entry[3], default=(None,))[0]

    def qt(self, title=" - VLC media player"):
        return self.find("Qt", title)

    def video(self):
        return self.find(VIDEO_WINDOW_CLASS)

    def snapshot(self, locations, timeout=2):
        existing = set(self.folder.glob("*.png"))
        wait_for("video window disappeared", self.video)
        self.remote.sendall(b'snapshot\n')

        def read():
            for path in set(self.folder.glob("*.png")) - existing:
                try:
                    return tuple(map(color_family, snapshot_pixels(path, locations)))
                except (ValueError, OSError):
                    continue
            return None

        return wait_for("VLC has not saved a snapshot", read, timeout)

    def open(self, expected):
        wait_for(f"player did not show {expected}", lambda: self.qt(f"{expected}.mp4 - VLC media player"))


def verify(exe, folder, check, strict):
    log = folder / "player.log"
    port = remote_port()
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
            "--no-qt-updates-notif", "--no-qt-system-tray", "--no-video-title-show", "--qt-name-in-title",
            "--no-osd", "--avcodec-hw=none", "--vout=wingdi", "--no-audio", "--qt-continue=0",
            "--key-jump+short=Right", "--key-jump-short=Left",
            "--qt-fullscreen-folder-order=1", f"--snapshot-path={folder}", "--snapshot-format=png",
            "--snapshot-sequential", "--snapshot-width=160", "--snapshot-height=96",
            "--no-snapshot-preview", "--extraintf=rc", "--rc-quiet", f"--rc-host=127.0.0.1:{port}",
            "--file-logging", f"--logfile={log}", "--verbose=2", str(folder / "03-sample.mp4")]
    with subprocess.Popen(args, cwd=exe.parent) as process:
        try:
            remote = remote_connect(port)
        except RuntimeError:
            process.terminate()
            raise
        player = Player(process, folder, remote)
        try:
            player.open("03-sample")
            wait_for("first native video window", player.video)
            time.sleep(0.45)
            check(player, strict)
        except Exception:
            remote.sendall(b'quit\n')
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                relevant = [line for line in lines if any(what in line for what in (
                    "Creating an input", "playlist", "snapshot", "seek", "buffering done", "control type"))]
                print("\n".join(relevant[-65:]), flush=True)
            raise
        finally:
            remote.close()
            if process.poll() is None:
                process.terminate()


def folder_speed(player, strict):
    sample = [(0.05, 0.15)]
    set_foreground(player.qt())
    initial = player.snapshot(sample)[0]
    screen = read_pixels(player.video(), sample)
    direct = screen is not None and color_family(screen[0]) == initial
    print(f"Folder timing observation: {'screen pixels' if direct else 'decoded snapshots'}", flush=True)
    elapsed = []

    for index in range(6):
        right = index % 2 == 0
        key = RIGHT if right else LEFT
        current = player.qt()
        start = time.monotonic()
        send_key(current, key)
        player.open("04-sample" if right else "03-sample")

        def changed():
            expected = (1,) if right else (0,)
            window = player.video()
            if direct and window is not None:
                screen = read_pixels(window, sample)
                if screen and color_family(screen[0]) == expected:
                    return True
                return None
            try:
                return player.snapshot(sample, timeout=0.31)[0] == expected
            except RuntimeError:
                return False

        wait_for("no new picture after folder arrow", changed)
        elapsed.append((time.monotonic() - start) * 1000)

    print("Folder arrows to a new decoded picture in milliseconds: "
          + ", ".join(f"{duration:.0f}" for duration in elapsed)
          + f", median {statistics.median(elapsed):.0f}", flush=True)

    current = player.qt()
    start = time.monotonic()
    for _ in range(8):
        send_key(current, RIGHT)
        time.sleep(0.032)
    try:
        player.open("11-sample")
        print(f"PASS: eight rapid Windows arrows reached the eighth file in "
              f"{1000 * (time.monotonic() - start):.0f} ms", flush=True)
    except RuntimeError:
        titles = [window[2] for window in windows(player.process.pid) if " - VLC media player" in window[2]]
        print(f"Eight rapid Windows arrows stopped at {titles}", flush=True)
        if strict:
            raise


def seekbar(player, strict):
    sample = [(0.5, 0.5)]
    # A paused file should keep the correct video frame on the final slider position.
    send_key(player.qt(), 0x20)
    time.sleep(0.35)
    initial = player.snapshot(sample)[0]
    slider = wait_for("Qt input controls are missing", lambda: player.find("Qt", "InputControlsWidgetClassWindow"))
    message(slider, WM_LBUTTONDOWN, MK_LBUTTON, point(slider, (0.24, 0.50)))
    observed_while_dragging = []
    for dx in (0.34, 0.45, 0.64):
        start = time.monotonic()
        while time.monotonic() - start < 0.28:
            fraction = ((time.monotonic() - start) * 3) % 0.03
            message(slider, WM_MOUSEMOVE, MK_LBUTTON, point(slider, (dx + fraction, 0.50)))
            time.sleep(0.025)
        observed_while_dragging.append(player.snapshot(sample)[0])
    message(slider, WM_LBUTTONUP, 0, point(slider, (0.72, 0.50)))
    landed = wait_for("seekbar release did not land on the magenta time segment",
                      lambda: player.snapshot(sample)[0] == (0, 2))
    time.sleep(0.35)
    if player.snapshot(sample)[0] != (0, 2):
        raise RuntimeError("paused picture changed after seekbar release")
    print(f"Seekbar Windows frames while dragging: {initial} -> {observed_while_dragging}. "
          f"Released and held the target: {landed}", flush=True)
    if strict and len(set(observed_while_dragging)) < 2:
        raise RuntimeError("seekbar did not preview changing frames during the drag")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture_directory", type=Path)
    parser.add_argument("--check", choices=("folder", "seekbar"), required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    clip = [gzip.decompress((args.fixture_directory / f"sample-{index}.mp4.gz").read_bytes())
            for index in range(1, 4)]
    with tempfile.TemporaryDirectory(prefix="vlc-responsiveness-") as temporary:
        folder = Path(temporary)
        for i in range(1, 13):
            (folder / f"{i:02d}-sample.mp4").write_bytes(clip[i % len(clip)])
        verify(args.vlc.resolve(), folder, folder_speed if args.check == "folder" else seekbar, args.strict)


if __name__ == "__main__":
    main()
