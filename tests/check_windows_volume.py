"""Check decoded PCM at start, Next and Previous in the Windows Qt player.

Two self-generated MJPEG + PCM clips use different tones at the same level.
The file output captures samples after VLC's filters and before Windows mixer
processing. It can run on a hosted runner with no physical sound device.
"""
from array import array
import argparse
from io import BytesIO
import math
from pathlib import Path
from struct import pack
import subprocess
import tempfile
import time

from PIL import Image


RATE, FPS, PEAK, SECONDS = 48000, 10, 8192, 10
CHANNELS = 2
STRIDE = CHANNELS * 2
CAPTURE_MS = 2000
EXPECTED_RMS = PEAK / math.sqrt(2)


def chunk(name, data):
    return name + pack("<I", len(data)) + data + bytes(len(data) % 2)


def clip(path, hz, color):
    """Create an indexed AVI without a fade, encoder delay or external tools."""
    width, height = 160, 90
    jpeg = BytesIO()
    Image.new("RGB", (width, height), color).save(jpeg, "JPEG")
    image = jpeg.getvalue()
    count = RATE // FPS
    samples = [round(PEAK * math.sin(2 * math.pi * hz * i / RATE)) for i in range(count)]
    pcm = b"".join(pack("<hh", v, v) for v in samples)
    frames = FPS * SECONDS
    avih = pack("<14I", 1_000_000 // FPS, FPS*(len(image)+len(pcm)+16), 0, 0x10,
                frames, 0, 2, len(pcm), width, height, 0, 0, 0, 0)
    stream_header = "<4s4sIHH8I4h"
    video = pack(stream_header, b"vids", b"MJPG", 0, 0, 0, 0, 1, FPS, 0, frames,
                 len(image), 0xffffffff, 0, 0, 0, width, height)
    bitmap = pack("<IiiHH4sIiiII", 40, width, height, 1, 24, b"MJPG", width*height*3,
                  0, 0, 0, 0)
    audio = pack(stream_header, b"auds", bytes(4), 0, 0, 0, 0, STRIDE, RATE*STRIDE,
                 0, RATE*SECONDS, len(pcm), 0xffffffff, STRIDE, 0, 0, 0, 0)
    waveform = pack("<HHIIHH", 1, CHANNELS, RATE, RATE*STRIDE, STRIDE, 16)

    def stream(info, fmt):
        return chunk(b"LIST", b"strl" + chunk(b"strh", info) + chunk(b"strf", fmt))

    header = b"hdrl" + chunk(b"avih", avih) + stream(video, bitmap) + stream(audio, waveform)
    data, index = bytearray(b"movi"), bytearray()
    for _ in range(frames):
        for name, payload in ((b"00dc", image), (b"01wb", pcm)):
            index.extend(pack("<4sIII", name, 0x10, len(data), len(payload)))
            data.extend(chunk(name, payload))
    path.write_bytes(chunk(b"RIFF", b"AVI " + chunk(b"LIST", header)
                           + chunk(b"LIST", data) + chunk(b"idx1", index)))


