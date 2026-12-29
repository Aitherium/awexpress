"""Compile one pack into per-target bundles, measuring every file it writes.

    <out>/<target>/<kind>/<item>.<ext>     the files
    <out>/<target>/<target>.json           what to upload, with the target's own fields
    <out>/report.json                      every file, measured, against its limit

A file that does not fit its limit is written anyway (so you can look at it) and reported
``ok: false``; ``build`` exits 1 when any file is over. Nothing is ever uploaded.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import media
from .manifest import Item, Pack
from .targets import POST_TARGETS, TARGETS, Slot, slot


@dataclass
class Row:
    target: str
    item: str
    kind: str
    file: str = ""
    ok: bool | None = None          # None = not applicable / not judged
    measured: dict = field(default_factory=dict)
    limit: dict = field(default_factory=dict)
    note: str = ""
    reason: str = ""


# which slot an item kind lands in, per target (absent = the target has no such thing)
ROUTES: dict[str, dict[str, str]] = {
    "discord": {"sticker": "sticker", "caption": "sticker", "emoji": "emoji", "sound": "sound"},
    "telegram": {"sticker": "sticker", "caption": "sticker", "emoji": "emoji"},
    "slack": {"sticker": "emoji", "caption": "emoji", "emoji": "emoji"},
    "linkedin": {"sticker": "post", "caption": "post", "emoji": "post"},
    "x": {"sticker": "post", "caption": "post", "emoji": "post"},
}


def expand(targets: list[str]) -> list[str]:
    out: list[str] = []
    for t in targets:
        if t == "all":
            names = [x for x in TARGETS if x != "post"] + list(POST_TARGETS)
        elif t == "post":
            names = list(POST_TARGETS)
        elif t in ROUTES:
            names = [t]
        else:
            raise ValueError(f"unknown target {t!r}; one of {', '.join(TARGETS)}, all")
        out.extend(n for n in names if n not in out)
    return out


def _limit(s: Slot) -> dict:
    d = {"size": list(s.size), "max_bytes": s.max_bytes, "source": s.source}
    if s.max_seconds:
        d["max_seconds"] = s.max_seconds
    if s.max_frames:
        d["max_frames"] = s.max_frames
    if not s.verified:
        d["verified"] = False
    return d


def _judge(m: dict, size: tuple[int, int], max_bytes: int, max_seconds: float = 0.0,
           max_frames: int = 0) -> str:
    """Empty string when ``m`` fits, else every reason it does not."""
    why = []
    if size != (0, 0) and (m.get("width"), m.get("height")) != size:
        why.append(f"{m.get('width')}x{m.get('height')} is not {size[0]}x{size[1]}")
    if m["bytes"] > max_bytes:
        why.append(f"{m['bytes']} B over {max_bytes} B")
    if max_seconds and m.get("seconds", 0) > max_seconds + 1e-6:
        why.append(f"{m['seconds']} s over {max_seconds} s")
    if max_frames and m.get("frames", 1) > max_frames:
        why.append(f"{m['frames']} frames over {max_frames}")
    return "; ".join(why)


def name_for(item: Item, s: Slot) -> str:
    raw = item.name or item.caption or item.id
    if s.name_rule:
        lower = s.target == "slack"
        base = (item.id if lower else re.sub(r"[^A-Za-z0-9]+", "_", raw).strip("_"))
        base = re.sub(r"[^a-z0-9_\-]+" if lower else r"[^A-Za-z0-9_]+", "_",
                      base.lower() if lower else base)
        name = base or item.id.replace("-", "_")
    else:
        name = " ".join(raw.split())
    lo, hi = s.name_len
    name = name[:hi]
    if len(name) < lo:
        name = (name + "_" * lo)[:lo]
    return name


def _image(item: Item, s: Slot, out_dir: Path, background: str | None,
           row: Row) -> media.Clip | None:
    clip = media.load(item.source)
    margin = 0.06 if s.kind == "post" else 0.0
    size = s.size
    animated = clip.animated and bool(s.animated_format)
    if s.kind == "post" and animated:
        size = tuple(s.extra.get("gif_size", s.size))
    fitted = media.Clip([media.fit(f, size, background, margin) for f in clip.frames],
                        clip.durations)
    if not animated:
        fitted = media.Clip(fitted.frames[:1], fitted.durations[:1])
    fitted = media.trim(fitted, s.max_seconds, s.max_frames)
    row.limit = _limit(s)
    out_dir.mkdir(parents=True, exist_ok=True)
    if animated and s.animated_format == "webm":
        if not media.ffmpeg():
            fitted = media.Clip(fitted.frames[:1], fitted.durations[:1])
            row.note = "animated master compiled as a still: ffmpeg not on PATH"
        else:
            vmax = int(s.extra.get("video_max_bytes", s.max_bytes))
            path = out_dir / f"{item.id}.webm"
            row.note = media.webm(fitted, path, vmax, fps=s.max_fps or 30)
            info = media.probe(path)
            row.file = str(path)
            row.measured = {"bytes": path.stat().st_size, "seconds": info["seconds"],
                            "width": info["width"], "height": info["height"],
                            "format": "webm",
                            "audio": "audio" in info["kinds"]}
            row.limit = {**row.limit, "max_bytes": vmax}
            why = _judge(row.measured, size, vmax, s.max_seconds)
            if row.measured["audio"]:
                why = "; ".join(x for x in (why, "has an audio stream") if x)
            row.ok, row.reason = not why, why
            return fitted
    fmt = s.animated_format if (animated and len(fitted.frames) > 1) else s.formats[0]
    cap = s.max_bytes
    if s.kind == "post" and fmt == "gif":
        cap = int(s.extra.get("gif_max_bytes", s.max_bytes))
    data, used, gave = media.encode_under(fitted, fmt, cap)
    ext = "png" if fmt == "apng" else fmt
    path = out_dir / f"{item.id}.{ext}"
    path.write_bytes(data)
    row.file = str(path)
    row.note = "; ".join(x for x in (row.note, gave) if x)
    row.measured = media.measure(data)
    row.limit = {**row.limit, "max_bytes": cap, "size": list(size)}
    why = _judge(row.measured, size, cap, s.max_seconds, s.max_frames)
    row.ok, row.reason = not why, why
    return used


def _sound(item: Item, s: Slot, out_dir: Path, row: Row) -> None:
    row.limit = _limit(s)
    if not media.ffprobe():
        row.ok, row.reason = None, "not judged: ffprobe not on PATH"
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = item.source.suffix.lower().lstrip(".")
    ext = ext if ext in s.formats else s.formats[0]
    path = out_dir / f"{item.id}.{ext}"
    row.note = media.sound(item.source, path, s.max_seconds, s.max_bytes)
    info = media.probe(path)
    row.file = str(path)
    row.measured = {"bytes": path.stat().st_size, "seconds": info["seconds"],
                    "format": ext}
    why = _judge(row.measured, (0, 0), s.max_bytes, s.max_seconds)
    row.ok, row.reason = not why, why


def _meta(target: str, item: Item, s: Slot, row: Row) -> dict:
    rel = Path(row.file).name if row.file else ""
    base = {"id": item.id, "kind": s.kind, "file": f"{s.kind}/{rel}" if rel else "",
            "name": name_for(item, s), "ok": row.ok}
    if target == "discord" and s.kind == "sticker":
        desc = " ".join((item.caption or item.name or "").split())[:100]
        base["description"] = desc if len(desc) >= 2 else ""
        base["tags"] = (item.emoji or ",".join(item.tags) or item.id)[:200]
    elif target == "discord" and s.kind == "sound":
        base["emoji_name"] = item.emoji or None
    elif target == "telegram":
        base["emoji_list"] = [item.emoji or "\U0001f642"]
        kw, total = [], 0
        for t in item.tags:
            if len(kw) >= 20 or total + len(t) > 64:
                break
            kw.append(t)
            total += len(t)
        base["keywords"] = kw
        base["sticker_format"] = "video" if rel.endswith(".webm") else "static"
    elif s.kind == "post":
        alt_max = int(s.extra.get("alt_max", 1000))
        base["alt"] = item.alt_text[:alt_max]
    return base


def build(pack: Pack, targets: list[str], out: Path, include_private: bool = False) -> dict:
    """Compile ``pack`` for ``targets`` into ``out``; returns the report."""
    rows: list[Row] = []
    metas: dict[str, list[dict]] = {}
    items = pack.selected(include_private)
    for target in expand(targets):
        tdir = out / target
        for item in items:
            kind = ROUTES[target].get(item.kind)
            row = Row(target=target, item=item.id, kind=kind or item.kind)
            if not kind:
                row.reason = f"{target} has no {item.kind}"
                rows.append(row)
                continue
            s = slot(target, kind)
            assert s is not None, (target, kind)
            try:
                if item.kind == "sound":
                    _sound(item, s, tdir / kind, row)
                else:
                    bg = pack.post_background if kind == "post" else None
                    _image(item, s, tdir / kind, bg, row)
                    if kind == "post" and row.file.endswith(".gif"):
                        # a still beside every animated post: some composers drop GIF motion
                        still = Row(target=target, item=item.id, kind="post")
                        _still(item, s, tdir / kind, pack.post_background, still)
                        rows.append(still)
            except (OSError, ValueError, RuntimeError) as exc:
                row.ok, row.reason = False, f"{type(exc).__name__}: {exc}"
            rows.append(row)
            if row.file:  # an item that raised has no file; the report says why
                metas.setdefault(target, []).append(_meta(target, item, s, row))
        if target == "telegram" and items:
            rows.append(_thumb(items, tdir))
    for target, entries in metas.items():
        doc = {"pack": pack.id, "name": pack.name, "version": pack.version,
               "license": pack.license, "attribution": pack.attribution,
               "target": target, "items": entries}
        (out / target).mkdir(parents=True, exist_ok=True)
        (out / target / f"{target}.json").write_text(
            json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report = {"pack": pack.id, "version": pack.version, "targets": expand(targets),
              "files": sum(1 for r in rows if r.file),
              "over": sum(1 for r in rows if r.ok is False),
              "unjudged": sum(1 for r in rows if r.reason.startswith("not judged")),
              "rows": [asdict(r) for r in rows]}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                     encoding="utf-8")
    return report


def _still(item: Item, s: Slot, out_dir: Path, background: str, row: Row) -> None:
    clip = media.load(item.source)
    frame = media.fit(clip.frames[0], s.size, background, 0.06)
    data = media.encode(media.Clip([frame], [100]), "png")
    path = out_dir / f"{item.id}.png"
    path.write_bytes(data)
    row.file, row.measured, row.limit = str(path), media.measure(data), _limit(s)
    why = _judge(row.measured, s.size, s.max_bytes)
    row.ok, row.reason = not why, why


def _thumb(items: list[Item], tdir: Path) -> Row:
    s = slot("telegram", "thumb")
    assert s is not None
    first = next((i for i in items if i.kind in ("sticker", "caption", "emoji")), None)
    row = Row(target="telegram", item=first.id if first else "", kind="thumb")
    if first is None:
        row.reason = "no image item for a set thumbnail"
        return row
    clip = media.load(first.source)
    still = media.Clip([media.fit(clip.frames[0], s.size)], [100])
    data, _used, gave = media.encode_under(still, "webp", s.max_bytes)
    (tdir / "thumb").mkdir(parents=True, exist_ok=True)
    path = tdir / "thumb" / "thumb.webp"
    path.write_bytes(data)
    row.file, row.note, row.measured, row.limit = str(path), gave, media.measure(data), \
        _limit(s)
    why = _judge(row.measured, s.size, s.max_bytes)
    row.ok, row.reason = not why, why
    return row
