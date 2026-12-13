"""Smoke test the bundled VLC and measure software playback on the numbered VFR clip."""

import argparse
import ctypes as c
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path
from statistics import median
from threading import Condition
from time import monotonic, sleep


WIDTH, HEIGHT = 256, 144
PLAYING, PAUSED = 3, 4
VLC_VAR_INTEGER = 0x30
P, S, I, U = c.c_void_p, c.c_char_p, c.c_int, c.c_uint
VideoLock = c.CFUNCTYPE(P, P, c.POINTER(P))
VideoDisplay = c.CFUNCTYPE(None, P, P)
VideoFormat = c.CFUNCTYPE(U, c.POINTER(P), P, c.POINTER(U), c.POINTER(U),
                          c.POINTER(U), c.POINTER(U))


class VLCValue(c.Union):
    _fields_ = [("integer", c.c_int64), ("address", P)]


class VLCList(c.Structure):
    _fields_ = [("type", I), ("count", I), ("values", c.POINTER(VLCValue))]


def bind(lib, name, result, *arguments):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, arguments
    return fn


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def mac_outputs():
    cg = c.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    display = bind(cg, "CGMainDisplayID", U)()
    if not display or not bind(cg, "CGDisplayIsActive", U, U)(display):
        print("No active display. Native launch will use dummy interface and output.")
        return "dummy", "dummy"
    with tempfile.TemporaryDirectory() as folder:
        probe = Path(folder) / "check-gl"
        source = Path(__file__).with_name("check_mac_opengl.m")
        subprocess.run(["xcrun", "clang", "-fobjc-arc", "-framework", "Cocoa",
                        "-framework", "OpenGL", source, "-o", probe], check=True)
        result = subprocess.check_output([probe], text=True, timeout=15).strip()
    print(f"OpenGL context probe: {result}", flush=True)
    formats = dict(item.split("=") for item in result.split())
    for mode in ("layer", "view"):
        require(formats[mode] == "1" or formats["old_" + mode] == "0",
                f"Lost the accelerated {mode} format relative to the original build")
    if formats["layer"] == "1":
        return "macosx", "caopengllayer"
    if formats["view"] == "1":
        return "macosx", "vout_macosx"
    if formats["soft_view"] == "1":
        print("Testing automatic fallback to an unaccelerated OpenGL view.")
        return "macosx", "fallback"
    print("No usable OpenGL context. Testing Cocoa with dummy video output.")
    return "macosx", "dummy"


def launch(executable, video, interface, output):
    select_output = [] if output == "fallback" else ["--vout=" + output]
    command = [executable, "-I", interface, *select_output, "--ignore-config",
               "--no-media-library", "--no-metadata-network-access", "--no-audio", "--no-video-title-show",
               "--play-and-exit", "--stop-time=1.3", "-vv", video]
    # Python needs a search path for LibVLC. Launch the bundle with just
    # its own LC_RPATH so a broken application cannot pass the launch check.
    env = os.environ.copy()
    env.pop("DYLD_LIBRARY_PATH", None)
    env.pop("VLC_PLUGIN_PATH", None)
    print(f"Launching {interface}, {output}", flush=True)
    try:
        result = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", timeout=40)
    except subprocess.TimeoutExpired as error:
        tail = (error.output or b"")[-12000:].decode(errors="replace")
        raise RuntimeError(f"VLC did not exit after playback\n{tail}") from error
    log = result.stdout
    # --vout=vout_macosx is a selection alias. VLC logs the first
    # shortcut of that module ("macosx") once the view has opened.
    display_module = {"dummy": "vdummy", "fallback": "macosx",
                      "vout_macosx": "macosx"}.get(output, output)
    markers = [f'using interface module "{interface}"', 'using video decoder module "',
               f'using vout display module "{display_module}"',
               "Received first picture", "end of playlist, exiting"]
    if output == "fallback":
        markers.append("Using fallback OpenGL pixel format")
    if display_module == "macosx":
        markers.append("Presented first OpenGL frame")
    for line in log.splitlines():
        if any(marker in line for marker in ("using video decoder module", "using vout display module",
                                              "Using fallback OpenGL", "Presented first OpenGL frame")):
            print(line, flush=True)
    print("Late-picture warnings during launch:", log.count("picture is too late to be displayed"))
    missing = [marker for marker in markers if marker not in log]
    if result.returncode or missing:
        raise RuntimeError(f"VLC exit={result.returncode}, missing={missing}\n{log[-12000:]}")
    print(f"Native launch, decode and clean exit OK ({interface}, {output})", flush=True)


