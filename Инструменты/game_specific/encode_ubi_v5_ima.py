#!/usr/bin/env python3
"""Encode PCM16 WAV audio as Ubisoft V5 mono/stereo IMA-ADPCM."""
from __future__ import annotations

import argparse
import os
import struct
import wave
from pathlib import Path

STEP = [7,8,9,10,11,12,13,14,16,17,19,21,23,25,28,31,34,37,41,45,50,55,60,66,73,80,88,97,107,118,130,143,157,173,190,209,230,253,279,307,337,371,408,449,494,544,598,658,724,796,876,963,1060,1166,1282,1411,1552,1707,1878,2066,2272,2499,2749,3024,3327,3660,4026,4428,4871,5358,5894,6484,7132,7845,8630,9493,10442,11487,12635,13899,15289,16818,18500,20350,22385,24623,27086,29794,32767]
INDEX = [-1,-1,-1,-1,2,4,6,8,-1,-1,-1,-1,2,4,6,8]


def clamp(value: int) -> int:
    return max(-32768, min(32767, int(value)))


def resample(samples: list[int], in_rate: int, out_rate: int) -> list[int]:
    if in_rate == out_rate:
        return samples
    if not samples:
        return []
    count = round(len(samples) * out_rate / in_rate)
    result = []
    for j in range(count):
        pos = j * in_rate / out_rate
        i = int(pos)
        frac = pos - i
        a = samples[min(i, len(samples) - 1)]
        b = samples[min(i + 1, len(samples) - 1)]
        result.append(clamp(round(a + (b - a) * frac)))
    return result


def fit_frames(samples: list[int], frame_count: int) -> list[int]:
    """Linearly time-scale a channel to exactly frame_count samples.

    This changes playback duration at the target sample rate. It is used only
    to fit a pre-existing fixed-length V5 slot; it does not claim pitch-
    preserving time stretching or perceptual quality.
    """
    if frame_count < 11 or len(samples) < 2:
        raise ValueError("need at least 11 target frames and 2 source samples")
    if len(samples) == frame_count:
        return samples
    result = []
    scale = (len(samples) - 1) / (frame_count - 1)
    for j in range(frame_count):
        pos = j * scale
        i = int(pos)
        frac = pos - i
        a = samples[min(i, len(samples) - 1)]
        b = samples[min(i + 1, len(samples) - 1)]
        result.append(clamp(round(a + (b - a) * frac)))
    return result


def read_pcm(path: Path, target_rate: int, target_channels: int,
             target_frames: int | None = None) -> list[list[int]]:
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        rate = wav.getframerate()
        width = wav.getsampwidth()
        frame_count = wav.getnframes()
        if width != 2 or channels not in (1, 2):
            raise ValueError(f"need PCM16 mono/stereo WAV; got width={width}, channels={channels}")
        raw = wav.readframes(frame_count)
    values = list(struct.unpack("<" + "h" * (len(raw) // 2), raw))
    planes = [values[i::channels] for i in range(channels)]
    planes = [resample(plane, rate, target_rate) for plane in planes]
    if target_channels == 1 and channels == 2:
        planes = [[(a + b) // 2 for a, b in zip(planes[0], planes[1])]]
    elif target_channels == 2 and channels == 1:
        planes = [planes[0][:], planes[0][:]]
    elif target_channels != channels:
        raise ValueError(f"unsupported channel conversion: {channels} to {target_channels}")
    if target_frames is not None:
        planes = [fit_frames(plane, target_frames) for plane in planes]
    return planes


def code_sample(target: int, predictor: int, index: int) -> tuple[int, int, int]:
    step = STEP[index]
    best_code = 0
    best_pred = predictor
    best_error = 1 << 62
    for code in range(16):
        magnitude = code & 7
        diff = ((2 * magnitude + 1) * step) >> 3
        candidate = clamp(predictor + (-diff if code & 8 else diff))
        error = (target - candidate) ** 2
        if error < best_error:
            best_code, best_pred, best_error = code, candidate, error
    next_index = max(0, min(88, index + INDEX[best_code]))
    return best_code, best_pred, next_index


def encode(samples: list[list[int]], extra_frames: int = 10) -> bytes:
    channels = len(samples)
    if channels not in (1, 2) or not samples or len({len(x) for x in samples}) != 1:
        raise ValueError("invalid channel data")
    frame_count = len(samples[0])
    if frame_count < extra_frames + 1:
        raise ValueError("audio too short")

    # V5 header: 28-byte control block followed by ten uncompressed frames.
    header = bytearray(28)
    header[0] = 5
    header[12] = 1 if channels == 2 else 0
    struct.pack_into("<H", header, 14, extra_frames)
    priming = [samples[c][:extra_frames] for c in range(channels)]
    predictors = [priming[c][-1] for c in range(channels)]
    struct.pack_into("<h", header, 16, predictors[0])
    header[18] = 0
    if channels == 2:
        struct.pack_into("<h", header, 20, predictors[1])
        header[22] = 0

    output = bytearray(header)
    for i in range(extra_frames):
        for c in range(channels):
            output.extend(struct.pack("<h", priming[c][i]))
    indices = [0] * channels
    nibbles = []
    for i in range(extra_frames, frame_count):
        for c in range(channels):
            code, predictors[c], indices[c] = code_sample(samples[c][i], predictors[c], indices[c])
            nibbles.append(code)
    if channels == 1:
        for i in range(0, len(nibbles), 2):
            hi = nibbles[i]
            lo = nibbles[i + 1] if i + 1 < len(nibbles) else 0
            output.append((hi << 4) | lo)
    else:
        for i in range(0, len(nibbles), 2):
            output.append((nibbles[i] << 4) | nibbles[i + 1])
    return bytes(output)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rate", type=int, default=48000)
    parser.add_argument("--channels", type=int, choices=(1, 2), default=1)
    parser.add_argument("--target-frames", type=int,
                        help="time-scale to an exact V5 decoded frame count")
    args = parser.parse_args()
    if os.path.normcase(str(args.input.resolve())) == os.path.normcase(str(args.output.resolve())):
        raise SystemExit("refusing to overwrite the input WAV")
    samples = read_pcm(args.input, args.rate, args.channels, args.target_frames)
    encoded = encode(samples)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(encoded)
    print(f"wrote {args.output}: channels={args.channels} rate={args.rate} "
          f"frames={len(samples[0])} bytes={len(encoded)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
