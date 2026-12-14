"""Quit the packaged Cocoa player mid-clip and check persisted macOS resume data.

Run only on a disposable GitHub-hosted Mac after the first-run defaults are set.
Use Frame_ID_VFR.mp4 (6.33 s) without --stop-time, which disables resume.
"""

import argparse
import os
import platform
import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import unquote


DOMAIN = "org.videolan.vlc"
POSITIONS = "recentlyPlayedMedia"
HISTORY = "recentlyPlayedMediaList"


def read_defaults():
    return plistlib.loads(subprocess.check_output(["defaults", "export", DOMAIN, "-"], timeout=10))


def write_defaults(values):
    subprocess.run(["defaults", "import", DOMAIN, "-"], input=plistlib.dumps(values),
                   check=True, timeout=10)


def play_and_quit(exe, clip):
    env = os.environ.copy()
    for name in ("DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH", "VLC_PLUGIN_PATH"):
        env.pop(name, None)
    env["VLC_DISABLE_BREAKPAD"] = "1"
    command = [exe, "-I", "macosx", "--ignore-config", "--no-media-library",
               "--no-metadata-network-access", "--no-audio", "--macosx-recentitems",
               "--macosx-continue-playback=1", "-vv", clip]
    with tempfile.NamedTemporaryFile() as log:
        path = Path(log.name)
        with subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT) as player:
            try:
                deadline = monotonic() + 30
                while player.poll() is None and monotonic() < deadline:
                    if b"Received first picture" in path.read_bytes():
                        break
                    sleep(.05)
                else:
                    raise RuntimeError("No first picture")
                sleep(1.5)  # Several input position updates, but still well before EOF.
                if player.poll() is not None:
                    raise RuntimeError("VLC exited before quit")
                # darwinvlc.m handles SIGTERM by stopping NSApp on the main queue.
                player.terminate()
                if player.wait(timeout=15) != 0:
                    raise RuntimeError(f"VLC exit code {player.returncode}")
                if b'using interface module "macosx"' not in path.read_bytes():
                    raise RuntimeError("Cocoa interface was not active")
            except Exception:
                print(path.read_bytes()[-4000:].decode(errors="replace"))
                raise
            finally:
                if player.poll() is None:
                    player.kill()
    return read_defaults()


def check_saved(values, key, case):
    seconds = values.get(POSITIONS, {}).get(key)
    if type(seconds) not in (int, float) or not 0 < seconds < 6.34:
        raise RuntimeError(f"{case}: expected a positive numeric position, got {seconds!r}")
    if values.get(HISTORY, []).count(key) != 1:
        raise RuntimeError(f"{case}: missing or duplicate history entry")
    print(f"PASS: {case}, clean Cocoa exit and saved position {seconds:.3f} s", flush=True)
    return seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("video", type=Path)
    args = parser.parse_args()
    if (platform.system() != "Darwin" or platform.machine() != "arm64"
            or os.getenv("GITHUB_ACTIONS") != "true"
            or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"):
        parser.error("Only run on a disposable GitHub-hosted Apple Silicon runner")
    exe = (args.app / "Contents/MacOS/VLC").resolve(strict=True)
    original = read_defaults()
    with tempfile.TemporaryDirectory() as directory:
        clip = Path(directory).resolve() / "Resume check.mp4"
        shutil.copyfile(args.video, clip)
        key = unquote(clip.as_uri())  # VLC stores the decoded file URI, including spaces.
        try:
            clean = original.copy()
            clean.pop(POSITIONS, None)
            clean.pop(HISTORY, None)
            write_defaults(clean)
            first = check_saved(play_and_quit(exe, clip), key, "first save")
            resumed = check_saved(play_and_quit(exe, clip), key, "reopen")
            if resumed <= first + .25:
                raise RuntimeError(f"Playback failed to advance from {first} to {resumed}")

            other = "file:///unrelated.mp4"
            for invalid in ("stale", {"unexpected": 1}):
                write_defaults({**clean, POSITIONS: {key: invalid, other: 42},
                                HISTORY: [other, key]})
                result = play_and_quit(exe, clip)
                check_saved(result, key, f"repair {type(invalid).__name__}")
                if result[POSITIONS].get(other) != 42 or other not in result[HISTORY]:
                    raise RuntimeError("Unrelated playback history was lost")
        finally:
            write_defaults(original)


if __name__ == "__main__":
    main()
