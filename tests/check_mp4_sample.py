import argparse
import ctypes as c
import gzip
import os
import shutil
import tempfile
from contextlib import nullcontext
from pathlib import Path
from threading import Event

from check_dvd_iso import Display, I, Lock, P, U, bind


WIDTH, HEIGHT = 160, 96
PITCH = WIDTH * 4


def verify(library, sample):
    vlc = c.CDLL(str(library))
    new = bind(vlc, "new", P, I, c.POINTER(c.c_char_p))
    release = bind(vlc, "release", None, P)
    new_media = bind(vlc, "media_new_path", P, P, c.c_char_p)
    release_media = bind(vlc, "media_release", None, P)
    new_player = bind(vlc, "media_player_new_from_media", P, P)
    release_player = bind(vlc, "media_player_release", None, P)
    set_callbacks = bind(vlc, "video_set_callbacks", None, P, Lock, P, Display, P)
    set_format = bind(vlc, "video_set_format", None, P, c.c_char_p, U, U, U)
    play = bind(vlc, "media_player_play", I, P)
    stop = bind(vlc, "media_player_stop", None, P)

    options = (b"--ignore-config", b"--no-plugins-cache", b"--demux=mp4",
               b"--avcodec-hw=none", b"--no-audio", b"--aout=dummy", b"--file-caching=100",
               b"--no-video-title-show")
    instance = new(len(options), (c.c_char_p * len(options))(*options))
    if not instance:
        raise RuntimeError("could not initialize LibVLC")

    pixels = (c.c_ubyte * (PITCH * HEIGHT))()
    green_frame = Event()

    @Lock
    def lock(_opaque, planes):
        planes[0] = c.addressof(pixels)
        return None

    @Display
    def display(_opaque, _picture):
        offset = HEIGHT // 2 * PITCH + WIDTH // 2 * 4
        blue, green, red = pixels[offset:offset + 3]
        if green > 120 and green > max(blue, red) * 2:
            green_frame.set()

    media = player = None
    try:
        media = new_media(instance, os.fsencode(sample))
        if not media:
            raise RuntimeError("could not create media")
        player = new_player(media)
        if not player:
            raise RuntimeError("could not create media player")
        set_callbacks(player, lock, None, display, None)
        set_format(player, b"RV32", WIDTH, HEIGHT, PITCH)
        if play(player) != 0 or not green_frame.wait(10):
            raise RuntimeError("HEVC frame did not render from the EOF-sized MP4")
    finally:
        if player:
            stop(player)
            release_player(player)
        if media:
            release_media(media)
        release(instance)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc_library", type=Path)
    parser.add_argument("fixture_gzip", type=Path)
    args = parser.parse_args()
    library = args.vlc_library.resolve()
    dll_path = nullcontext()
    if os.name == "nt":
        dll_path = os.add_dll_directory(str(library.parent))
        os.environ["VLC_PLUGIN_PATH"] = str(library.parent / "plugins")
    with dll_path, tempfile.TemporaryDirectory(prefix="vlc-mp4-") as directory:
        sample = Path(directory) / "EOF-sized metadata.mp4"
        with gzip.open(args.fixture_gzip, "rb") as source, sample.open("wb") as target:
            shutil.copyfileobj(source, target)
        verify(library, sample)
    print("PASS: rendered HEVC with an EOF-sized moov and incomplete timecode track")


if __name__ == "__main__":
    main()
