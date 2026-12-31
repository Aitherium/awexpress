"""The expression pack: one ``expressions.json`` over a directory of master files.

    {
      "schema": "awexpress/1",
      "kind": "expressions",
      "id": "aither-crew",
      "name": "Aither crew",
      "version": "0.1.0",
      "license": "CC-BY-4.0",
      "attribution": "Aitherium",
      "post_background": "#ffffff",
      "items": [
        {"id": "vera-citation-needed", "kind": "sticker", "file": "stickers/vera_1.png",
         "name": "CITATION NEEDED", "caption": "CITATION NEEDED",
         "alt": "Vera holds up a sign reading CITATION NEEDED", "emoji": "📚",
         "tags": ["vera", "citation", "source"], "public": true}
      ]
    }

``kind`` is one of sticker, emoji, caption (a caption card -- an image whose words are the
point) or sound. Paths are relative to the manifest. ``public: false`` items are never
compiled unless the caller asks for them.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = "awexpress/1"
MANIFEST = "expressions.json"
KINDS = ("sticker", "emoji", "caption", "sound")
IMAGE_SUFFIXES = (".png", ".apng", ".gif", ".webp", ".jpg", ".jpeg")
SOUND_SUFFIXES = (".mp3", ".ogg", ".wav", ".m4a", ".flac")
_ID = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,63}$")


class PackError(ValueError):
    """A manifest that cannot be compiled."""


@dataclass
class Item:
    id: str
    kind: str
    file: str
    name: str = ""
    caption: str = ""
    alt: str = ""
    emoji: str = ""
    tags: list[str] = field(default_factory=list)
    public: bool = True
    source: Path | None = None   # resolved master path

    @property
    def label(self) -> str:
        return self.name or self.caption or self.id

    @property
    def alt_text(self) -> str:
        """Alt text for a post: the declared one, else built from the caption and name."""
        if self.alt:
            return self.alt
        if self.caption and self.name and self.caption.lower() not in self.name.lower():
            return f"{self.name}: a sticker reading “{self.caption}”"
        if self.caption:
            return f"A sticker reading “{self.caption}”"
        return f"{self.label} ({self.kind})"

    def to_dict(self) -> dict:
        d = {"id": self.id, "kind": self.kind, "file": self.file}
        for key in ("name", "caption", "alt", "emoji"):
            if getattr(self, key):
                d[key] = getattr(self, key)
        if self.tags:
            d["tags"] = list(self.tags)
        if not self.public:
            d["public"] = False
        return d


@dataclass
class Pack:
    id: str
    name: str
    version: str
    root: Path
    items: list[Item]
    license: str = ""
    attribution: str = ""
    post_background: str = "#ffffff"

    def to_dict(self) -> dict:
        return {"schema": SCHEMA, "kind": "expressions", "id": self.id, "name": self.name,
                "version": self.version, "license": self.license,
                "attribution": self.attribution, "post_background": self.post_background,
                "items": [i.to_dict() for i in self.items]}

    def save(self, path: Path | None = None) -> Path:
        path = path or self.root / MANIFEST
        path.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
        return path

    def selected(self, include_private: bool = False) -> list[Item]:
        return [i for i in self.items if include_private or i.public]


def slug(raw: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(raw).lower()).strip("-")
    return (s or "item")[:64]


def manifest_path(path: str | Path) -> Path:
    p = Path(path).expanduser().resolve()
    return p / MANIFEST if p.is_dir() else p


def load(path: str | Path) -> Pack:
    """Read and validate a pack; raise PackError with EVERY problem, not the first."""
    mpath = manifest_path(path)
    if not mpath.is_file():
        raise PackError(f"no {MANIFEST} at {mpath}")
    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PackError(f"{mpath}: unreadable manifest: {exc}") from exc
    problems = validate(data, mpath.parent)
    if problems:
        raise PackError(f"{mpath}: " + "; ".join(problems))
    root = mpath.parent
    items = []
    for raw in data["items"]:
        item = Item(id=raw["id"], kind=raw["kind"], file=raw["file"],
                    name=str(raw.get("name") or ""), caption=str(raw.get("caption") or ""),
                    alt=str(raw.get("alt") or ""), emoji=str(raw.get("emoji") or ""),
                    tags=[str(t) for t in raw.get("tags") or []],
                    public=bool(raw.get("public", True)))
        item.source = (root / item.file).resolve()
        items.append(item)
    return Pack(id=data["id"], name=str(data.get("name") or data["id"]),
                version=str(data.get("version") or "0.0.0"), root=root, items=items,
                license=str(data.get("license") or ""),
                attribution=str(data.get("attribution") or ""),
                post_background=str(data.get("post_background") or "#ffffff"))


def validate(data: object, root: Path) -> list[str]:
    """Every problem with a manifest, as one line each (empty = valid)."""
    if not isinstance(data, dict):
        return ["manifest is not a JSON object"]
    out: list[str] = []
    if data.get("schema") != SCHEMA:
        out.append(f"schema must be {SCHEMA!r}, got {data.get('schema')!r}")
    if data.get("kind", "expressions") != "expressions":
        out.append(f"kind must be 'expressions', got {data.get('kind')!r}")
    if not _ID.match(str(data.get("id") or "")):
        out.append(f"id {data.get('id')!r} must match {_ID.pattern}")
    bg = str(data.get("post_background") or "#ffffff")
    if not re.match(r"^#[0-9a-fA-F]{6}$", bg):
        out.append(f"post_background {bg!r} must be #rrggbb")
    items = data.get("items")
    if not isinstance(items, list) or not items:
        out.append("items must be a non-empty list")
        return out
    seen: set[str] = set()
    for n, raw in enumerate(items):
        where = f"items[{n}]"
        if not isinstance(raw, dict):
            out.append(f"{where} is not an object")
            continue
        iid = str(raw.get("id") or "")
        where = f"items[{n}] {iid!r}"
        if not _ID.match(iid):
            out.append(f"{where}: id must match {_ID.pattern}")
        if iid in seen:
            out.append(f"{where}: duplicate id")
        seen.add(iid)
        kind = raw.get("kind")
        if kind not in KINDS:
            out.append(f"{where}: kind must be one of {', '.join(KINDS)}")
            continue
        rel = str(raw.get("file") or "")
        if not rel:
            out.append(f"{where}: file is required")
            continue
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            out.append(f"{where}: file must be relative to the pack and inside it")
            continue
        src = root / rel
        try:
            resolved_src = src.resolve()
            resolved_root = root.resolve()
            if not resolved_src.is_relative_to(resolved_root):
                out.append(f"{where}: file must be relative to the pack and inside it")
                continue
        except OSError:
            out.append(f"{where}: file path cannot be resolved")
            continue
        if not src.is_file():
            out.append(f"{where}: master {rel} does not exist")
        suffixes = SOUND_SUFFIXES if kind == "sound" else IMAGE_SUFFIXES
        if src.suffix.lower() not in suffixes:
            out.append(f"{where}: {kind} master must be one of {', '.join(suffixes)}")
        tags = raw.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            out.append(f"{where}: tags must be a list of strings")
    return out
