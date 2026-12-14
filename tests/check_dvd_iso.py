import argparse
import ctypes as c
import gzip
import os
import shutil
import subprocess
import tempfile
import time
from collections import deque
from contextlib import nullcontext
from pathlib import Path


WIDTH, HEIGHT = 720, 576
PITCH = WIDTH * 4
P = c.c_void_p
I = c.c_int
U = c.c_uint
Lock = c.CFUNCTYPE(P, P, c.POINTER(P))
Display = c.CFUNCTYPE(None, P, P)
Log = c.CFUNCTYPE(None, P, I, P, c.c_char_p, P)
MOUNT_LOG = b"opened DVD from Windows ISO mount at "


def bind(library, name, result, *arguments):
    function = getattr(library, f"libvlc_{name}")
    function.restype = result
    function.argtypes = arguments
    return function


def button_colors(frame, top, bottom):
    white = yellow = 0
    for y in range(top, bottom, 2):
        for x in range(64, 498, 2):
            offset = y * PITCH + 4 * x
            blue, green, red = frame[offset:offset + 3]
            white += min(red, green, blue) > 160
            yellow += red > 140 and green > 115 and blue < 110
    return white, yellow


def verify(library, image, require_mount=True):
    vlc = c.CDLL(str(library))
    new = bind(vlc, "new", P, I, c.POINTER(c.c_char_p))
    release = bind(vlc, "release", None, P)
    log_set = bind(vlc, "log_set", None, P, Log, P)
    new_path = bind(vlc, "media_new_path", P, P, c.c_char_p)
    media_release = bind(vlc, "media_release", None, P)
    new_player = bind(vlc, "media_player_new_from_media", P, P)
    player_release = bind(vlc, "media_player_release", None, P)
    set_callbacks = bind(vlc, "video_set_callbacks", None, P, Lock, P, Display, P)
    set_format = bind(vlc, "video_set_format", None, P, c.c_char_p, U, U, U)
    current_title = bind(vlc, "media_player_get_title", I, P)
    play = bind(vlc, "media_player_play", I, P)
    stop = bind(vlc, "media_player_stop", None, P)
    navigate = bind(vlc, "media_player_navigate", None, P, U)

    cache = b"--no-plugins-cache" if os.name == "nt" else b"--plugins-cache"
    options = (b"--ignore-config", cache, b"--no-audio",
               b"--no-video-title-show", b"--disc-caching=100", b"--verbose=2")
    argv = (c.c_char_p * len(options))(*options)
    instance = new(len(options), argv)
    if not instance:
        raise RuntimeError("could not initialize LibVLC")

    media = player = None
    pixels = c.create_string_buffer(PITCH * HEIGHT)
    frame = None
    mounted = False
    logs = deque(maxlen=12)

    @Log
    def report(_opaque, level, _context, message, _args):
        nonlocal mounted
        if MOUNT_LOG in message:
            mounted = True
        if level >= 3 or b"Windows ISO mount" in message:
            logs.append(message.decode(errors="replace"))

    @Lock
    def lock(_opaque, planes):
        planes[0] = c.addressof(pixels)
        return None

    @Display
    def display(_opaque, _picture):
        nonlocal frame
        frame = pixels.raw

    def wait_for(label, predicate):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            snapshot = frame
            if snapshot is not None and predicate(snapshot):
                return
            time.sleep(0.04)
        raise RuntimeError(f"{label} never rendered. Last VLC logs: {list(logs)}")

    def first_highlighted(snapshot):
        _, first_yellow = button_colors(snapshot, 120, 253)
        second_white, second_yellow = button_colors(snapshot, 264, 390)
        return first_yellow > 40 and second_white > 40 and second_yellow <= 40

    def second_highlighted(snapshot):
        first_white, first_yellow = button_colors(snapshot, 120, 253)
        _, second_yellow = button_colors(snapshot, 264, 390)
        return second_yellow > 40 and first_white > 40 and first_yellow <= 40

    def green_title(snapshot):
        offset = 425 * PITCH + 4 * 600
        blue, green, red = snapshot[offset:offset + 3]
        return current_title(player) > 0 and green > 80 and green > 2 * max(blue, red)

    try:
        log_set(instance, report, None)
        media = new_path(instance, os.fsencode(image))
        if not media:
            raise RuntimeError("could not open ISO as a local file")
        player = new_player(media)
        if not player:
            raise RuntimeError("could not create player")
        set_callbacks(player, lock, None, display, None)
        set_format(player, b"RV32", WIDTH, HEIGHT, PITCH)
        if play(player) != 0:
            raise RuntimeError("playback could not start")
        wait_for("initial DVD menu", first_highlighted)
        if require_mount and not mounted:
            raise RuntimeError(f"missing Windows optical-mount log: {list(logs)}")
        navigate(player, 2)  # libvlc_navigate_down
        wait_for("second highlighted button", second_highlighted)
        navigate(player, 0)  # libvlc_navigate_activate
        wait_for("activated DVD title", green_title)
        wait_for("returned DVD menu", lambda snapshot: current_title(player) == 0
                 and first_highlighted(snapshot))
    finally:
        if player:
            stop(player)
            player_release(player)
        if media:
            media_release(media)
        release(instance)


