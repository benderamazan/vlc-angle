import argparse
import ctypes as c
import gzip
import os
import shutil
import tempfile
from pathlib import Path
from threading import Lock
from time import monotonic, sleep


WIDTH, HEIGHT = 256, 144
PLAYING, PAUSED = 3, 4
DVD_MENU, NUMBERED_TITLE = 0, 2
NAV_ACTIVATE, NAV_DOWN = 0, 2
VLC_VAR_BOOL, VLC_VAR_INTEGER = 0x20, 0x30
P, I, U, S = c.c_void_p, c.c_int, c.c_uint, c.c_char_p
VideoLock = c.CFUNCTYPE(P, P, c.POINTER(P))
VideoDisplay = c.CFUNCTYPE(None, P, P)
VideoFormat = c.CFUNCTYPE(U, c.POINTER(P), P, c.POINTER(U), c.POINTER(U),
                          c.POINTER(U), c.POINTER(U))


class VLCValue(c.Union):
    _fields_ = [("integer", c.c_int64), ("boolean", c.c_bool), ("address", P)]


def bind(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify(vlc, core, get_input, image, verbose=False):
    def api(name, result, *arguments):
        return bind(vlc, f"libvlc_{name}", result, *arguments)

    new = api("new", P, I, c.POINTER(S))
    release = api("release", None, P)
    new_media = api("media_new_path", P, P, S)
    release_media = api("media_release", None, P)
    new_player = api("media_player_new_from_media", P, P)
    release_player = api("media_player_release", None, P)
    set_callbacks = api("video_set_callbacks", None, P, VideoLock, P, VideoDisplay, P)
    set_format = api("video_set_format_callbacks", None, P, VideoFormat, P)
    play = api("media_player_play", I, P)
    stop = api("media_player_stop", None, P)
    state = api("media_player_get_state", I, P)
    title = api("media_player_get_title", I, P)
    navigate = api("media_player_navigate", None, P, U)
    pause = api("media_player_set_pause", None, P, I)
    next_frame = api("media_player_next_frame", None, P)
    get_var = bind(core, "var_GetChecked", I, P, S, I, c.POINTER(VLCValue))
    set_var = bind(core, "var_SetChecked", I, P, S, I, VLCValue)
    release_input = bind(core, "vlc_object_release", None, P)

    options = [b"--ignore-config", b"--no-plugins-cache", b"--no-audio", b"--aout=dummy",
               b"--disc-caching=80", b"--file-caching=80", b"--avcodec-hw=none",
               b"--no-video-title-show"]
    if verbose:
        options.append(b"-vvv")
    argv = (S * len(options))(*options)
    instance = new(len(options), argv)
    require(instance, "could not initialize LibVLC")

    media = player = None
    pixels = (c.c_ubyte * (WIDTH * HEIGHT * 3 // 2))()
    shown = []
    frames_lock = Lock()

    @VideoLock
    def video_lock(_opaque, planes):
        base = c.addressof(pixels)
        planes[0] = base
        planes[1] = base + WIDTH * HEIGHT
        planes[2] = base + WIDTH * HEIGHT * 5 // 4
        return base

    @VideoDisplay
    def video_display(_opaque, _picture):
        frame = sum(1 << bit for bit in range(8)
                    if pixels[64 * WIDTH + 25 + 28 * bit] > 128)
        with frames_lock:
            if not shown or shown[-1] != frame:
                shown.append(frame)

    @VideoFormat
    def video_format(_opaque, chroma, width, height, pitches, lines):
        c.memmove(chroma, b"I420", 4)
        width[0], height[0] = WIDTH, HEIGHT
        pitches[0], pitches[1], pitches[2] = WIDTH, WIDTH // 2, WIDTH // 2
        lines[0], lines[1], lines[2] = HEIGHT, HEIGHT // 2, HEIGHT // 2
        return 1

    def frames():
        with frames_lock:
            return shown.copy()

    def wait_for(label, predicate):
        deadline = monotonic() + 8
        while monotonic() < deadline:
            snapshot = frames()
            if predicate(snapshot):
                return snapshot
            sleep(0.01)
        raise RuntimeError(f"{label} timed out, state={state(player)}, "
                           f"title={title(player)}, frames={frames()[-12:]}")

    def is_interactive():
        timeline = get_input(player)
        if not timeline:
            return None
        try:
            value = VLCValue()
            if get_var(timeline, b"dvd-interactive", VLC_VAR_BOOL, c.byref(value)) == 0:
                return value.boolean
            return None
        finally:
            release_input(timeline)

    def frame_step(delta):
        timeline = get_input(player)
        require(timeline, "LibVLC has no active input for frame-step")
        try:
            result = set_var(timeline, b"frame-step", VLC_VAR_INTEGER, VLCValue(integer=delta))
            require(result == 0, f"frame-step {delta:+d} failed with {result}")
        finally:
            release_input(timeline)

    def observe_step(previous, delta, request):
        index = len(frames())
        request()
        wait_for(f"step {delta:+d} from {previous}", lambda observed: len(observed) > index)
        sleep(0.09)
        observed = frames()[index:]
        expected = previous + delta
        require(observed == [expected] and state(player) == PAUSED,
                f"step {delta:+d} from {previous} rendered {observed}, expected only {expected}")
        return expected

    try:
        media = new_media(instance, os.fsencode(image))
        require(media, f"could not open numbered DVD fixture {image}")
        player = new_player(media)
        require(player, "could not create DVD player")
        set_callbacks(player, video_lock, None, video_display, None)
        set_format(player, video_format, None)
        require(play(player) == 0, "DVD playback could not start")

        def menu_playing():
            return title(player) == DVD_MENU and state(player) == PLAYING and is_interactive() is True

        wait_for("interactive DVD menu", lambda observed: observed and menu_playing())
        for delta in (1, -1):
            frame_step(delta)
            sleep(0.2)
            require(menu_playing(), f"frame-step {delta:+d} interrupted the interactive menu")
        print("PASS: DVD menu ignored forward and backward frame steps", flush=True)

        navigate(player, NAV_DOWN)
        navigate(player, NAV_ACTIVATE)
        wait_for("numbered DVD title", lambda observed: observed and 8 <= observed[-1] < 36
                 and title(player) == NUMBERED_TITLE and is_interactive() is False)
        pause(player, 1)
        wait_for("DVD title to pause", lambda _observed: state(player) == PAUSED)
        sleep(0.16)
        current = frames()[-1]
        trace = [current, observe_step(current, 1, lambda: next_frame(player))]
        for delta in (1, 1, 1, 1, -1, -1, 1, 1):
            trace.append(observe_step(trace[-1], delta, lambda: frame_step(delta)))
        current = trace[-1]
        print(f"PASS: DVD title stepped through {trace}", flush=True)

        # Reverse stepping previews decoded frames while preserving the DVD position.
        # The test returns to the last forward frame before resuming the transport.
        index = len(frames())
        pause(player, 0)
        resumed = wait_for("DVD title to resume", lambda observed: len(observed) >= index + 3
                           and state(player) == PLAYING)[index:index + 3]
        require(resumed == [current + 1, current + 2, current + 3],
                f"resuming from frame {current} rendered {resumed}")
        print(f"PASS: DVD resumed with consecutive frames {resumed}", flush=True)
    finally:
        if player:
            stop(player)
            release_player(player)
        if media:
            release_media(media)
        release(instance)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc_directory", type=Path)
    parser.add_argument("fixture_gzip", type=Path)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("this entry point requires Windows and a VLC package")

    vlc_directory = args.vlc_directory.resolve()
    os.environ["VLC_PLUGIN_PATH"] = str(vlc_directory / "plugins")
    with os.add_dll_directory(str(vlc_directory)), tempfile.TemporaryDirectory(prefix="vlc-dvd-steps-") as scratch:
        core = c.CDLL(str(vlc_directory / "libvlccore.dll"))
        vlc = c.CDLL(str(vlc_directory / "libvlc.dll"))
        try:
            get_input = bind(vlc, "libvlc_get_input_thread", P, P)
        except AttributeError as exc:
            raise RuntimeError("Windows libvlc.dll must export libvlc_get_input_thread to test signed frame-step") from exc
        image = Path(scratch) / "Numbered DVD frames.iso"
        with gzip.open(args.fixture_gzip, "rb") as source, image.open("wb") as target:
            shutil.copyfileobj(source, target)
        verify(vlc, core, get_input, image, args.verbose)


if __name__ == "__main__":
    main()
