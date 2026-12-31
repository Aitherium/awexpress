import json
from pathlib import Path

import pytest
from awexpress import cli, compilers, media, picker
from awexpress.importer import convert
from awexpress.manifest import PackError, load
from awexpress.selftest import make_fixture, run
from awexpress.targets import slot
from PIL import Image


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AWEXPRESS_HOME", str(tmp_path / "home"))
    return tmp_path


def test_self_test_passes():
    code, lines = run()
    assert code == 0, "\n".join(lines)


def test_expand_targets():
    assert compilers.expand(["post"]) == ["linkedin", "x"]
    assert compilers.expand(["all"]) == ["discord", "telegram", "slack", "linkedin", "x"]
    with pytest.raises(ValueError):
        compilers.expand(["myspace"])


def test_names_follow_each_target_rule():
    from awexpress.manifest import Item
    item = Item(id="trust-me", kind="sticker", file="x.png", name="TRUST ME, I'M AN AGENT")
    assert compilers.name_for(item, slot("discord", "emoji")) == "TRUST_ME_I_M_AN_AGENT"
    assert compilers.name_for(item, slot("slack", "emoji")) == "trust-me"
    assert len(compilers.name_for(item, slot("discord", "sticker"))) <= 30


def test_build_writes_upload_manifests_and_alt_text(home):
    root = make_fixture(home / "pack", with_sound=False)
    report = compilers.build(load(root), ["discord", "post"], home / "out")
    assert report["over"] == 0
    x = json.loads((home / "out" / "x" / "x.json").read_text(encoding="utf-8"))
    alts = {i["id"]: i["alt"] for i in x["items"]}
    assert "CITATION NEEDED" in alts["citation-needed"]
    linkedin = json.loads((home / "out" / "linkedin" / "linkedin.json").read_text("utf-8"))
    assert all(len(i["alt"]) <= 300 for i in linkedin["items"])
    discord = json.loads((home / "out" / "discord" / "discord.json").read_text("utf-8"))
    sticker = next(i for i in discord["items"] if i["id"] == "citation-needed")
    assert 2 <= len(sticker["name"]) <= 30 and len(sticker["tags"]) <= 200
    # an animated master yields a GIF and a still for the composer
    files = sorted(p.name for p in (home / "out" / "x" / "post").iterdir())
    assert "trust-me.gif" in files and "trust-me.png" in files


def test_oversize_is_reported_not_hidden(home, monkeypatch):
    root = make_fixture(home / "pack", with_sound=False)
    from awexpress import targets
    tiny = targets.Slot("slack", "emoji", (128, 128), 50, ("png",), "gif", max_frames=50)
    monkeypatch.setitem(targets.SLOTS, ("slack", "emoji"), tiny)
    monkeypatch.setattr(compilers, "slot", targets.slot)
    report = compilers.build(load(root), ["slack"], home / "out")
    assert report["over"] >= 1
    assert cli.main(["build", str(root), "--target", "slack", "--out",
                     str(home / "out2")]) == 1


def test_import_legacy_discord_manifest(tmp_path):
    (tmp_path / "stickers").mkdir()
    Image.new("RGBA", (320, 320), (1, 2, 3, 255)).save(tmp_path / "stickers" / "vera_1.png")
    Image.new("RGBA", (320, 320), (1, 2, 3, 255)).save(tmp_path / "stickers" / "sloth_1.png")
    legacy = {"roster": [{"id": "vera", "display": "Vera"}],
              "stickers": [{"agent": "vera", "name": "Vera: CITATION NEEDED",
                            "caption": "CITATION NEEDED", "tag": "sparkles",
                            "file": "stickers/vera_1.png", "public_ok": True},
                           {"agent": "sloth", "name": "TRUST ME", "caption": "TRUST ME",
                            "file": "stickers/sloth_1.png", "public_ok": False}]}
    doc = convert(legacy, tmp_path, "crew")
    vera, sloth = doc["items"]
    assert vera["id"] == "vera-citation-needed" and vera["emoji"] == "✨"
    assert "Vera" in vera["alt"] and "CITATION NEEDED" in vera["alt"]
    assert sloth["public"] is False


def test_manifest_errors_are_all_reported(tmp_path):
    (tmp_path / "expressions.json").write_text(json.dumps({
        "schema": "awexpress/1", "id": "p", "items": [
            {"id": "a", "kind": "sticker", "file": "missing.png"},
            {"id": "a", "kind": "hologram", "file": "x.png"}]}), encoding="utf-8")
    with pytest.raises(PackError) as err:
        load(tmp_path)
    assert "does not exist" in str(err.value) and "duplicate" in str(err.value)


def test_pick_finds_the_caption_and_prints(home, capsys):
    root = make_fixture(home / "pack", with_sound=False)
    assert cli.main(["build", str(root), "--target", "post", "--out",
                     str(home / "out")]) == 0
    hits = picker.search("citation", target="x")
    assert hits and hits[0]["item"] == "citation-needed"
    assert Path(hits[0]["file"]).is_file()
    assert cli.main(["pick", "citation", "--print"]) == 0
    assert "citation-needed" in capsys.readouterr().out
    assert cli.main(["pick", "nothing-like-this", "--print"]) == 1