def verify(vlc, core, clips):
    def api(name, result, *args):
        return bind(vlc, "libvlc_" + name, result, *args)

    new = api("new", P, I, c.POINTER(S))
    release = api("release", None, P)
    new_media = api("media_new_path", P, P, S)
    release_media = api("media_release", None, P)
    new_player = api("media_player_new", P, P)
    release_player = api("media_player_release", None, P)
    set_media = api("media_player_set_media", None, P, P)
    play = api("media_player_play", I, P)
    pause = api("media_player_set_pause", None, P, I)
    state = api("media_player_get_state", I, P)
    stop = api("media_player_stop", None, P)
    set_callbacks = api("video_set_callbacks", None, P, VideoLock, P, VideoDisplay, P)
    set_format = api("video_set_format_callbacks", None, P, VideoFormat, P)
    children = bind(core, "vlc_list_children", c.POINTER(VLCList), P)
    list_release = bind(core, "vlc_list_release", None, c.POINTER(VLCList))
    var_type = bind(core, "var_Type", I, P, S)
    set_var = bind(core, "var_SetChecked", I, P, S, I, VLCValue)

    # Exercise the signed action used by the fork, including its reverse cache.
    # The input is a child of the player. The list holds its reference until release.
    def step(delta):
        items = children(player)
        require(items, "Failed to enumerate player children")
        try:
            for i in range(items.contents.count):
                obj = items.contents.values[i].address
                if var_type(obj, b"frame-step") & 0xf0 == VLC_VAR_INTEGER:
                    rc = set_var(obj, b"frame-step", VLC_VAR_INTEGER, VLCValue(integer=delta))
                    require(rc == 0, f"frame-step {delta:+d} failed ({rc})")
                    return
            raise RuntimeError("No active input with signed frame-step")
        finally:
            list_release(items)

    # libvlc_video_lock_cb requires 32-byte aligned plane addresses.
    size = WIDTH * HEIGHT * 3 // 2
    storage = c.create_string_buffer(size + 31)
    pixels = (c.c_ubyte * size).from_buffer(storage, -c.addressof(storage) % 32)
    shown = []
    lock = Condition()

    @VideoFormat
    def video_format(_opaque, chroma, width, height, pitches, lines):
        c.memmove(chroma, b"I420", 4)
        width[0], height[0] = WIDTH, HEIGHT
        pitches[0], pitches[1], pitches[2] = WIDTH, WIDTH // 2, WIDTH // 2
        lines[0], lines[1], lines[2] = HEIGHT, HEIGHT // 2, HEIGHT // 2
        return 1

    @VideoLock
    def video_lock(_opaque, planes):
        base = c.addressof(pixels)
        planes[0], planes[1] = base, base + WIDTH * HEIGHT
        planes[2] = base + WIDTH * HEIGHT * 5 // 4
        return base

    @VideoDisplay
    def display(_opaque, _picture):
        now = monotonic()
        # Each frame encodes its ID as eight light/dark patches in the Y plane.
        frame = sum(1 << bit for bit in range(8)
                    if pixels[64 * WIDTH + 25 + 28 * bit] > 128)
        with lock:
            if not shown or shown[-1][0] != frame:
                shown.append((frame, now))
                lock.notify_all()

    def frames():
        with lock:
            return shown.copy()

    def wait_for(label, predicate):
        deadline = monotonic() + 10
        while monotonic() < deadline:
            snapshot = frames()
            if predicate(snapshot):
                return snapshot
            sleep(0.004)
        raise RuntimeError(f"{label} timed out, state={state(player)}, frames={frames()[-8:]}")

    def check_steps(deltas):
        before = frames()
        expected = before[-1][0]
        samples = []
        for index, delta in enumerate(deltas, start=len(before)):
            expected += delta
            started = monotonic()
            step(delta)
            # Wake on the actual callback. A fixed sleep between detents can
            # hide a race between presenting a frame and reversing direction.
            with lock:
                require(lock.wait_for(lambda: len(shown) > index, timeout=10),
                        f"Step to {expected} timed out, recent frames={shown[-8:]}")
                observed, timestamp = shown[index]
                require(len(shown) == index + 1 and observed == expected and timestamp >= started,
                        f"Expected one frame at {expected}, got {shown[index:]}")
            require(state(player) == PAUSED, f"Player left pause at frame {expected}")
            latency = (timestamp - started) * 1000
            timings[delta].append(latency)
            samples.append(latency)
        return samples

    args = [b"--ignore-config", b"--no-plugins-cache", b"--no-audio", b"--aout=dummy",
            b"--codec=avcodec,none", b"--avcodec-hw=none", b"--no-video-title-show",
            b"--no-drop-late-frames"]
    instance = new(len(args), (S * len(args))(*args))
    require(instance, "Failed to initialize LibVLC")
    player = None
    timings = {-1: [], 1: []}
    try:
        player = new_player(instance)
        require(player, "Failed to create player")
        set_callbacks(player, video_lock, None, display, None)
        set_format(player, video_format, None)
        for label, path in zip(("Open", "Switch"), clips):
            media = new_media(instance, os.fsencode(path))
            require(media, f"Failed to open {path}")
            started = monotonic()
            try:
                set_media(player, media)
            finally:
                release_media(media)
            with lock:
                shown.clear()
            require(play(player) == 0, f"Failed to play {path}")
            playing = wait_for(label, lambda seq: len(seq) >= 27 and state(player) == PLAYING)
            ids = [f for f, _ in playing]
            require(ids == list(range(len(ids))), f"{label} frame order incorrect: {ids}")
            print(f"{label} to first I420 callback: {(playing[0][1]-started)*1000:.1f} ms")
            pause(player, 1)
            wait_for("Pause", lambda _: state(player) == PAUSED)
            sleep(0.2)
            check_steps([-1] * 5 + [1] * 5 + [-1, 1, -1, 1])
            # Reverse through the six most recent pictures, then step four
            # frames past the newest cached picture and reverse again.
            sequence = [1] * 10 + [-1] * 6 + [1] * 10 + [-1] * 6 + [1] * 6
            samples = check_steps(sequence)
            print(f"{label} verified {len(samples)} frame IDs (+10 -6 +10 -6 +6), "
                  f"first reverse {samples[10]:.2f} ms, second reverse {samples[26]:.2f} ms, "
                  f"sum of step-to-I420 latencies {sum(samples):.2f} ms", flush=True)
            paused = frames()
            paused_id = paused[-1][0]
            pause(player, 0)
            resumed = wait_for("Resume", lambda seq: state(player) == PLAYING
                               and len(seq) >= len(paused) + 3)
            ids = [f for f, _ in resumed[len(paused):len(paused) + 3]]
            require(ids == list(range(paused_id + 1, paused_id + 4)),
                    f"Unexpected frames after resuming from {paused_id}: {ids}")
    finally:
        if player:
            stop(player)
            release_player(player)
        release(instance)
    for delta, values in timings.items():
        print(f"Frame {delta:+d} to I420 callback, n={len(values)}: "
              f"median {median(values):.1f} ms, max {max(values):.1f} ms")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("video", type=Path, help="decoded Frame_ID_VFR.mp4 fixture")
    args = parser.parse_args()
    require(platform.system() == "Darwin" and platform.machine() == "arm64",
            "Run with native Apple Silicon Python")
    root = args.app.resolve() / "Contents" / "MacOS"
    video = args.video.resolve(strict=True)
    launch_error = None
    try:
        launch(root / "VLC", video, *mac_outputs())
    except (RuntimeError, subprocess.SubprocessError) as error:
        launch_error = error
        print("Native launch check failed, continuing with the independent frame check.", flush=True)
    os.environ["VLC_PLUGIN_PATH"] = str(root / "plugins")
    core = c.CDLL(str(root / "lib/libvlccore.dylib"), mode=c.RTLD_GLOBAL)
    vlc = c.CDLL(str(root / "lib/libvlc.dylib"))
    print("Software decode, 256x144 H.264 VFR with B-frames, two local paths")
    with tempfile.TemporaryDirectory() as folder:
        second = Path(folder) / "Second clip.mp4"
        shutil.copyfile(video, second)
        verify(vlc, core, [video, second])
    if launch_error:
        raise launch_error


if __name__ == "__main__":
    main()