def verify_mac_launch(executable, image, iso9660_only):
    # Exercise the shipped Cocoa entry point with a bare path. Forcing dvdnav
    # or using a dvd:// URI here would hide a regression in disc detection.
    env = os.environ.copy()
    for key in ("DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH", "VLC_PLUGIN_PATH"):
        env.pop(key, None)
    env["VLC_DISABLE_BREAKPAD"] = "1"
    command = [executable, "-I", "macosx", "--ignore-config", "--no-media-library",
               "--no-macosx-recentitems", "--no-metadata-network-access", "--no-audio",
               "-vv", image]
    markers = [b'using interface module "macosx"', b"buttonUpdate 1", b"Received first picture"]
    if iso9660_only:
        markers.append(b"opened DVD from ISO 9660 VIDEO_TS")
    with tempfile.NamedTemporaryFile() as log:
        path = Path(log.name)
        with subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT) as player:
            try:
                deadline = time.monotonic() + 30
                while player.poll() is None and time.monotonic() < deadline:
                    output = path.read_bytes()
                    if all(marker in output for marker in markers):
                        break
                    time.sleep(.1)
                else:
                    output = path.read_bytes()
                    missing = [marker for marker in markers if marker not in output]
                    raise RuntimeError(f"DVD menu did not open in Cocoa, missing {missing}")
                # The menu is an indefinite still. Quit through darwinvlc's
                # SIGTERM handler, and require a successful shutdown.
                player.terminate()
                if player.wait(timeout=15) != 0:
                    raise RuntimeError(f"Cocoa DVD exit code {player.returncode}")
            except Exception:
                print(path.read_bytes()[-6000:].decode(errors="replace"))
                raise
            finally:
                if player.poll() is None:
                    player.kill()
    print("PASS: Cocoa detected the local ISO, decoded video and selected a DVD menu button",
          flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc_directory", type=Path)
    parser.add_argument("fixture_gzip", type=Path, nargs="+")
    parser.add_argument("--cocoa", action="store_true",
                        help="also launch VLC.app on a Mac with first-run prompts dismissed")
    args = parser.parse_args()
    vlc_directory = args.vlc_directory.resolve()
    windows = os.name == "nt"
    if windows:
        library = vlc_directory / "libvlc.dll"
        dll_directory = os.add_dll_directory(str(vlc_directory))
    else:
        vlc_directory = vlc_directory / "Contents" / "MacOS"
        library = vlc_directory / "lib" / "libvlc.dylib"
        # Unlike Contents/MacOS/VLC, Python has no bundle LC_RPATH.
        c.CDLL(str(library.parent / "libvlccore.dylib"), mode=c.RTLD_GLOBAL)
        dll_directory = nullcontext()
    os.environ["VLC_PLUGIN_PATH"] = str(vlc_directory / "plugins")
    with dll_directory, tempfile.TemporaryDirectory(prefix="vlc-dvd-iso-") as scratch:
        for index, fixture in enumerate(args.fixture_gzip, 1):
            print(f"Checking {fixture.name}", flush=True)
            name = f"Šuma DVD #{index}.ISO" if args.cocoa else "Interactive DVD.iso"
            image = Path(scratch) / name
            with gzip.open(fixture, "rb") as source, image.open("wb") as target:
                shutil.copyfileobj(source, target)
            if args.cocoa:
                verify_mac_launch(vlc_directory / "VLC", image,
                                  fixture.name == "interactive-iso9660-only.iso.gz")
            verify(library, image, require_mount=windows)
            if windows:
                print("PASS: Windows optical mount")
            print("PASS: both DVD button states, title activation, and menu return", flush=True)


if __name__ == "__main__":
    main()