def capture(path, hz):
    """The file sink reopens its output at byte zero for each new clip."""
    required = RATE * STRIDE * CAPTURE_MS // 1000
    try:
        with path.open("rb") as src:
            buf = src.read(required)
    except (FileNotFoundError, PermissionError):
        return None
    if len(buf) != required:
        return None
    audio = array("h", buf)
    tail = audio[-RATE * CHANNELS // 2::CHANNELS]
    freq = 2 * sum(a <= 0 < b for a, b in zip(tail, tail[1:]))
    return audio if abs(freq - hz) <= 4 else None


def measure(audio, title):
    # Check each channel separately to detect a partial fade or channel loss.
    # All intervals are exact whole periods for both 1 and 2 kHz tones.
    for ch in range(CHANNELS):
        track = audio[ch::CHANNELS]

        def rms(start, end):
            values = track[start * RATE // 1000:end * RATE // 1000]
            return math.sqrt(sum(x*x for x in values) / len(values))

        steady = rms(1500, 2000)
        if not .98 * EXPECTED_RMS <= steady <= 1.02 * EXPECTED_RMS:
            raise RuntimeError(f"{title} channel {ch}: incorrect steady RMS {steady:.2f}")
        windows = [(0, 5), (0, 20), (20, 100), (100, 500), (500, 1000), (1000, 1500)]
        levels = [rms(a, b) for a, b in windows]
        print(f"{title} channel {ch} RMS " + ", ".join(
              f"{a}..{b}ms={r:.2f}" for (a, b), r in zip(windows, levels))
              + f", steady={steady:.2f}", flush=True)
        for ms in range(0, 1500, 5):
            ratio = rms(ms, ms+5) / steady
            if abs(ratio - 1) > .025:
                raise RuntimeError(f"{title} channel {ch}: {ms} ms RMS is {ratio:.3f}x steady")


def output_args(path):
    return ["--aout=afile,none", f"--audiofile-file={path}",
            "--audiofile-format=s16", "--no-audiofile-wav"]


def run(exe, folder):
    from check_windows_controls import LEFT, RIGHT, send_key
    from check_windows_toolbar_resources import Player
    from check_windows_zoom_replay import set_dpi_aware, set_foreground, wait_for

    set_dpi_aware()
    a, b = folder/"A.avi", folder/"B.avi"
    clip(a, 1000, "red")
    clip(b, 2000, "blue")
    output = folder/"decoded.pcm"
    log = folder/"vlc.log"
    args = [str(exe), "-I", "qt", "--ignore-config", "--no-one-instance",
            "--no-one-instance-when-started-from-file", "--no-qt-privacy-ask",
            "--no-qt-updates-notif", "--no-qt-system-tray", "--qt-name-in-title",
            "--qt-continue=0", "--no-fullscreen", "--no-video-title-show",
            "--no-loop", "--no-repeat", "--no-random", "--input-repeat=0",
            "--file-logging", f"--logfile={log}", "--verbose=2", *output_args(output), str(a)]
    with subprocess.Popen(args, cwd=exe.parent) as proc:
        player = Player(proc)
        try:
            set_foreground(wait_for("Missing Qt window", player.qt))
            for key, path, hz in ((None, a, 1000), (RIGHT, b, 2000), (LEFT, a, 1000)):
                if key:
                    send_key(player.qt(), key)
                wait_for(f"{path.name} did not open", lambda: player.video() and
                         player.find("Qt", f"{path.name} - VLC media player"), timeout=8)
                samples = wait_for(f"Missing 2 seconds of {hz} Hz PCM from {path.name}",
                                   lambda: capture(output, hz), timeout=7)
                measure(samples, f"{path.name} {hz} Hz")
            player.close()
            print("PASS: decoded level constant from startup through next and previous", flush=True)
        except Exception:
            if log.exists():
                lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
                print("\n".join(line for line in lines if any(word in line for word in
                      ("audio output", "error:", "audio filter", "afile", "zeroes")))[-2500:])
            raise
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)



def inspect_windows_audio(exe, folder):
    """Try a real shared audio endpoint on Windows runners that have one."""
    import ctypes
    import os
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    if not ctypes.windll.winmm.waveOutGetNumDevs():
        print("No Windows playback endpoint. Only file-output samples measured.", flush=True)
        return
    log = folder / "wasapi.log"
    args = [str(exe), "-I", "dummy", "--ignore-config", "--no-one-instance",
            "--no-video", "--aout=mmdevice,none", "--mmdevice-backend=wasapi",
            "--no-repeat", "--no-loop", "--play-and-exit", "--stop-time=1.5",
            "--verbose=2", "--file-logging", f"--logfile={log}",
            str(folder / "A.avi"), str(folder / "B.avi")]
    run = subprocess.run(args, cwd=exe.parent, timeout=40, capture_output=True)
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    for line in text.splitlines():
        if any(s in line for s in ("priming shared", "inserting ", "cannot start audio", "wasapi", "volume changed:")):
            print(line[:200], flush=True)
    if 'using aout stream module "wasapi"' not in text:
        print("No usable WASAPI audio stream. Only file-output samples measured.", flush=True)
        return
    if run.returncode or "cannot start audio stream" in text or text.count("priming shared Windows audio") < 2:
        raise RuntimeError("Windows shared endpoint was not primed for both files")
    print("PASS: Windows shared PCM output started for both files", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vlc", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="vlc-volume-") as tmp:
        run(args.vlc.resolve(), Path(tmp))
        inspect_windows_audio(args.vlc.resolve(), Path(tmp))
