"""Rebuild the quadrants/noise test clip on a system with ffmpeg and libx264."""
import gzip
from pathlib import Path
import random
import subprocess
import tempfile

WIDTH = 256
HEIGHT = 144
FPS = 25
FRAMES = FPS * 36


def source_pixels():
    noise = random.Random(916015)
    quadrants = ((240, 20, 20), (20, 240, 20), (20, 20, 240), (240, 240, 20))
    for y in range(HEIGHT):
        for x in range(WIDTH):
            if 64 <= x < 192 and 40 <= y < 104:
                # Fixed fine noise on gray for testing spatial noise reduction.
                level = 128 + noise.randint(-10, 10)
                yield bytes((level, level, level))
            else:
                yield bytes(quadrants[int(x >= WIDTH // 2) + 2 * int(y >= HEIGHT // 2)])


def main():
    with tempfile.TemporaryDirectory() as temp:
        mp4 = Path(temp) / "effects.mp4"
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "pipe:0",
            "-vf", f"loop=loop={FRAMES - 1}:size=1:start=0,"
            "drawbox=x=120:y=8:w=16:h=16:c=white:t=fill:enable='lt(t,18)',"
            "drawbox=x=120:y=8:w=16:h=16:c=black:t=fill:enable='gte(t,18)'", "-frames:v", str(FRAMES),
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-qp", "1", "-threads", "1",
            "-g", str(FRAMES), "-bf", "0", "-movflags", "+faststart", str(mp4)],
            input=b"".join(source_pixels()), check=True,
        )
        Path(__file__).with_name("effects.mp4.gz").write_bytes(gzip.compress(mp4.read_bytes(), mtime=0))


if __name__ == "__main__":
    main()
