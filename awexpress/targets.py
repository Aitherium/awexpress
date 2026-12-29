"""Per-target limits, each with the page it was read from.

Every number here was read from the platform's own documentation on 2026-11-15,
except where ``verified`` is False: those come from third-party spec guides (the
platform publishes no number) and are treated as a conservative ceiling, never as
a promise. Change a number only together with its ``source``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

KIB = 1024


@dataclass(frozen=True)
class Slot:
    """One kind of file a target accepts."""

    target: str
    kind: str                    # sticker | emoji | sound | post | thumb
    size: tuple[int, int]        # canvas (w, h); (0, 0) for sounds
    max_bytes: int
    formats: tuple[str, ...]     # output formats, first = preferred for stills
    animated_format: str = ""    # output format for animated masters ("" = first frame only)
    max_seconds: float = 0.0     # 0 = no published cap
    max_frames: int = 0          # 0 = no published cap
    max_fps: int = 0
    source: str = ""
    verified: bool = True
    notes: str = ""
    name_rule: str = ""          # regex the target name must match (after normalising)
    name_len: tuple[int, int] = (1, 64)
    extra: dict = field(default_factory=dict)


DISCORD_STICKER_DOC = "https://docs.discord.com/developers/resources/sticker"
DISCORD_EMOJI_DOC = "https://docs.discord.com/developers/resources/emoji"
DISCORD_SOUND_DOC = "https://docs.discord.com/developers/resources/soundboard"
TELEGRAM_DOC = "https://core.telegram.org/stickers"
TELEGRAM_THUMB_DOC = "https://core.telegram.org/bots/api/methods/setstickersetthumbnail.md"
TELEGRAM_INPUT_DOC = "https://core.telegram.org/bots/api/types/inputsticker.md"
SLACK_DOC = "https://slack.com/help/articles/206870177"
SLACK_API_DOC = "https://docs.slack.dev/reference/methods/admin.emoji.add"
X_DOC = "https://docs.x.com/x-api/media/quickstart/best-practices"

SLOTS: dict[tuple[str, str], Slot] = {}


def _add(slot: Slot) -> None:
    SLOTS[(slot.target, slot.kind)] = slot


# Discord: "must be a PNG, APNG, GIF, or Lottie JSON file, max 512 KiB" ... "constrained
# to 5 seconds in length for animated stickers, and 320 x 320 pixels"; name 2-30,
# description empty or 2-100, tags max 200.
_add(Slot("discord", "sticker", (320, 320), 512 * KIB, ("png",), "apng", max_seconds=5.0,
          source=DISCORD_STICKER_DOC, name_len=(2, 30),
          extra={"description_len": (2, 100), "tags_max": 200}))
# "Emojis and animated emojis have a maximum file size of 256 KiB"; "the 128x128 emoji image".
_add(Slot("discord", "emoji", (128, 128), 256 * KIB, ("png",), "gif",
          source=DISCORD_EMOJI_DOC, name_rule=r"^[A-Za-z0-9_]+$", name_len=(2, 32),
          notes="name rule (2-32, [A-Za-z0-9_]) is the client's; the API page states none"))
# "max file size of 512kb and a max duration of 5.2 seconds"; "the mp3 or ogg sound data".
_add(Slot("discord", "sound", (0, 0), 512 * 1000, ("mp3", "ogg"), max_seconds=5.2,
          source=DISCORD_SOUND_DOC, name_len=(2, 32),
          notes="'512kb' is not said to be KiB; the smaller reading (512,000 B) is used"))

# Telegram: static "one side must be exactly 512 pixels" PNG/WEBP; video WEBM VP9, "should
# not exceed 256 KB", "must not exceed 3 seconds", "up to 30 FPS", "no audio stream".
_add(Slot("telegram", "sticker", (512, 512), 512 * KIB, ("webp",), "webm", max_seconds=3.0,
          max_fps=30, source=TELEGRAM_DOC,
          notes="static: no published byte cap, 512 KiB used as a ceiling; "
                "video (webm): 256 KB, 3 s, 30 fps, no audio",
          extra={"video_max_bytes": 256 * 1000, "emoji_list": (1, 20), "keywords_chars": 64}))
# custom emoji "must be exactly 100x100 pixels"; same formats as stickers.
_add(Slot("telegram", "emoji", (100, 100), 512 * KIB, ("webp",), "webm", max_seconds=3.0,
          max_fps=30, source=TELEGRAM_DOC,
          extra={"video_max_bytes": 256 * 1000}))
# set thumbnail: WEBP/PNG "up to 128 kilobytes", "exactly 100px"; WEBM up to 32 kilobytes.
_add(Slot("telegram", "thumb", (100, 100), 128 * 1000, ("webp",), source=TELEGRAM_THUMB_DOC))

# Slack: "JPG, PNG, or GIF"; "Square images under 128KB ... work best"; "GIFs can include
# up to 50 frames"; names "lower-case letters only".
_add(Slot("slack", "emoji", (128, 128), 128 * 1000, ("png",), "gif", max_frames=50,
          source=SLACK_DOC, name_rule=r"^[a-z0-9_\-]+$", name_len=(1, 100),
          notes="Slack calls 128 KB a recommendation; it is enforced here as a hard cap"))

# Post-ready (LinkedIn, X): neither has a custom sticker system, so the target is the
# owner's composer -- a square post image plus alt text. X: images <= 5 MB, GIF <= 15 MB,
# GIF <= 1280x1080 and <= 350 frames (official best-practices page).
_add(Slot("x", "post", (1080, 1080), 5 * 1000 * 1000, ("png",), "gif", max_frames=350,
          source=X_DOC, extra={"gif_max_bytes": 15 * 1000 * 1000, "gif_size": (720, 720),
                               "alt_max": 1000},
          notes="alt text 1000 chars is from third-party docs (bundle.social, Emplifi)"))
# LinkedIn publishes no image spec page we could read; 1080x1080 square, 5 MB and 300-char
# alt text come from third-party spec guides (Sendible, PostNitro) -- conservative ceiling.
_add(Slot("linkedin", "post", (1080, 1080), 5 * 1000 * 1000, ("png",), "gif", max_frames=350,
          source="https://www.sendible.com/insights/linkedin-post-size", verified=False,
          extra={"gif_max_bytes": 5 * 1000 * 1000, "gif_size": (720, 720), "alt_max": 300}))

TARGETS = ("discord", "telegram", "slack", "post")
# "post" fans out to the composer targets
POST_TARGETS = ("linkedin", "x")


def slot(target: str, kind: str) -> Slot | None:
    return SLOTS.get((target, kind))


def table() -> list[dict]:
    """Every slot as a plain dict (``awexpress targets``)."""
    out = []
    for s in SLOTS.values():
        out.append({"target": s.target, "kind": s.kind, "size": list(s.size),
                    "max_bytes": s.max_bytes, "formats": list(s.formats),
                    "animated": s.animated_format or None, "max_seconds": s.max_seconds or None,
                    "max_frames": s.max_frames or None, "verified": s.verified,
                    "source": s.source, "notes": s.notes})
    return out