def test_pick_works_after_a_relative_build(home, monkeypatch):
    make_fixture(home / "pack", with_sound=False)
    monkeypatch.chdir(home)
    assert cli.main(["build", "pack", "--target", "post", "--out", "out"]) == 0
    monkeypatch.chdir(home.parent)
    hits = picker.search("citation", target="x")
    assert hits and Path(hits[0]["file"]).is_absolute() and Path(hits[0]["file"]).is_file()


@pytest.mark.skipif(not media.ffprobe(), reason="needs ffmpeg/ffprobe on PATH")
def test_webm_keeps_every_frame_and_the_full_length(tmp_path):
    frames = [Image.new("RGBA", (64, 64), (i * 20, 0, 0, 255)) for i in range(10)]
    clip = media.Clip(frames, [100] * 10)
    out = tmp_path / "a.webm"
    media.webm(clip, out, 256_000, fps=30)
    info = media.probe(out)
    assert abs(info["seconds"] - 1.0) < 0.07, info
    assert "audio" not in info["kinds"]


def test_a_failed_item_gets_no_upload_entry(home, monkeypatch):
    root = make_fixture(home / "pack", with_sound=False)

    def boom(*_a, **_k):
        raise ValueError("bad master")
    monkeypatch.setattr(compilers, "_image", boom)
    report = compilers.build(load(root), ["discord"], home / "out")
    assert report["over"] >= 1
    discord = json.loads((home / "out" / "discord" / "discord.json").read_text("utf-8")) \
        if (home / "out" / "discord" / "discord.json").exists() else {"items": []}
    assert all(i["file"] for i in discord["items"])


def test_install_from_a_directory_builds_every_target(home):
    root = make_fixture(home / "src", with_sound=False)
    assert cli.main(["install", str(root)]) == 0
    dest = home / "home" / "packs" / "selftest"
    assert (dest / "expressions.json").is_file()
    for target in ("discord", "telegram", "slack", "linkedin", "x"):
        assert (dest / "dist" / target / f"{target}.json").is_file()
    assert cli.main(["install", str(root)]) == 1          # already installed


def test_symlink_escaping_pack_is_refused(tmp_path):
    outside = tmp_path / "secret.png"
    Image.new("RGBA", (32, 32), (255, 0, 0, 255)).save(outside)
    pack = tmp_path / "pack"
    pack.mkdir()
    link = pack / "escape.png"
    link.symlink_to(outside)
    (pack / "expressions.json").write_text(json.dumps({
        "schema": "awexpress/1", "id": "sym", "items": [
            {"id": "a", "kind": "sticker", "file": "escape.png"}
        ]
    }), encoding="utf-8")
    with pytest.raises(PackError, match="inside it"):
        load(pack)


def test_pick_all_and_corrupt_builds_and_duplicate_import_ids(home, capsys):
    pack = home / "light"
    (pack / "m").mkdir(parents=True)
    Image.new("RGBA", (128, 128), (10, 20, 30, 255)).save(pack / "m" / "a.png")
    Image.new("RGBA", (128, 128), (40, 50, 60, 255)).save(pack / "m" / "b.png")
    (pack / "expressions.json").write_text(json.dumps({
        "schema": "awexpress/1", "id": "light", "items": [
            {"id": "alpha-a", "kind": "sticker", "file": "m/a.png", "caption": "alpha one"},
            {"id": "alpha-b", "kind": "sticker", "file": "m/b.png", "caption": "alpha two"},
        ]
    }), encoding="utf-8")
    assert cli.main(["build", str(pack), "--target", "x", "--out", str(home / "out")]) == 0
    capsys.readouterr()
    # --all without --limit must print JSON matches instead of trying to copy to clipboard
    assert cli.main(["pick", "alpha", "--all"]) == 0
    hits = json.loads(capsys.readouterr().out)
    assert len(hits) == 2

    # Corrupt builds.json entries are skipped cleanly
    builds_path = picker.home() / "builds.json"
    builds_path.write_text(json.dumps({"bad": "not-a-dict", "missing": {}}), encoding="utf-8")
    assert picker.entries("x") == []

    # Multi-way duplicate caption + file stem produces unique IDs
    d1, d2 = home / "dup" / "a", home / "dup" / "b"
    d1.mkdir(parents=True)
    d2.mkdir(parents=True)
    for p in (d1 / "same.png", d2 / "same.png", home / "dup" / "same.png"):
        Image.new("RGBA", (64, 64), (1, 2, 3, 255)).save(p)
    doc = convert({
        "stickers": [
            {"caption": "SHIP IT", "file": "same.png"},
            {"caption": "SHIP IT", "file": "a/same.png"},
            {"caption": "SHIP IT", "file": "b/same.png"},
        ]
    }, home / "dup", "dups")
    ids = [i["id"] for i in doc["items"]]
    assert len(ids) == len(set(ids)) == 3

    assert media.hex_rgb("#fff") == (255, 255, 255)
    with pytest.raises(ValueError):
        media.hex_rgb("#12345")

