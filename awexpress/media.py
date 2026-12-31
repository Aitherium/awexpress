"""Frames in, bytes out: load a master, fit it to a canvas, encode it under a byte cap.

Pillow does every image; ffmpeg is used only for Telegram video stickers (WEBM/VP9) and
sound clips, and its absence is reported, never papered over.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageSequence

_NOWIN = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


@dataclass
class Clip:
    frames: list[Image.Image]
    durations: list[int]          # ms per frame

    @property
    def animated(self) -> bool:
        return len(self.frames) > 1

    @property
    def seconds(self) -> float:
        return sum(self.durations) / 1000.0


def load(path: Path) -> Clip:
    with Image.open(path) as im:
        frames, durations = [], []
        for frame in ImageSequence.Iterator(im):
            frames.append(frame.convert("RGBA"))
            durations.append(int(frame.info.get("duration") or im.info.get("duration") or 100))
    if not frames:
        raise ValueError(f"{path}: no frames")
    return Clip(frames, [max(d, 20) for d in durations])


def hex_rgb(value: str) -> tuple[int, int, int]:
    v = value.lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if len(v) != 6:
        raise ValueError(f"invalid hex color: {value!r}")
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def fit(frame: Image.Image, size: tuple[int, int], background: str | None = None,
        margin: float = 0.0) -> Image.Image:
    """``frame`` contained (aspect kept) and centred on a ``size`` canvas."""
    w, h = size
    inner_w, inner_h = int(w * (1 - 2 * margin)), int(h * (1 - 2 * margin))
    scale = min(inner_w / frame.width, inner_h / frame.height)
    nw, nh = max(1, round(frame.width * scale)), max(1, round(frame.height * scale))
    resized = frame.resize((nw, nh), Image.LANCZOS)
    fill = (*hex_rgb(background), 255) if background else (0, 0, 0, 0)
    canvas = Image.new("RGBA", size, fill)
    canvas.alpha_composite(resized, ((w - nw) // 2, (h - nh) // 2))
    return canvas


def trim(clip: Clip, max_seconds: float = 0.0, max_frames: int = 0) -> Clip:
    """Keep the leading frames that fit the duration and frame caps."""
    frames, durations, total = [], [], 0
    for f, d in zip(clip.frames, clip.durations):
        if max_frames and len(frames) >= max_frames:
            break
        if max_seconds and frames and (total + d) / 1000.0 > max_seconds:
            break
        frames.append(f)
        durations.append(d)
        total += d
    return Clip(frames, durations)


def decimate(clip: Clip) -> Clip:
    """Every other frame, each held twice as long: same loop length, half the frames."""
    if len(clip.frames) < 3:
        return clip
    frames = clip.frames[::2]
    durations = [sum(clip.durations[i:i + 2]) for i in range(0, len(clip.durations), 2)]
    return Clip(frames, durations)


def _quant(frame: Image.Image, colors: int) -> Image.Image:
    return frame.quantize(colors=colors, method=Image.Quantize.FASTOCTREE)


def encode(clip: Clip, fmt: str, colors: int = 0, quality: int = 90) -> bytes:
    buf = io.BytesIO()
    frames = clip.frames
    if fmt in ("png", "apng"):
        if colors:
            frames = [_quant(f, colors) for f in frames]
        if fmt == "apng" and len(frames) > 1:
            frames[0].save(buf, format="PNG", save_all=True, append_images=frames[1:],
                           duration=clip.durations, loop=0, compress_level=6)
        else:
            frames[0].save(buf, format="PNG", optimize=True)
    elif fmt == "gif":
        frames[0].save(buf, format="GIF", save_all=len(frames) > 1, append_images=frames[1:],
                       duration=clip.durations, loop=0, disposal=2, optimize=True)
    elif fmt == "webp":
        frames[0].save(buf, format="WEBP", quality=quality, method=6,
                       lossless=quality >= 100)
    else:
        raise ValueError(f"unknown format {fmt}")
    return buf.getvalue()


def encode_under(clip: Clip, fmt: str, max_bytes: int) -> tuple[bytes, Clip, str]:
    """Smallest-loss encoding under ``max_bytes``: full colour, then fewer colours, then
    fewer frames. Returns (bytes, the clip actually encoded, what was given up); the bytes
    may still be over the cap -- the caller measures and reports, it never assumes."""
    attempts: list[tuple[str, int, int]] = []   # (note, colors, quality)
    if fmt == "webp":
        attempts = [("lossless", 0, 100)] + [(f"quality {q}", 0, q) for q in (90, 80, 70, 55)]
    elif fmt == "gif":
        attempts = [("", 0, 0)]
    else:
        attempts = [("", 0, 0)] + [(f"{c} colours", c, 0) for c in (256, 128, 64)]
    current, given = clip, ""
    best: bytes = b""
    for _round in range(4):
        for note, colors, quality in attempts:
            data = encode(current, fmt, colors=colors, quality=quality or 90)
            if not best or len(data) < len(best):
                best = data
            if len(data) <= max_bytes:
                return data, current, ", ".join(x for x in (given, note) if x)
        if len(current.frames) < 3:
            break
        current = decimate(current)
        given = f"{len(current.frames)} frames (from {len(clip.frames)})"
    return best, current, given or "could not fit"


def measure(data: bytes) -> dict:
    with Image.open(io.BytesIO(data)) as im:
        n = getattr(im, "n_frames", 1)
        total = 0
        if n > 1:
            for frame in ImageSequence.Iterator(im):
                total += int(frame.info.get("duration") or 0)
        return {"width": im.width, "height": im.height, "frames": n, "bytes": len(data),
                "format": (im.format or "").lower(), "seconds": round(total / 1000.0, 3)}


# ---- ffmpeg ---------------------------------------------------------------------------

def ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def ffprobe() -> str | None:
    return shutil.which("ffprobe")


def _run(argv: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, timeout=timeout, creationflags=_NOWIN)


def probe(path: Path) -> dict:
    """Duration, codec and stream kinds of an audio/video file, via ffprobe."""
    exe = ffprobe()
    if not exe:
        raise RuntimeError("ffprobe not found on PATH")
    fields = "format=duration:stream=codec_type,codec_name,width,height"
    r = _run([exe, "-v", "error", "-show_entries", fields, "-of", "json", str(path)], timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path.name}: {r.stderr[-300:]!r}")
    data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    streams = data.get("streams") or []
    return {"seconds": round(float((data.get("format") or {}).get("duration") or 0), 3),
            "codecs": [s.get("codec_name") for s in streams],
            "kinds": [s.get("codec_type") for s in streams],
            "width": next((s.get("width") for s in streams if s.get("width")), None),
            "height": next((s.get("height") for s in streams if s.get("height")), None)}


def webm(clip: Clip, out: Path, max_bytes: int, fps: int = 30) -> str:
    """Encode ``clip`` as a silent VP9 WEBM with alpha, stepping the bitrate down until it
    fits ``max_bytes``. Returns what was given up."""
    if not clip.frames:
        raise ValueError("clip has no frames")
    exe = ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg not found on PATH")
    with tempfile.TemporaryDirectory(prefix="awexpress-") as tmp:
        concat = Path(tmp) / "frames.txt"
        lines = []
        for n, (frame, dur) in enumerate(zip(clip.frames, clip.durations)):
            name = f"f{n:04d}.png"
            frame.save(Path(tmp) / name)
            lines.append(f"file '{name}'\nduration {dur / 1000.0:.3f}")
        # the concat demuxer ignores the LAST entry's duration unless the file is listed
        # once more after it (ffmpeg concat docs); without this the last frame is lost
        lines.append(f"file 'f{len(clip.frames) - 1:04d}.png'")
        concat.write_text("\n".join(lines) + "\n", encoding="utf-8")
        for kbps in (400, 250, 150, 90, 50):
            r = _run([exe, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
                      "-r", str(fps), "-c:v", "libvpx-vp9", "-deadline", "good", "-cpu-used", "4",
                      "-pix_fmt", "yuva420p", "-b:v", f"{kbps}k", "-an",
                      "-t", f"{clip.seconds:.3f}", str(out)])
            if r.returncode != 0:
                raise RuntimeError(f"ffmpeg webm failed: {r.stderr[-300:]!r}")
            if out.stat().st_size <= max_bytes:
                return f"{kbps} kbps"
    return "could not fit"


def sound(src: Path, out: Path, max_seconds: float, max_bytes: int) -> str:
    """Copy a clip that already fits; otherwise trim/transcode it (mp3) until it does."""
    info = probe(src)
    if (src.suffix.lower() == out.suffix.lower() and info["seconds"] <= max_seconds
            and src.stat().st_size <= max_bytes):
        shutil.copyfile(src, out)
        return ""
    exe = ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg not found on PATH")
    codec = ["-c:a", "libvorbis"] if out.suffix.lower() == ".ogg" else ["-c:a", "libmp3lame"]
    given = f"trimmed to {max_seconds}s" if info["seconds"] > max_seconds else "transcoded"
    for kbps in (128, 96, 64, 48):
        r = _run([exe, "-y", "-v", "error", "-i", str(src), "-t", f"{max_seconds:.2f}", "-vn",
                  *codec, "-b:a", f"{kbps}k", str(out)])
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg sound failed: {r.stderr[-300:]!r}")
        if out.stat().st_size <= max_bytes:
            return f"{given}, {kbps} kbps"
    return "could not fit"
