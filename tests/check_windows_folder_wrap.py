"""Exercise both ends of VLC's local-video order with native and Qt keys."""

import argparse
import gzip
import os
import tempfile
from pathlib import Path

from check_windows_controls import verify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("vlc", type=Path)
    parser.add_argument("fixture_gzip", type=Path)
    args = parser.parse_args()
    clip = gzip.decompress(args.fixture_gzip.read_bytes())
    with tempfile.TemporaryDirectory(prefix="vlc-wrap-") as directory:
        folder = Path(directory)
        # verify() starts at 02-middle, sends native Right to the expected
        # file, then Qt Left to return. Put 02-middle last in both orders.
        # The two oldest files tie on date, so natural name order breaks it.
        for stem, offset in (("00-first", 200), ("01-clip10", 100),
                             ("01-clip2", 100), ("02-middle", 300)):
            path = folder / (stem + ".MP4")
            path.write_bytes(clip)
            os.utime(path, (1700000000 + offset,) * 2)
        (folder / "00-excluded.iso").touch()
        verify(args.vlc.resolve(), folder, 1, "00-first", False)
        print("PASS: last -> first -> last by name", flush=True)
        verify(args.vlc.resolve(), folder, 2, "01-clip2", False)
        print("PASS: newest -> oldest -> newest by date with natural-name tie break", flush=True)


if __name__ == "__main__":
    main()
