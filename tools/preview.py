#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run a script of inputs through slq2d and write the frames as PNG files, or the sound as a WAV file.

They are computed by the functions of src/replay.slq whose names start with film
and sounds, on the assets in generated/; this only spells the script out and packs
the bytes.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
from typing import Sequence
import wave
import zlib

ROOT = Path(__file__).resolve().parents[1]


def parse_keys(text: str) -> list[int]:
    """``1*35,17*10,0``: input words, each optionally repeated; ``@FILE`` has them from a file."""
    if text.startswith("@"):
        text = Path(text[1:]).read_text()
    keys = []
    for part in filter(None, text.split(",")):
        match = re.fullmatch(r"(\d+)(?:\*(\d+))?", part.strip())
        if not match:
            raise ValueError(f"cannot read the input {part!r}")
        keys += [int(match[1])] * int(match[2] or 1)
    return keys


def png(width: int, height: int, channels: int, pixels: bytes, scale: int = 1) -> bytes:
    if len(pixels) != width * height * channels:
        raise ValueError(f"{len(pixels)} bytes do not make a {width}x{height} frame")

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = []
    for row in range(height):
        line = pixels[row * width * channels:(row + 1) * width * channels]
        wide = b"".join(line[x:x + channels] * scale for x in range(0, len(line), channels))
        rows += [b"\0" + wide] * scale
    header = struct.pack(">IIBBBBB", width * scale, height * scale, 8, 2 if channels == 3 else 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def evaluate(project: Path, slq2d: str, expression: str) -> list[list[int]]:
    """The arrays in the array that an expression of src/replay.slq gives."""
    with tempfile.TemporaryDirectory() as directory:
        binary = Path(directory) / "film"
        built = subprocess.run(
            [slq2d, f"--exe={binary}", f"--run={expression}", "src/replay.slq"], cwd=project, text=True, capture_output=True,
        )
        if built.returncode:
            raise RuntimeError(f"slq2d failed:\n{built.stderr}{built.stdout}")
        ran = subprocess.run([binary], text=True, capture_output=True)
    if ran.returncode:
        raise RuntimeError(f"the replay failed:\n{ran.stderr}")
    return [[int(value) for value in each.split(",")] for each in re.findall(r"\[([-\d,]+)\]", ran.stdout)]


def words(keys: Sequence[int]) -> str:
    return f"[{','.join(map(str, keys))}]:!uint[16][]"


def film(
    project: Path, slq2d: str, keys: Sequence[int], every: int, width: int, height: int, shading: bool, color: bool, title: bool = False,
) -> list[bytes]:
    flags = ",".join(str(flag).lower() for flag in (shading, color))
    start = "filmProgram" if title else "filmReplay"
    return [bytes(each) for each in evaluate(project, slq2d, f"{start}[{width},{height},{flags}]({words(keys)},{every})")]


def record(path: Path, project: Path, slq2d: str, keys: Sequence[int], title: bool, rate: int, music: bool) -> None:
    """Write what is heard: 16 bits, two sides."""
    start = "soundsOfProgram" if title else "soundsOfReplay"
    track = evaluate(project, slq2d, f"{start}[{rate // 35},{str(music).lower()}]({words(keys)})")
    with wave.open(str(path), "wb") as file:
        file.setnchannels(2)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(b"".join(struct.pack(f"<{len(each)}h", *each) for each in track))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, default=ROOT / "test-output" / "preview.png")
    parser.add_argument("--size", default="320x200", help="frame size in pixels (default: 320x200)")
    parser.add_argument("--scale", type=int, default=2, help="enlarge each pixel this many times")
    parser.add_argument("--keys", type=parse_keys, default=[0], help="input words, such as 1*35,17*10, or @FILE")
    parser.add_argument("--every", type=int, default=0, help="keep the frame after every so many steps (default: the last)")
    parser.add_argument("--title", action="store_true", help="start with the title instead of the first level")
    parser.add_argument("--sound", type=Path, help="write what is heard to this WAV file instead of the frames")
    parser.add_argument("--rate", type=int, choices=(11025, 22050, 44100), default=44100, help="samples a second of that (default: 44100)")
    parser.add_argument("--no-music", action="store_true", help="only the sounds")
    parser.add_argument("--unshaded", action="store_true", help="without light diminishing")
    parser.add_argument("--gray", action="store_true", help="one luminance byte per pixel")
    parser.add_argument("--project", type=Path, default=ROOT, help="directory that holds src/ and generated/")
    parser.add_argument("--slq2d", default=os.environ.get("SLQ2D") or str(ROOT / "slq2d/build/slq2d"))
    args = parser.parse_args(argv)
    width, height = map(int, args.size.split("x"))
    # A relative path to slq2d is relative to where this was called.
    slq2d = str(Path(args.slq2d).resolve()) if "/" in args.slq2d else args.slq2d
    if args.sound:
        args.sound.parent.mkdir(parents=True, exist_ok=True)
        record(args.sound, args.project, slq2d, args.keys, args.title, args.rate, not args.no_music)
        print(args.sound)
        return 0
    every = args.every or len(args.keys)
    frames = film(args.project, slq2d, args.keys, every, width, height, not args.unshaded, not args.gray, args.title)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for number, frame in enumerate(frames, 1):
        path = args.output if len(frames) == 1 else args.output.with_stem(f"{args.output.stem}-{number * every:05}")
        path.write_bytes(png(width, height, 1 if args.gray else 3, frame, args.scale))
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
