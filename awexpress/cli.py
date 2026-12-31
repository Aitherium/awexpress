"""awexpress -- Aither World Expressions.

    awexpress validate <pack>
    awexpress build <pack> --target discord|telegram|slack|post|all [--out DIR]
    awexpress import <discord-asset-dir> [--id ID] [--name NAME]
    awexpress install <pack-dir | https://git-url[#subdir]>
    awexpress pick <query> [--target x|linkedin|discord|telegram|slack] [--alt] [--print]
    awexpress list [--target T]
    awexpress targets
    awexpress --self-test

Exit codes: 0 done, 1 a file is over its limit / nothing matched / invalid pack,
2 could not judge (missing tool, unreadable input).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__, compilers, picker
from .importer import import_dir
from .manifest import PackError, load
from .targets import table


def _out(pack_root: Path, out: str | None) -> Path:
    return Path(out).expanduser().resolve() if out else pack_root / "dist"


def cmd_validate(a) -> int:
    pack = load(a.pack)
    kinds: dict[str, int] = {}
    for i in pack.items:
        kinds[i.kind] = kinds.get(i.kind, 0) + 1
    print(f"{pack.id} {pack.version}: {len(pack.items)} items "
          + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items()))
          + f"; {sum(1 for i in pack.items if not i.public)} private")
    return 0


def cmd_build(a) -> int:
    pack = load(a.pack)
    out = _out(pack.root, a.out)
    report = compilers.build(pack, a.target, out, include_private=a.include_private)
    picker.record(pack.id, pack.root, out)
    by: dict[str, list[int]] = {}
    for r in report["rows"]:
        t = by.setdefault(r["target"], [0, 0, 0])
        if r["ok"] is True:
            t[0] += 1
        elif r["ok"] is False:
            t[1] += 1
        elif r["reason"].startswith("not judged"):
            t[2] += 1
    for target, (ok, over, unj) in by.items():
        print(f"{target:9} {ok:4} fit  {over:3} over  {unj:3} not judged")
    for r in report["rows"]:
        if r["ok"] is False:
            print(f"  OVER {r['target']}/{r['kind']}/{r['item']}: {r['reason']}")
    print(f"report: {out / 'report.json'}")
    if report["over"]:
        return 1
    return 2 if report["unjudged"] else 0


def cmd_import(a) -> int:
    path = import_dir(Path(a.src).expanduser(), pack_id=a.id, name=a.name, license=a.license,
                      attribution=a.attribution, force=a.force)
    pack = load(path)
    print(f"wrote {path}: {len(pack.items)} items")
    return 0


def cmd_install(a) -> int:
    dest_root = picker.home() / "packs"
    with tempfile.TemporaryDirectory(prefix="awexpress-install-") as tmp:
        src = a.src
        if src.startswith(("https://", "git@")):
            url, _, sub = src.partition("#")
            clone = Path(tmp) / "clone"
            r = subprocess.run(["git", "clone", "--depth", "1", "-q", url, str(clone)],
                               capture_output=True, timeout=180)
            if r.returncode != 0:
                print(f"could not clone {url}", file=sys.stderr)
                return 2
            path = clone / sub if sub else clone
            if sub:
                try:
                    if not path.resolve().is_relative_to(clone.resolve()):
                        print(f"invalid subdir escaping clone: {sub!r}", file=sys.stderr)
                        return 1
                except OSError:
                    return 1
        else:
            path = Path(src).expanduser()
        pack = load(path)
        dest = dest_root / pack.id
        if dest.exists():
            if not a.force:
                print(f"{pack.id} already installed at {dest} (use --force)", file=sys.stderr)
                return 1
            shutil.rmtree(dest)
        shutil.copytree(path, dest, ignore=shutil.ignore_patterns(".git", "dist"))
    pack = load(dest)
    report = compilers.build(pack, ["all"], dest / "dist")
    picker.record(pack.id, dest, dest / "dist")
    print(f"installed {pack.id} {pack.version} -> {dest} ({report['files']} files, "
          f"{report['over']} over)")
    if report["over"]:
        return 1
    return 2 if report["unjudged"] else 0


def cmd_pick(a) -> int:
    limit = max(a.limit, 100) if a.all and a.limit == 1 else a.limit
    hits = picker.search(" ".join(a.query), target=a.target, limit=limit)
    if not hits:
        print(f"nothing matches {' '.join(a.query)!r} for {a.target}", file=sys.stderr)
        return 1
    if a.print or a.all:
        print(json.dumps(hits, indent=2, ensure_ascii=False))
        return 0
    best = hits[0]
    how = picker.copy(text=best["alt"]) if a.alt else picker.copy(Path(best["file"]))
    print(f"copied {how}: {best['file']}")
    if best["alt"] and not a.alt:
        print(f"alt: {best['alt']}")
    return 0


def cmd_list(a) -> int:
    for e in picker.search("", target=a.target, limit=10_000):
        print(f"{e['pack']:20} {e['item']:36} {e['file']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # GENERATED doctor intercept (gen_aw_doctor.py) -- do not edit
    _dv = locals().get("argv")
    if (_dv if _dv is not None else __import__("sys").argv[1:])[:1] == ["doctor"]:
        from ._doctor import report
        return report()
    # GENERATED repo-state intercept (gen_aw_doctor.py) -- do not edit
    try:
        from awgit import state as _aw_state
    except Exception:
        _aw_state = None
    if _aw_state is not None:
        _sv = locals().get("argv")
        if _aw_state.cli_banner(_sv if _sv is not None else __import__("sys").argv[1:]):
            return 0
    p = argparse.ArgumentParser(prog="awexpress", description=__doc__.split("\n")[0])
    p.add_argument("--version", action="version", version=f"awexpress {__version__}")
    p.add_argument("--self-test", action="store_true", help="prove the compilers and judge")
    sub = p.add_subparsers(dest="cmd")
    v = sub.add_parser("validate")
    v.add_argument("pack")
    b = sub.add_parser("build")
    b.add_argument("pack")
    b.add_argument("--target", action="append", default=None,
                   help="discord, telegram, slack, post (linkedin + x) or all; repeatable")
    b.add_argument("--out")
    b.add_argument("--include-private", action="store_true")
    i = sub.add_parser("import")
    i.add_argument("src")
    i.add_argument("--id", default="")
    i.add_argument("--name", default="")
    i.add_argument("--license", default="")
    i.add_argument("--attribution", default="")
    i.add_argument("--force", action="store_true")
    n = sub.add_parser("install")
    n.add_argument("src")
    n.add_argument("--force", action="store_true")
    k = sub.add_parser("pick")
    k.add_argument("query", nargs="+")
    k.add_argument("--target", default="x")
    k.add_argument("--alt", action="store_true", help="copy the alt text, not the file")
    k.add_argument("--print", action="store_true", help="print matches, copy nothing")
    k.add_argument("--all", action="store_true")
    k.add_argument("--limit", type=int, default=1)
    ls = sub.add_parser("list")
    ls.add_argument("--target", default="x")
    sub.add_parser("targets")
    a = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if a.self_test:
        from .selftest import run
        code, lines = run()
        print("\n".join(lines))
        print("self-test " + ("PASSED" if code == 0 else "FAILED"))
        return code
    if a.cmd == "targets":
        print(json.dumps(table(), indent=2))
        return 0
    if a.cmd == "build" and not a.target:
        a.target = ["all"]
    handlers = {"validate": cmd_validate, "build": cmd_build, "import": cmd_import,
                "install": cmd_install, "pick": cmd_pick, "list": cmd_list}
    if a.cmd not in handlers:
        p.print_help()
        return 2
    try:
        return handlers[a.cmd](a)
    except PackError as exc:
        print(f"invalid pack: {exc}", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"could not judge: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
