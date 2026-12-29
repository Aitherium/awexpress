# awexpress — Aither World Expressions

One expression pack of stickers, emoji, caption cards and short sounds, compiled for
every app that has its own rules.

A sticker made for Discord (320 px APNG under 512 KiB) is the wrong size, format and
weight for Telegram (512 px WEBP or a 3-second VP9 WEBM), for Slack (under 128 KB, up to
50 frames), and for a LinkedIn or X post, where there is no sticker system at all and the
right thing is a post-ready image with alt text. awexpress keeps ONE source pack and
compiles a bundle per target, measuring every file it writes against that target's
published limit.

awexpress never draws anything. Masters come from wherever you make them; awexpress
packages and compiles.

## Install

```bash
pip install -e .            # Pillow is the only dependency
```

ffmpeg/ffprobe on `PATH` are used for Telegram video stickers and sound clips. Without
them animated Telegram stickers compile as stills (and say so) and sounds are reported
`not judged`, never passed.

## A pack

`expressions.json` beside the master files:

```json
{
  "schema": "awexpress/1",
  "kind": "expressions",
  "id": "my-pack",
  "name": "My pack",
  "version": "0.1.0",
  "license": "CC-BY-4.0",
  "attribution": "Me",
  "items": [
    {"id": "citation-needed", "kind": "sticker", "file": "stickers/vera_1.png",
     "caption": "CITATION NEEDED", "alt": "Vera holds up a sign: CITATION NEEDED",
     "emoji": "📚", "tags": ["citation", "source"]}
  ]
}
```

`kind` is `sticker`, `emoji`, `caption` or `sound`. Items marked `"public": false` are
never compiled unless you pass `--include-private`.

Already have a folder of Discord assets with a `manifest.json` (`stickers` / `emoji` /
`sounds` lists)? `awexpress import <dir>` writes the pack in place.

## Commands

```bash
awexpress validate ./my-pack
awexpress build ./my-pack --target all            # discord, telegram, slack, linkedin, x
awexpress build ./my-pack --target post           # just the composer images
awexpress pick citation                           # best match for X -> clipboard
awexpress pick citation --target linkedin --alt   # copy its alt text instead
awexpress install https://github.com/org/repo#packs/my-pack
awexpress targets                                 # every limit and where it came from
awexpress --self-test
```

`build` writes `<out>/<target>/<kind>/<item>.<ext>`, a `<target>.json` upload manifest
in each target's own field names (Discord sticker name/description/tags, Telegram
`emoji_list`/`keywords`/`sticker_format`, alt text for posts) and `report.json` with
every file measured. Exit 1 if any file is over its limit, 2 if something could not be
judged.

## Limits used

| target | file | limit | source |
|---|---|---|---|
| Discord | sticker | 320x320 PNG/APNG/GIF, 512 KiB, 5 s | Discord developer docs, sticker resource |
| Discord | emoji | 128x128, 256 KiB | Discord developer docs, emoji resource |
| Discord | soundboard | mp3/ogg, 512 kb, 5.2 s | Discord developer docs, soundboard resource |
| Telegram | sticker | 512 px side, PNG/WEBP; video WEBM VP9 256 KB, 3 s, 30 fps, no audio | core.telegram.org/stickers |
| Telegram | custom emoji | 100x100 | core.telegram.org/stickers |
| Telegram | set thumbnail | 100x100 WEBP/PNG, 128 KB | Bot API setStickerSetThumbnail |
| Slack | emoji | under 128 KB, GIF up to 50 frames, lower-case names | Slack help + admin.emoji.add |
| X | post image | 5 MB; GIF 15 MB, up to 1280x1080, 350 frames | docs.x.com media best practices |
| LinkedIn | post image | 1080x1080, 5 MB, alt 300 chars | third-party spec guides (marked unverified) |

LinkedIn publishes no image spec page; those numbers are treated as a conservative
ceiling and are flagged `verified: false` in `awexpress targets`.

## Licence

Apache-2.0.
