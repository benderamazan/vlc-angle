"""Generate the 320x180 Ultra+ spatial quality chart (requires ffmpeg with libx264)."""
from pathlib import Path
import gzip
import random
import subprocess
import tempfile

W, H, FPS = 320, 180, 10


def chart():
    # Four test patches with wide gutters. All values use limited-range BT.709.
    rng = random.Random(491620)
    y = bytearray([126]) * (W*H)
    u = bytearray([128]) * (W*H//4)
    v = u.copy()
    for row in range(20, 84):
        for col in range(16, 152):
            y[row*W+col] += rng.randint(-11, 11)
    for plane in (u, v):
        for row in range(10, 42):
            for col in range(84, 152):
                plane[row*(W//2)+col] += rng.randint(-7, 7)
    for row in range(96, 160):
        for col in range(16, 152):
            y[row*W+col] += 10 if col % 4 < 2 else -10
        for col in range(168, 304):
            y[row*W+col] = 194 if 2*(col-236) > 3*(row-128) else 58
    return bytes(y + u + v)


def main():
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "ultra-plus.mp4"
        # A moving white square proves pause, resume and the loop boundary.
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p",
            "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
            "-vf", "loop=loop=119:size=1:start=0,"
                   "drawbox=x=12:y=4:w=12:h=10:c=white:t=fill:enable='lt(t,6)',"
                   "drawbox=x=296:y=4:w=12:h=10:c=white:t=fill:enable='gte(t,6)',"
                   "drawbox=x=154:y=4:w=12:h=10:c=white:t=fill:enable='lt(mod(t,1),0.5)'",
            "-frames:v", "120", "-an", "-c:v", "libx264", "-qp", "1", "-g", "120",
            "-bf", "0", "-threads", "1", "-color_range", "tv", "-colorspace", "bt709",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart",
            str(out)], input=chart(), check=True)
        Path(__file__).with_name("ultra-plus.mp4.gz").write_bytes(
            gzip.compress(out.read_bytes(), mtime=0))


if __name__ == "__main__":
    main()
