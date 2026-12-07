"""Convert a local video you own or have permission to convert to browser-compatible MP4."""
import argparse
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    src, out = args.source.resolve(), args.output.resolve()
    if not src.is_file():
        parser.error('Source must be an existing local file.')
    if out.suffix.lower() != '.mp4' or src == out or out.exists():
        parser.error('Choose a new .mp4 output path.')
    subprocess.run(['ffmpeg', '-nostdin', '-n', '-protocol_whitelist', 'file', '-i', str(src),
                    '-map', '0:v:0', '-map', '0:a:0?', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                    '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2', '-preset', 'fast', '-crf', '22',
                    '-c:a', 'aac', '-ac', '2', '-movflags', '+faststart', str(out)], check=True)


if __name__ == '__main__':
    main()
