"""Synthesize a 16 s Blu-ray packet test clip with a binary frame number, two IDRs and AAC in a private PID."""
import gzip
from pathlib import Path
import subprocess

def picture(n):
    tile = bytes((238,)) * 48
    dark = bytes((16,)) * 48
    # A row of 10 bars, with bright/dark bookends and eight bits, LSB first.
    row = b' '.ljust(34,b' ') + tile + b''.join(tile if n & (1<<i) else dark for i in range(8)) + dark + b' '*34
    return b'\x60'*(548*130) + row*220 + b'\x60'*(548*130) + bytes((128,))*(548*240)

def main():
    dest=Path(__file__).with_name('chart.m2ts')
    frames=b''.join(picture(i) for i in range(160))
    cmd=['ffmpeg','-loglevel','error','-y','-f','rawvideo','-framerate','10','-video_size','548x480',
         '-pixel_format','yuv420p','-i','pipe:0','-f','lavfi','-i','anullsrc=r=44100:cl=stereo:d=15.60',
         '-vf','setsar=960/959:max=1000','-af','asetpts=PTS-7796','-c:v','libx264','-profile:v','high',
         '-x264-params','keyint=90:scenecut=0:bframes=3:b-adapt=0:threads=1:nal-hrd=cbr',
         '-b:v','172k','-minrate','172k','-maxrate','172k','-bufsize','172k',
         '-c:a','aac','-f','mpegts','-mpegts_m2ts_mode','1',str(dest)]
    subprocess.run(cmd,input=frames,check=True)
    dest.with_suffix('.m2ts.gz').write_bytes(gzip.compress(dest.read_bytes(),mtime=0))
    # Open-GOP CRA with a leading picture that sorts before it in display order.
    hevc = dest.with_name("chart-hevc.m2ts")
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-i', str(dest),
                    '-map', '0:v:0', '-map', '0:a:0', '-c:v', 'libx265',
                    '-preset', 'ultrafast', '-x265-params',
                    'pools=2:frame-threads=2:scenecut=0:keyint=90:log-level=error',
                    '-c:a', 'ac3', '-f', 'mpegts', '-mpegts_m2ts_mode', '1', str(hevc)], check=True)
    hevc.with_suffix('.m2ts.gz').write_bytes(gzip.compress(hevc.read_bytes(),mtime=0))

if __name__=='__main__':
    main()
