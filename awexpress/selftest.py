"""``awexpress --self-test``: build a synthetic pack for every target and prove both that
good masters land inside every limit AND that the judge still fails an over-limit file."""
from __future__ import annotations

import math
import os
import random
import struct
import tempfile
import wave
from pathlib import Path

from PIL import Image, ImageDraw

from . import compilers, media
from .manifest import Pack, PackError, load, validate


def _noise_frames(size: int, n: int, seed: int) -> list[Image.Image]:
    rnd = random.Random(seed)
    mask = Image.new("L", (size, size), 0)
    margin = int(round(size * (0.5 - 1.0 / 2.2)))
    ImageDraw.Draw(mask).ellipse((margin, margin, size - margin, size - margin), fill=255)
    blank = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    small = max(1, size // 4)
    frames = []
    for _ in range(n):
        rgb = Image.frombytes("RGB", (small, small), rnd.randbytes(small * small * 3))
        im = rgb.resize((size, size), Image.NEAREST).convert("RGBA")
        frames.append(Image.composite(im, blank, mask))
    return frames


def make_fixture(root: Path, with_sound: bool = True) -> Path:
    """A small pack: a still sticker, a heavy animated sticker, an emoji, a private item,
    and (optionally) a 7-second sound that must be trimmed to Discord's cap."""
    (root / "m").mkdir(parents=True, exist_ok=True)
    still = Image.new("RGBA", (600, 400), (0, 0, 0, 0))
    d = ImageDraw.Draw(still)
    d.rounded_rectangle((10, 10, 590, 390), 40, fill=(150, 230, 200, 255))
    d.text((200, 180), "CITATION NEEDED", fill=(255, 255, 255, 255))
    still.save(root / "m" / "still.png")
    frames = _noise_frames(360, 12, 7)
    frames[0].save(root / "m" / "anim.png", save_all=True, append_images=frames[1:],
                   duration=100, loop=0)
    Image.new("RGBA", (256, 256), (56, 189, 248, 255)).save(root / "m" / "emoji.png")
    still.save(root / "m" / "private.png")
    items = [
        {"id": "citation-needed", "kind": "sticker", "file": "m/still.png",
         "name": "CITATION NEEDED", "caption": "CITATION NEEDED", "emoji": "\U0001f4da",
         "tags": ["citation", "source"]},
        {"id": "trust-me", "kind": "sticker", "file": "m/anim.png",
         "name": "TRUST ME, I'M AN AGENT", "caption": "TRUST ME, I'M AN AGENT",
         "tags": ["trust", "agent"]},
        {"id": "ship-it", "kind": "emoji", "file": "m/emoji.png", "name": "ship it"},
        {"id": "secret", "kind": "caption", "file": "m/private.png", "public": False},
    ]
    if with_sound:
        with wave.open(str(root / "m" / "long.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 8)))
                                   for i in range(22050 * 7)))
        items.append({"id": "long-clip", "kind": "sound", "file": "m/long.wav",
                      "name": "long clip", "caption": "a seven second clip"})
    import json
    (root / "expressions.json").write_text(json.dumps({
        "schema": "awexpress/1", "kind": "expressions", "id": "selftest",
        "name": "self-test", "version": "0.0.1", "items": items}), encoding="utf-8")
    return root


def run() -> tuple[int, list[str]]:
    lines: list[str] = []
    failures = 0

    def check(cond: bool, what: str) -> None:
        nonlocal failures
        lines.append(("ok   " if cond else "FAIL ") + what)
        failures += 0 if cond else 1

    saved = os.environ.get("AWEXPRESS_HOME")
    try:
        return _run(check, lines, lambda: failures)
    finally:
        if saved is None:
            os.environ.pop("AWEXPRESS_HOME", None)
        else:
            os.environ["AWEXPRESS_HOME"] = saved


def _run(check, lines: list[str], failures) -> tuple[int, list[str]]:
    with tempfile.TemporaryDirectory(prefix="awexpress-selftest-") as tmp:
        os.environ["AWEXPRESS_HOME"] = str(Path(tmp) / "home")
        root = make_fixture(Path(tmp) / "pack", with_sound=bool(media.ffprobe()))
        pack: Pack = load(root)
        report = compilers.build(pack, ["all"], Path(tmp) / "out")
        rows = report["rows"]
        check(report["over"] == 0, f"every compiled file inside its limit ({report['files']} "
              f"files, {report['over']} over)")
        check(not any(r["item"] == "secret" for r in rows), "public:false item never compiled")
        for target in ("discord", "telegram", "slack", "linkedin", "x"):
            check(any(r["target"] == target and r["ok"] for r in rows), f"{target} produced")
        anim = [r for r in rows if r["target"] == "discord" and r["item"] == "trust-me"]
        check(bool(anim) and anim[0]["measured"].get("frames", 0) > 1,
              "animated sticker stays animated on discord")
        check(bool(anim) and anim[0]["measured"]["bytes"] <= 512 * 1024,
              "heavy APNG brought under 512 KiB")
        sound = [r for r in rows if r["item"] == "long-clip" and r["target"] == "discord"]
        if media.ffprobe():
            check(bool(sound) and sound[0]["ok"] and sound[0]["measured"]["seconds"] <= 5.2,
                  "7 s sound trimmed under Discord's 5.2 s")
        else:
            lines.append("skip sound: ffprobe not on PATH (sounds report 'not judged')")
        # the judge must still fail
        bad = compilers._judge({"width": 320, "height": 320, "bytes": 600_000, "seconds": 6.0,
                                "frames": 99}, (320, 320), 512 * 1024, 5.0, 50)
        check(bad.count(";") == 2, "judge fails an over-size, over-long, over-frame file")
        check(bool(compilers._judge({"width": 300, "height": 320, "bytes": 1}, (320, 320), 9)),
              "judge fails wrong dimensions")
        check(bool(validate({"schema": "x", "id": "Bad Id", "items": []}, root)),
              "validator rejects a bad manifest")
        try:
            (root / "expressions.json").write_text('{"schema": "awexpress/1", "id": "x", '
                                                   '"items": [{"id": "a", "kind": "sticker", '
                                                   '"file": "../escape.png"}]}',
                                                   encoding="utf-8")
            load(root)
            check(False, "a path escaping the pack is refused")
        except PackError:
            check(True, "a path escaping the pack is refused")
    return (1 if failures() else 0), lines
