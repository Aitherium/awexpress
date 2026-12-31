"""Find a compiled expression and put it on the clipboard.

Every ``awexpress build`` records where it wrote (``$AWEXPRESS_HOME/builds.json``, default
``~/.aither/awexpress``); ``pick`` searches those builds. The awdesk picker, the phone
share sheet and ``awsh`` all read this same index, so there is one answer to "which file".
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

_NOWIN = 0x08000000 if os.name == "nt" else 0
# what to hand over first for each target when an item compiled to several files
PREFER = {"x": ("gif", "png"), "linkedin": ("gif", "png"), "discord": ("png", "mp3", "ogg"),
          "telegram": ("webp", "webm"), "slack": ("png", "gif")}


def home() -> Path:
    return Path(os.environ.get("AWEXPRESS_HOME") or Path.home() / ".aither" / "awexpress")


def _index_path() -> Path:
    return home() / "builds.json"


def record(pack_id: str, pack_root: Path, out: Path) -> None:
    path = _index_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        builds = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        builds = {}
    builds[pack_id] = {"root": str(pack_root), "out": str(out)}
    path.write_text(json.dumps(builds, indent=2) + "\n", encoding="utf-8")


def builds() -> dict:
    try:
        return json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def entries(target: str | None = None) -> list[dict]:
    """Every compiled file across recorded builds, joined to its manifest item."""
    out = []
    raw_builds = builds()
    if not isinstance(raw_builds, dict):
        return out
    for pack_id, b in raw_builds.items():
        if not isinstance(b, dict) or not b.get("out") or not b.get("root"):
            continue
        report_path = Path(b["out"]) / "report.json"
        mpath = Path(b["root"]) / "expressions.json"
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items = {i["id"]: i for i in manifest.get("items", [])}
        for row in report.get("rows", []):
            if not row.get("file") or row.get("ok") is False:
                continue
            if target and row["target"] != target:
                continue
            item = items.get(row["item"], {})
            out.append({"pack": pack_id, "target": row["target"], "kind": row["kind"],
                        "item": row["item"], "file": row["file"],
                        "name": item.get("name", ""), "caption": item.get("caption", ""),
                        "alt": item.get("alt", ""), "tags": item.get("tags", [])})
    return out


def score(entry: dict, words: list[str]) -> int:
    hay = " ".join([entry["item"], entry["name"], entry["caption"], entry["alt"],
                    " ".join(entry["tags"])]).lower()
    total = 0
    for w in words:
        if w in entry["caption"].lower() or w in entry["name"].lower():
            total += 3
        elif w in hay:
            total += 1
        else:
            return 0
    return total


def search(query: str, target: str = "x", limit: int = 10) -> list[dict]:
    words = [w for w in query.lower().split() if w]
    found = [e for e in entries(target) if not words or score(e, words)]
    prefer = PREFER.get(target, ())

    def rank(e: dict) -> tuple:
        ext = Path(e["file"]).suffix.lstrip(".")
        return (-score(e, words) if words else 0,
                prefer.index(ext) if ext in prefer else len(prefer), e["item"])
    found.sort(key=rank)
    # one row per item: its preferred file
    seen, out = set(), []
    for e in found:
        key = (e["pack"], e["item"])
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out[:limit]


def copy(path: Path | None = None, text: str | None = None) -> str:
    """Put an image, a file or text on the clipboard. Returns how, or raises."""
    if os.name == "nt":
        exe = shutil.which("powershell") or shutil.which("pwsh")
        if not exe:
            raise RuntimeError("no powershell to reach the clipboard")
        env = dict(os.environ)
        if text is not None:
            env["AWX_TEXT"] = text
            script = "Set-Clipboard -Value $env:AWX_TEXT"
            how = "text"
        elif path is not None and path.suffix.lower() in (".png", ".jpg", ".jpeg"):
            env["AWX_FILE"] = str(path)
            script = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
                      "$i=[System.Drawing.Image]::FromFile($env:AWX_FILE); "
                      "[System.Windows.Forms.Clipboard]::SetImage($i)")
            how = "image"
        else:
            env["AWX_FILE"] = str(path)
            script = "Set-Clipboard -Path $env:AWX_FILE"
            how = "file"
        r = subprocess.run([exe, "-NoProfile", "-STA", "-Command", script], env=env,
                           capture_output=True, timeout=30, creationflags=_NOWIN)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "replace")[-300:])
        return how
    data = text.encode("utf-8") if text is not None else None
    for argv in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["pbcopy"]):
        if shutil.which(argv[0]):
            if data is None and argv[0] != "pbcopy":
                mime = "image/png" if path and path.suffix == ".png" else "text/uri-list"
                payload = path.read_bytes() if mime == "image/png" else \
                    path.resolve().as_uri().encode()
                extra = ["--type", mime] if argv[0] == "wl-copy" else ["-t", mime]
                subprocess.run(argv + extra, input=payload, check=True, timeout=30)
                return "image" if mime == "image/png" else "file"
            subprocess.run(argv, input=data if data is not None else str(path).encode(),
                           check=True, timeout=30)
            return "text" if data is not None else "path"
    raise RuntimeError("no clipboard tool (wl-copy, xclip or pbcopy) on PATH")
