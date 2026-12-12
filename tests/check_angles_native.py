"""Exercise libdvdnav angle changes in angles.iso.xz, then decode the selected sectors.

This Linux fixture check requires libdvdnav.so.4 and ffmpeg. It is separate
from the Windows test of the player's actual shortcuts and displayed pixels.
"""
import argparse
import ctypes as c
from itertools import groupby
import lzma
import os
from pathlib import Path
import struct
import subprocess
import tempfile


BLOCK, STILL, NAV, STOP, WAIT = 0, 2, 7, 8, 13
SEQUENCE = [1, 2, 3, 1, 3, 2, 1, 3]


def selected_sectors(image):
    lib = c.CDLL("libdvdnav.so.4")
    integer, ptr = c.c_int32, c.c_void_p
    int_ptr = c.POINTER(integer)
    nav = ptr()

    def call(name, args, *values):
        fn = getattr(lib, "dvdnav_" + name)
        fn.restype = integer
        fn.argtypes = [ptr, *args]
        if fn(nav, *values) != 1:
            raise RuntimeError(name)

    lib.dvdnav_open.argtypes = (c.POINTER(ptr), c.c_char_p)
    if lib.dvdnav_open(c.byref(nav), os.fsencode(image)) != 1:
        raise RuntimeError("dvdnav_open")
    block = c.create_string_buffer(2048)
    event, size, angle, count = integer(), integer(), integer(), integer()
    selected = bytearray()
    vobs = []
    try:
        call("title_play", [integer], 2)
        for _ in range(5000):
            call("get_next_block", [ptr, int_ptr, int_ptr], block, c.byref(event), c.byref(size))
            if event.value == WAIT:
                call("wait_skip", [])
            elif event.value == NAV:
                # Title 1 uses VOB 1. The test views use VOBs 2, 3 and 4.
                vob = struct.unpack_from(">H", block.raw, 1031+24)[0]
                if vob < 2:
                    break
                vobs.append(vob-1)
                # The following VOBU was already selected at this NAV pack.
                # Request each change early so each view lasts five GOPs.
                target, remainder = divmod(len(vobs)+1, 5)
                if not remainder and target < len(SEQUENCE):
                    wanted = SEQUENCE[target]
                    call("angle_change", [integer], wanted)
                    call("get_angle_info", [int_ptr, int_ptr], c.byref(angle), c.byref(count))
                    if (angle.value, count.value) != (wanted, 3):
                        raise RuntimeError(f"Expected {wanted}/3, got {angle.value}/{count.value}")
            elif event.value == BLOCK:
                selected.extend(block.raw[:size.value])
            elif event.value in (STILL, STOP):
                break
    finally:
        call("close", [])
    if vobs != [v for v in SEQUENCE for _ in range(5)]:
        raise RuntimeError(f"Wrong physical angle sequence: {vobs}")
    return selected


def verify(image):
    pixels = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", "pipe:0", "-vf", "crop=4:4:360:288",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"], input=selected_sectors(image))
    frames = []
    for pos in range(0, len(pixels), 48):
        rgb = pixels[pos:pos+3]
        if max(rgb) < 180 or sum(rgb)-max(rgb) > 110:
            raise RuntimeError(f"Unexpected center color in frame {len(frames)}: {tuple(rgb)}")
        frames.append(1+rgb.index(max(rgb)))
    groups = [(n, len(list(x))) for n, x in groupby(frames)]
    print("Decoded center colors (1 red, 2 green, 3 blue) and frame counts", groups)
    if groups != [(n, 75) for n in SEQUENCE]:
        raise RuntimeError("Decoded camera sequence did not match the requested angles")
    print("PASS: 600 decoded frames across all three views")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path, help="angles.iso.xz")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        image = Path(temp) / "angles.iso"
        image.write_bytes(lzma.decompress(args.fixture.read_bytes()))
        verify(image)
