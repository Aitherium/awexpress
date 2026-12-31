"""Turn an existing Discord asset folder (``manifest.json`` with ``stickers`` / ``emoji`` /
``sounds`` lists, optionally nested under one key such as ``owner``) into an expression
pack, in place: the masters stay where they are and ``expressions.json`` is written beside
them."""
from __future__ import annotations

import json
from pathlib import Path

from .manifest import MANIFEST, SCHEMA, PackError, slug, validate

KIND_OF = {"stickers": "sticker", "emoji": "emoji", "sounds": "sound", "captions": "caption"}
# Discord sticker tags are emoji NAMES; the unicode form is what other targets want.
TAG_EMOJI = {"sparkles": "✨", "fire": "\U0001f525", "rocket": "\U0001f680",
             "eyes": "\U0001f440", "salute": "\U0001fae1", "check": "✅"}


def _lists(data: dict) -> list[tuple[str, list]]:
    found = [(k, v) for k, v in data.items() if k in KIND_OF and isinstance(v, list)]
    for value in data.values():
        if isinstance(value, dict):
            found += [(k, v) for k, v in value.items() if k in KIND_OF and isinstance(v, list)]
    return found


def _display(data: dict) -> dict[str, str]:
    roster = data.get("roster") or []
    return {str(r.get("id")): str(r.get("display") or r.get("id"))
            for r in roster if isinstance(r, dict)}


def convert(data: dict, root: Path, pack_id: str, name: str = "",
            license: str = "", attribution: str = "") -> dict:
    names = _display(data)
    items, seen = [], set()
    for key, entries in _lists(data):
        kind = KIND_OF[key]
        for raw in entries:
            if not isinstance(raw, dict) or not raw.get("file"):
                continue
            label = str(raw.get("name") or Path(raw["file"]).stem)
            caption = str(raw.get("caption") or raw.get("text") or "")
            agent = str(raw.get("agent") or "")
            who = names.get(agent, agent.title() if agent else "")
            iid = slug(f"{agent}-{caption}" if agent and caption else label)
            if iid in seen:
                iid = slug(f"{iid}-{Path(raw['file']).stem}")
            if iid in seen:
                base_iid = iid[:58]
                n_dup = 2
                while f"{base_iid}-{n_dup}" in seen:
                    n_dup += 1
                iid = f"{base_iid}-{n_dup}"
            seen.add(iid)
            tag = str(raw.get("tag") or "")
            emoji = str(raw.get("emoji") or TAG_EMOJI.get(tag, ""))
            words = [w for w in slug(caption).split("-") if len(w) > 2]
            tags = [t for t in dict.fromkeys([agent, *words, str(raw.get("gag") or ""), tag])
                    if t]
            if kind == "sound":
                alt = f"{who or 'A voice'} says “{caption}”" if caption else ""
            elif caption:
                alt = f"{who or 'A character'} sticker with the caption “{caption}”"
            else:
                alt = f"{who or label} {kind}"
            item = {"id": iid, "kind": kind, "file": raw["file"], "name": label,
                    "alt": alt, "tags": tags}
            if caption:
                item["caption"] = caption
            if emoji:
                item["emoji"] = emoji
            if raw.get("public_ok") is False:
                item["public"] = False
            items.append(item)
    doc = {"schema": SCHEMA, "kind": "expressions", "id": pack_id,
           "name": name or pack_id, "version": "0.1.0", "license": license,
           "attribution": attribution, "post_background": "#ffffff", "items": items}
    problems = validate(doc, root)
    if problems:
        raise PackError(f"{root}: " + "; ".join(problems[:20]))
    return doc


def import_dir(src: Path, pack_id: str = "", name: str = "", license: str = "",
               attribution: str = "", force: bool = False) -> Path:
    mpath = src / "manifest.json"
    if not mpath.is_file():
        raise PackError(f"no manifest.json in {src}")
    out = src / MANIFEST
    if out.exists() and not force:
        raise PackError(f"{out} exists (use --force)")
    data = json.loads(mpath.read_text(encoding="utf-8"))
    doc = convert(data, src, pack_id or slug(src.name), name, license, attribution)
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out
