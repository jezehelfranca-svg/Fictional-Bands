#!/usr/bin/env python3
"""Build the Fictional-Bands static showcase data (docs/data/catalog.js + playable.js).

Reads every root-level band profile (files containing a ``Fictional Band Name:``
line), optionally joins them with the Genre-Fusion-Lab automation ledger to find
bands that have Suno clips, and emits two deterministic JS data files:

* ``catalog.js``  -> ``window.FICTIONAL_BANDS_CATALOG``  (slim index of all bands)
* ``playable.js`` -> ``window.FICTIONAL_BANDS_PLAYABLE`` (full detail for playable bands)

Guarantees:
* Python 3.10+ standard library only.
* Output is byte-for-byte deterministic (no build timestamps).
* Export objects are built from explicit whitelists; ledger/billing fields are
  never copied.
* ``For Fans Of`` artist names are used only to build a denylist and are scrubbed
  from every exported text field (the band's own name is exempt).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

DEFAULT_LEDGER = Path(r"D:\Applications\Genre-Fusion-Lab\output\automation-ledger.jsonl")
DEFAULT_RELEASES_REL = Path("releases") / "suno_releases.json"

UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
SUNO_SONG_RE = re.compile(
    r"https://suno\.com/song/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?![0-9a-z-])",
    re.IGNORECASE,
)

# Single-word artist names that are also everyday words are never scrubbed.
GENERIC_SINGLE_WORDS = frozenset(
    "the and pop rock jazz folk soul funk punk dub ska emo rap band sun".split()
)
# A single-word name that appears in lowercase this often in the corpus text is
# treated as an ordinary word (e.g. "Sound", "Low", "Earth") and not scrubbed.
GENERIC_LOWERCASE_THRESHOLD = 3
# Gear / common phrases that double as artist names; they are not artist references here.
GEAR_NAMES = frozenset(
    {"les paul", "machinedrum", "cinematic orchestra", "the sound", "autonomic drum", "the ocean", "the body"}
)
JUNK_NAMES = frozenset({"etc", "others", "more", "and more", "various", "various artists"})

MAX_PROFILE_BYTES = 2_000_000
CATALOG_VIBE_MAX = 160
PLAYABLE_VIBE_MAX = 600
STYLE_PROMPT_MAX = 1500
INSTRUMENT_ITEM_MAX = 90
INSTRUMENT_ITEMS_MAX = 12

CLIP_KEYS = ("id", "take", "songUrl", "embedUrl", "bpm", "key", "duration_s")


def warn(msg: str) -> None:
    print(f"warning: {msg}", file=sys.stderr)


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #

_WS = re.compile(r"\s+")
_WORD = re.compile(r"\w+")


def collapse_ws(text: str) -> str:
    return _WS.sub(" ", text).strip()


def strip_wrappers(text: str) -> str:
    """Strip markdown emphasis, backticks and surrounding quotes."""
    t = text.strip()
    for _ in range(3):
        t = t.strip().strip("*_`").strip()
        if len(t) >= 2 and t[0] in "\"'“‘" and t[-1] in "\"'”’":
            t = t[1:-1]
    return collapse_ws(t)


def truncate_clean(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space >= limit * 0.6:
        cut = cut[:space]
    cut = cut.rstrip(" ,;:-–—.")
    return cut + "…"


def slugify(name: str) -> str:
    """ASCII, URL-safe slug: NFKD, drop accents, punctuation/symbols become hyphens."""
    out: list[str] = []
    for ch in unicodedata.normalize("NFKD", name):
        if ch.isascii():
            out.append(ch.lower())
        elif unicodedata.combining(ch):
            continue
        elif unicodedata.category(ch)[0] in "LN":
            continue  # non-Latin letters cannot be transliterated without dependencies
        else:
            out.append("-")  # typographic dashes, quotes, symbols
    slug = re.sub(r"[^a-z0-9]+", "-", "".join(out)).strip("-")
    return slug or "band"


_APOS = re.compile(r"['’‘ʼ]")
_DASH = re.compile(r"[\u2010-\u2015\u2212-]")


def norm_key(value: Any) -> str:
    """Normalize a join key (band name / fusion id)."""
    s = unicodedata.normalize("NFKC", str(value)).casefold()
    s = _APOS.sub("'", s)
    s = _DASH.sub("-", s)
    return collapse_ws(s)


# --------------------------------------------------------------------------- #
# Profile parsing
# --------------------------------------------------------------------------- #

_PRE = r"^[ \t>*#_•\-]*\**[ \t]*"


class Label:
    """Matches ``Label: value`` (inline) or a bare ``Label`` heading line."""

    def __init__(self, pattern: str):
        lab = f"(?:{pattern})"
        self.inline = re.compile(
            _PRE + lab + r"[ \t]*\**[ \t]*:[ \t]*\**[ \t]*(\S.*?)[ \t]*$", re.IGNORECASE
        )
        self.heading = re.compile(
            _PRE + lab + r"[ \t]*\**[ \t]*:?[ \t]*\**[ \t]*$", re.IGNORECASE
        )

    def find(self, lines: list[str]) -> tuple[str, list[str]] | None:
        """Return (inline_value, following_block_lines) for the first match."""
        for i, line in enumerate(lines):
            m = self.inline.match(line)
            if m:
                return m.group(1).strip().strip("*").strip(), []
            if self.heading.match(line):
                return "", following_block(lines, i)
        return None


def following_block(lines: list[str], i: int) -> list[str]:
    j = i + 1
    if j < len(lines) and not lines[j].strip():
        j += 1  # tolerate a single blank line after a heading
    block: list[str] = []
    while j < len(lines) and lines[j].strip():
        block.append(lines[j])
        j += 1
    return block


BAND_LABEL = Label(r"Fictional Band Name")
INGREDIENTS_LABEL = Label(r"Ingredients")
VIBE_LABEL = Label(r"(?:Descriptive\s+)?(?:Mood\s*(?:/|&|or|and)\s*)?Vibe")
INSTR_LABEL = Label(r"Central Instruments|Typical Instruments(?:\s+Used)?")
TITLE_LABELS = (Label(r"Debut Track"), Label(r"Track 1"))
STYLE_LABEL = Label(r"Suno\s+Style\s+Prompt(?:[ \t]*\([^)\n]*\))?")
FFO_LABEL = Label(r"For Fans Of")
TEMPO_LABEL = Label(r"Tempo\s*&\s*Pulse")
SUMMARY_HEADING = re.compile(r"^[\s#*_]*Consolidated Brief Summary\W*$", re.IGNORECASE)
SUMMARY_KEYS = re.compile(
    r"(?:^|,\s+)(Genre|Sound|Central Instruments|Fictional Band|Debut Track|Vibe)\s*:\s*"
)
BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")

BPM_RANGE = re.compile(r"(\d{2,3})\s*(?:[-–—~]|to)\s*(\d{2,3})\s*bpm", re.IGNORECASE)
BPM_ONE = re.compile(r"(\d{2,3})(?:\.\d+)?\s*bpm|bpm\s*[:=]?\s*(\d{2,3})", re.IGNORECASE)


def parse_summary(lines: list[str]) -> dict[str, str]:
    for i, line in enumerate(lines):
        if SUMMARY_HEADING.match(line):
            for nxt in lines[i + 1 :]:
                if nxt.strip():
                    return _split_summary(nxt.strip())
            break
    return {}


def _split_summary(text: str) -> dict[str, str]:
    found = list(SUMMARY_KEYS.finditer(text))
    out: dict[str, str] = {}
    for n, m in enumerate(found):
        end = found[n + 1].start() if n + 1 < len(found) else len(text)
        out.setdefault(m.group(1), text[m.end() : end].strip())
    return out


def extract_bpm(*texts: str) -> int | None:
    for text in texts:
        if not text:
            continue
        m = BPM_RANGE.search(text)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 30 <= a <= b <= 300:
                return int(round((a + b) / 2))
        m = BPM_ONE.search(text)
        if m:
            val = int(m.group(1) or m.group(2))
            if 30 <= val <= 300:
                return val
    return None


def split_outside_parens(text: str, seps: str = ",;") -> list[str]:
    parts: list[str] = []
    depth = 0
    cur: list[str] = []
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch in seps and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [p for p in (collapse_ws(x) for x in parts) if p]


def clean_instrument(item: str) -> str:
    item = BULLET.sub("", item)
    item = strip_wrappers(item)
    item = re.sub(r"^(?:and|&)\s+", "", item, flags=re.IGNORECASE)
    item = item.rstrip(".;, ")
    if len(item) > INSTRUMENT_ITEM_MAX:
        without_parens = collapse_ws(re.sub(r"\([^)]*\)", "", item)).rstrip(".;, ")
        if without_parens:
            item = without_parens
    return truncate_clean(item, INSTRUMENT_ITEM_MAX)


def parse_instruments(lines: list[str], summary: dict[str, str]) -> list[str]:
    raw: list[str] = []
    if summary.get("Central Instruments"):
        raw = split_outside_parens(summary["Central Instruments"])
    else:
        found = INSTR_LABEL.find(lines)
        if found:
            inline, block = found
            if inline:
                raw = split_outside_parens(inline)
            else:
                bullets = [ln for ln in block if BULLET.match(ln)]
                raw = bullets if bullets else split_outside_parens(" ".join(block))
    items = [clean_instrument(r) for r in raw]
    return [i for i in items if i][:INSTRUMENT_ITEMS_MAX]


def block_text(found: tuple[str, list[str]] | None) -> str:
    if not found:
        return ""
    inline, block = found
    if inline:
        return strip_wrappers(inline)
    block = [ln for ln in block if not ln.strip().startswith("```")]
    return strip_wrappers(" ".join(ln.strip() for ln in block))


def parse_artist_names(value: str) -> list[str]:
    """Split a ``For Fans Of`` value into candidate artist names."""
    names: list[str] = []
    for chunk in re.split(r"[,;]", value):
        chunk = re.sub(r"\([^)]*\)", " ", chunk)
        pieces = [chunk] + re.split(r"[/&]", chunk)
        for piece in pieces:
            name = collapse_ws(piece).strip(" .*_\"'“”‘’`")
            name = re.sub(r"^(?:and|&)\s+", "", name, flags=re.IGNORECASE)
            if len(name) < 3 or len(name) > 60 or len(name.split()) > 7:
                continue
            if name.casefold() in JUNK_NAMES or not re.search(r"[^\W\d_]", name):
                continue
            names.append(name)
    return names


_TITLE_ANNOTATION = re.compile(
    r"\s*\((?:Technique:[^)]*"
    r"|(?:a |an )?(?:concrete image|technical or production term|production term|surreal|poetic"
    r"|unexpected|metaphor|idiom|juxtaposition)[^)]*)\)\s*$",
    re.IGNORECASE,
)


def clean_title(title: str) -> str:
    """Drop trailing prompt-generation annotations; keep real ones like "(Live)"."""
    prev = None
    while prev != title:
        prev = title
        title = _TITLE_ANNOTATION.sub("", title).strip()
    return title


def parse_profile(text: str, filename: str) -> dict[str, Any] | None:
    lines = text.splitlines()
    band = BAND_LABEL.find(lines)
    if not band or not band[0]:
        return None
    band_name = strip_wrappers(band[0])
    if not band_name:
        return None

    summary = parse_summary(lines)

    genre = ""
    for line in lines:
        if line.strip():
            genre = strip_wrappers(line.strip().lstrip("#").strip())
            break
    if not genre or ":" in genre or len(genre) > 80:
        genre = strip_wrappers(summary.get("Genre", ""))

    ing_found = INGREDIENTS_LABEL.find(lines)
    ingredients: list[str] = []
    if ing_found and ing_found[0]:
        ingredients = [p for p in (strip_wrappers(x) for x in ing_found[0].split("+")) if p]

    vibe_found = VIBE_LABEL.find(lines)
    vibe = block_text(vibe_found) or strip_wrappers(summary.get("Vibe", ""))

    title = ""
    for label in TITLE_LABELS:
        title = block_text(label.find(lines))
        if title:
            break
    if not title:
        title = strip_wrappers(summary.get("Debut Track", ""))
    title = clean_title(title)

    style = block_text(STYLE_LABEL.find(lines))
    tempo = TEMPO_LABEL.find(lines)
    tempo_text = (tempo[0] if tempo else "") or ""
    bpm = extract_bpm(tempo_text, style, text)

    ffo_found = FFO_LABEL.find(lines)
    ffo_raw = block_text(ffo_found)

    return {
        "file": filename,
        "bandName": band_name,
        "genreName": genre,
        "ingredients": ingredients,
        "vibe": vibe,
        "instruments": parse_instruments(lines, summary),
        "title": title,
        "stylePrompt": style,
        "bpm": bpm,
        "ffoNames": parse_artist_names(ffo_raw) if ffo_raw else [],
        "ffoLine": ffo_found is not None,
    }


def scan_profiles(repo: Path) -> tuple[list[dict[str, Any]], Counter]:
    """Parse root-level band profiles; also count lowercase corpus tokens."""
    profiles: list[dict[str, Any]] = []
    lower_counts: Counter = Counter()
    for p in sorted(repo.iterdir(), key=lambda x: x.name):
        if not p.is_file() or p.name.startswith("."):
            continue
        try:
            if p.stat().st_size > MAX_PROFILE_BYTES:
                continue
            text = p.read_bytes().decode("utf-8-sig", errors="replace")
        except OSError as exc:
            warn(f"cannot read {p.name}: {exc}")
            continue
        if "Fictional Band Name" not in text:
            continue
        prof = parse_profile(text, p.name)
        if prof is None:
            continue
        profiles.append(prof)
        body = "\n".join(ln for ln in text.splitlines() if not FFO_LABEL.inline.match(ln))
        for tok in re.findall(r"[^\W\d_]+", body):
            if tok.islower():
                lower_counts[tok] += 1
    return profiles, lower_counts


def assign_ids(profiles: list[dict[str, Any]]) -> None:
    taken: set[str] = set()
    for prof in sorted(profiles, key=lambda x: (x["bandName"].casefold(), x["file"])):
        base = slugify(prof["bandName"])
        slug, n = base, 1
        while slug in taken:
            n += 1
            slug = f"{base}-{n}"
        taken.add(slug)
        prof["id"] = slug


# --------------------------------------------------------------------------- #
# Artist-name scrubbing
# --------------------------------------------------------------------------- #

_SUFFIX = r"(?:['’]s)?(?:[-–—](?:style|styled|esque|inspired|influenced|like|ish|core))?"
_DANGLING = re.compile(
    r"\b(?:and|or|with|plus|feat\.?|featuring|like|including|such as|in the style of|"
    r"reminiscent of|inspired by|à la|a la|similar to|sounds like|akin to)\s*(?=[,;.)\]]|$)",
    re.IGNORECASE,
)
_LEADING = re.compile(
    r"^(?:(?:and|or|with|plus|like|including|&)\s+|[\s,;:\-–—&])+", re.IGNORECASE
)


def tidy(text: str) -> str:
    t = text
    for _ in range(2):
        t = re.sub(r"\(\s*[,;:/&\-–—]*\s*\)|\[\s*[,;:/&\-–—]*\s*\]", " ", t)
        t = collapse_ws(t)
        t = _DANGLING.sub("", t)
        t = re.sub(r"([,;])(?:\s*[,;])+", r"\1", t)
        t = re.sub(r"\s+([,;:.!?)\]])", r"\1", t)
        t = re.sub(r"([(\[])\s+", r"\1", t)
        t = collapse_ws(t)
    t = _LEADING.sub("", t)
    t = re.sub(r"[\s,;:\-–—&]+$", "", t)
    return t.strip()


class ArtistScrubber:
    """Removes denylisted artist names (whole-phrase, case-insensitive)."""

    def __init__(
        self,
        names: Iterable[str],
        lower_counts: Counter | None = None,
        protected: Iterable[str] = (),
    ):
        counts = lower_counts or Counter()
        blocked = {norm_key(x) for x in protected}
        self._by_first: dict[str, list[tuple[str, re.Pattern[str]]]] = defaultdict(list)
        seen: set[str] = set()
        for name in sorted(set(names), key=lambda n: (-len(n), n)):
            folded = name.casefold()
            if folded in seen or folded in GEAR_NAMES or norm_key(name) in blocked:
                continue
            # Lowercase-only entries are genre descriptors ("ambient techno"), not artists.
            words = name.split()
            if not any(ch.isupper() for ch in name) and not (
                len(words) == 1 and any(ch.isdigit() for ch in name)
            ):
                continue
            if len(words) == 1:
                if folded in GENERIC_SINGLE_WORDS:
                    continue
                if counts.get(folded, 0) >= GENERIC_LOWERCASE_THRESHOLD:
                    continue
                if len(name) <= 3 and name.isupper():
                    continue  # short acronyms (LFO, GAS, DAF) collide with ordinary terms
            # Index on the longest word: any text containing the name contains it.
            tokens = _WORD.findall(folded)
            if not tokens:
                continue
            anchor = max(tokens, key=lambda t: (len(t), t))
            seen.add(folded)
            self._by_first[anchor].append((name, self._compile(words)))
        self.size = len(seen)

    @staticmethod
    def _compile(words: list[str]) -> re.Pattern[str]:
        def piece(word: str) -> str:
            out = re.escape(word)
            out = re.sub(r"(?:\\')|’|‘|ʼ|'", "['’‘ʼ]", out)
            out = re.sub(r"\\-|[\u2010-\u2015\u2212-]", "[\u2010-\u2015\u2212-]", out)
            return out

        if len(words) > 1 and words[0].casefold() == "the":
            # "The Sound" must not eat ordinary prose such as "the sound of"
            body = r"(?i:the)\s+" + r"\s+".join(piece(w) for w in words[1:])
            flags = 0
        else:
            body = r"\s+".join(piece(w) for w in words)
            flags = re.IGNORECASE
        return re.compile(rf"(?<!\w)(?<!\w[-–—]){body}{_SUFFIX}(?!\w)", flags)

    def scrub(self, text: str) -> str:
        if not text:
            return text
        current = text
        for _ in range(3):
            tokens = set(_WORD.findall(current.casefold()))
            cands: list[tuple[str, re.Pattern[str]]] = []
            for tok in tokens:
                cands.extend(self._by_first.get(tok, ()))
            if not cands:
                break
            cands.sort(key=lambda c: (-len(c[0]), c[0]))
            changed = False
            for _name, rx in cands:
                current, n = rx.subn(" ", current)
                changed = changed or n > 0
            if not changed:
                break
            current = tidy(current)
        return current


# --------------------------------------------------------------------------- #
# Ledger
# --------------------------------------------------------------------------- #

def parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def read_allowlist(path: Path) -> set[str]:
    allowed: set[str] = set()
    for lineno, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.split("#", 1)[0].strip().lower()
        if not line:
            continue
        if UUID_RE.fullmatch(line):
            allowed.add(line)
        else:
            warn(f"allowlist line {lineno} is not a UUID; ignored")
    return allowed


def read_ledger(path: Path, allowlist: set[str] | None) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Return eligible SUCCESS rows (with validated clip ids) and counters."""
    stats = {"totalLines": 0, "skippedRows": 0}
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        print(f"note: ledger not found at {path}; continuing with 0 ledger matches")
        return rows, stats
    with path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            stats["totalLines"] += 1
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                warn(f"ledger line {lineno}: malformed JSON; skipped")
                stats["skippedRows"] += 1
                continue
            if not isinstance(row, dict) or row.get("exit_status") != "SUCCESS":
                stats["skippedRows"] += 1
                continue
            ids: list[str] = []
            raw_ids = row.get("suno_clip_ids")
            for cid in raw_ids if isinstance(raw_ids, list) else []:
                if not isinstance(cid, str):
                    continue
                cid = cid.strip().lower()
                if not UUID_RE.fullmatch(cid):
                    warn(f"ledger line {lineno}: ignoring non-UUID clip id")
                    continue
                if allowlist is not None and cid not in allowlist:
                    continue
                if cid not in ids:
                    ids.append(cid)
            if not ids:
                stats["skippedRows"] += 1
                continue
            summary = row.get("analysis_summary")
            rows.append(
                {
                    "line": lineno,
                    "timestamp": row.get("timestamp") if isinstance(row.get("timestamp"), str) else None,
                    "dt": parse_ts(row.get("timestamp")) or EPOCH,
                    "bandKey": norm_key(row["bandName"]) if isinstance(row.get("bandName"), str) else "",
                    "idKey": norm_key(row["fusion_id"]) if isinstance(row.get("fusion_id"), str) else "",
                    "title": row.get("title") if isinstance(row.get("title"), str) else "",
                    "clipIds": ids,
                    "analysis": {
                        str(k).lower(): v for k, v in summary.items() if isinstance(v, dict)
                    }
                    if isinstance(summary, dict)
                    else {},
                }
            )
    return rows, stats


def _release_clip_ids(track: dict[str, Any], allowlist: set[str] | None) -> list[str]:
    """Lowercase Suno UUIDs from ``takes[]`` (fallback: the track's ``suno_url``), deduped in order."""
    urls: list[Any] = []
    takes = track.get("takes")
    if isinstance(takes, list):
        urls.extend(t.get("suno_url") for t in takes if isinstance(t, dict))
    if not any(isinstance(u, str) and SUNO_SONG_RE.match(u.strip()) for u in urls):
        urls.append(track.get("suno_url"))
    ids: list[str] = []
    for url in urls:
        m = SUNO_SONG_RE.match(url.strip()) if isinstance(url, str) else None
        if not m:
            continue
        cid = m.group(1).lower()
        if allowlist is not None and cid not in allowlist:
            continue
        if cid not in ids:
            ids.append(cid)
    return ids


def read_releases(path: Path, allowlist: set[str] | None) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Return ledger-shaped rows from ``suno_releases.json`` (key = exact profile file name)."""
    stats = {"skippedRows": 0}
    rows: list[dict[str, Any]] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        warn(f"cannot read releases file {path}: {exc}")
        return rows, stats
    releases = data.get("releases") if isinstance(data, dict) else None
    if not isinstance(releases, dict):
        warn(f"releases file {path} has no 'releases' object; ignored")
        return rows, stats
    for lineno, (file_key, tracks) in enumerate(releases.items(), 1):
        track = None
        if isinstance(tracks, dict):
            track = tracks.get("ep:1")
            if not isinstance(track, dict):
                track = next((t for t in tracks.values() if isinstance(t, dict)), None)
        ids = _release_clip_ids(track, allowlist) if track else []
        if not ids:
            stats["skippedRows"] += 1
            continue
        stamp = track.get("updated_at") if isinstance(track.get("updated_at"), str) else None
        title = track.get("title")
        rows.append(
            {
                "line": lineno,
                "timestamp": stamp,
                "dt": parse_ts(stamp) or EPOCH,
                "bandKey": norm_key(file_key),
                "idKey": "",
                "title": title if isinstance(title, str) else "",
                "clipIds": ids,
                "analysis": {},
            }
        )
    return rows, stats


def merge_releases(
    profiles: list[dict[str, Any]],
    best: dict[str, dict[str, Any]],
    release_rows: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Merge release rows into the matched ledger rows; return (merged, unmatched release keys).

    Release keys match the exact profile file name only (never the bare band name).
    A ledger row whose clips already cover the release clips is kept so its measured
    analysis and timestamp survive; otherwise the release clips win and any per-clip
    analysis found in the ledger row is reused.
    """
    by_file: dict[str, dict[str, Any]] = {}
    for p in sorted(profiles, key=lambda x: x["file"]):
        by_file.setdefault(norm_key(p["file"]), p)
    merged = dict(best)
    unmatched: list[str] = []
    for rel in release_rows:
        prof = by_file.get(rel["bandKey"])
        if prof is None:
            unmatched.append(rel["bandKey"])
            continue
        cur = merged.get(prof["id"])
        if cur is not None and set(rel["clipIds"]) <= set(cur["clipIds"]):
            continue
        merged[prof["id"]] = {**rel, "analysis": dict(cur["analysis"]) if cur else {}}
    return merged, sorted(set(unmatched))


def _num(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def match_rows(
    profiles: list[dict[str, Any]], rows: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Return ({profile id: latest row}, unmatched rows)."""
    by_id = {norm_key(p["id"]): p for p in profiles}
    # Duplicate band names are stored as "<Name> (<timestamp>)" files; the ledger uses that name.
    by_file: dict[str, dict[str, Any]] = {}
    for p in sorted(profiles, key=lambda x: x["file"]):
        by_file.setdefault(norm_key(p["file"]), p)
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in sorted(profiles, key=lambda x: x["id"]):
        by_name[norm_key(p["bandName"])].append(p)
    best: dict[str, dict[str, Any]] = {}
    unmatched: list[dict[str, Any]] = []
    for row in rows:
        # most specific first: exact profile file name, then fusion id, then band name
        prof = by_file.get(row["bandKey"]) if row["bandKey"] else None
        if prof is None and row["idKey"]:
            prof = by_id.get(row["idKey"])
        if prof is None and row["bandKey"] and by_name.get(row["bandKey"]):
            prof = by_name[row["bandKey"]][0]
        if prof is None:
            unmatched.append(row)
            continue
        cur = best.get(prof["id"])
        if cur is None or (row["dt"], row["line"]) >= (cur["dt"], cur["line"]):
            best[prof["id"]] = row
    return best, unmatched


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #

def build_clips(row: dict[str, Any]) -> list[dict[str, Any]]:
    clips = []
    for take, cid in enumerate(row["clipIds"], 1):
        info = row["analysis"].get(cid, {})
        key = info.get("key")
        clips.append(
            {
                "id": cid,
                "take": take,
                "songUrl": f"https://suno.com/song/{cid}",
                "embedUrl": f"https://suno.com/embed/{cid}",
                "bpm": _num(info.get("bpm")),
                "key": key.strip() if isinstance(key, str) and key.strip() else None,
                "duration_s": _num(info.get("duration_s")),
            }
        )
    return clips


def first_present(clips: list[dict[str, Any]], field: str) -> Any:
    for clip in clips:
        if clip[field] is not None:
            return clip[field]
    return None


def js_literal(obj: Any) -> str:
    text = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return (
        text.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


HEADER = "/* Generated by tools/build_showcase.py - do not edit by hand. */\n"


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def build(
    repo: Path,
    ledger: Path,
    out_dir: Path,
    allowlist: Path | None = None,
    emit_json: bool = False,
    releases: Path | None = None,
) -> dict[str, Any]:
    profiles, lower_counts = scan_profiles(repo)
    assign_ids(profiles)

    denylist = [n for p in profiles for n in p["ffoNames"]]
    protected: set[str] = set()
    for prof in profiles:
        protected.add(prof["genreName"])
        for ing in prof["ingredients"]:
            protected.add(ing)
            protected.update(re.split(r"\s*[&/]\s*", ing))
    scrubber = ArtistScrubber(denylist, lower_counts, protected)

    allowed = read_allowlist(allowlist) if allowlist else None
    rows, ledger_stats = read_ledger(ledger, allowed)
    best, unmatched = match_rows(profiles, rows)

    if releases is None:
        default_releases = repo / DEFAULT_RELEASES_REL
        releases = default_releases if default_releases.is_file() else None
    release_rows: list[dict[str, Any]] = []
    unmatched_releases: list[str] = []
    if releases is not None:
        if releases.is_file():
            release_rows, _ = read_releases(releases, allowed)
            best, unmatched_releases = merge_releases(profiles, best, release_rows)
        else:
            print(f"note: releases file not found at {releases}; continuing without it")

    def clean(text: str) -> str:
        return scrubber.scrub(text)

    catalog_bands: list[dict[str, Any]] = []
    playable: dict[str, dict[str, Any]] = {}
    sort_meta: dict[str, datetime | None] = {}
    total_clips = 0

    for prof in profiles:
        row = best.get(prof["id"])
        title = clean(prof["title"]) or (clean(clean_title(row["title"])) if row else "")
        genre = clean(prof["genreName"])
        vibe = clean(prof["vibe"])
        ingredients = [i for i in (clean(x) for x in prof["ingredients"]) if i]
        instruments = [i for i in (clean(x) for x in prof["instruments"]) if i]
        style = clean(prof["stylePrompt"])
        clips = build_clips(row) if row else []
        timestamp = row["timestamp"] if row else None
        sort_meta[prof["id"]] = row["dt"] if row else None

        catalog_bands.append(
            {
                "id": prof["id"],
                "bandName": prof["bandName"],
                "genreName": genre,
                "title": title,
                "vibe": truncate_clean(vibe, CATALOG_VIBE_MAX),
                "ingredients": ingredients,
                "hasSuno": bool(clips),
                "clipCount": len(clips),
                "timestamp": timestamp,
            }
        )
        if clips:
            total_clips += len(clips)
            playable[prof["id"]] = {
                "id": prof["id"],
                "bandName": prof["bandName"],
                "genreName": genre,
                "title": title,
                "vibe": truncate_clean(vibe, PLAYABLE_VIBE_MAX),
                "ingredients": ingredients,
                "instruments": instruments,
                "stylePrompt": truncate_clean(style, STYLE_PROMPT_MAX),
                "bpm": first_present(clips, "bpm") if first_present(clips, "bpm") is not None else prof["bpm"],
                "key": first_present(clips, "key"),
                "duration_s": first_present(clips, "duration_s"),
                "clips": clips,
                "timestamp": timestamp,
            }

    # playable newest-first, then everyone else A-Z (stable sorts => deterministic)
    catalog_bands.sort(key=lambda b: (b["bandName"].casefold(), b["id"]))
    catalog_bands.sort(key=lambda b: sort_meta[b["id"]] or EPOCH, reverse=True)
    playable_first = [b for b in catalog_bands if b["hasSuno"]]
    others = sorted(
        (b for b in catalog_bands if not b["hasSuno"]),
        key=lambda b: (b["bandName"].casefold(), b["id"]),
    )
    catalog_bands = playable_first + others

    stats = {
        "totalBands": len(profiles),
        "playableBands": len(playable),
        "totalClips": total_clips,
    }
    catalog = {"stats": stats, "bands": catalog_bands}

    catalog_text = f"{HEADER}window.FICTIONAL_BANDS_CATALOG={js_literal(catalog)};\n"
    playable_text = f"{HEADER}window.FICTIONAL_BANDS_PLAYABLE={js_literal(playable)};\n"
    write_text(out_dir / "catalog.js", catalog_text)
    write_text(out_dir / "playable.js", playable_text)
    if emit_json:
        json_text = json.dumps(catalog, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
        write_text(out_dir / "catalog.json", json_text)

    return {
        **stats,
        "unmatchedLedgerRows": len(unmatched),
        "unmatchedNames": sorted(
            {r["bandKey"] or r["idKey"] for r in unmatched if r["bandKey"] or r["idKey"]}
        ),
        "eligibleLedgerRows": len(rows),
        "eligibleReleaseRows": len(release_rows),
        "unmatchedReleaseKeys": unmatched_releases,
        "skippedLedgerRows": ledger_stats["skippedRows"],
        "artistDenylistSize": scrubber.size,
        "catalogBytes": len(catalog_text.encode("utf-8")),
        "playableBytes": len(playable_text.encode("utf-8")),
    }


def main(argv: list[str] | None = None) -> int:
    repo_default = Path(__file__).resolve().parents[1]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", type=Path, default=repo_default, help="repository root")
    ap.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER, help="automation ledger JSONL")
    ap.add_argument(
        "--releases",
        type=Path,
        default=None,
        help="Suno releases JSON (default: <repo>/releases/suno_releases.json when present)",
    )
    ap.add_argument("--out-dir", type=Path, default=None, help="output dir (default: <repo>/docs/data)")
    ap.add_argument("--allowlist", type=Path, default=None, help="file of allowed clip UUIDs, one per line")
    ap.add_argument("--emit-json", action="store_true", help="also write catalog.json")
    args = ap.parse_args(argv)

    repo = args.repo.resolve()
    if not repo.is_dir():
        print(f"error: repo path is not a directory: {repo}", file=sys.stderr)
        return 2
    if args.allowlist is not None and not args.allowlist.is_file():
        print(f"error: allowlist file not found: {args.allowlist}", file=sys.stderr)
        return 2
    if args.releases is not None and not args.releases.is_file():
        print(f"error: releases file not found: {args.releases}", file=sys.stderr)
        return 2
    out_dir = args.out_dir if args.out_dir is not None else repo / "docs" / "data"

    summary = build(repo, args.ledger, out_dir, args.allowlist, args.emit_json, args.releases)

    print("Showcase build summary")
    print(f"  totalBands:          {summary['totalBands']}")
    print(f"  playableBands:       {summary['playableBands']}")
    print(f"  totalClips:          {summary['totalClips']}")
    print(f"  unmatchedLedgerRows: {summary['unmatchedLedgerRows']}")
    print(f"  unmatchedReleaseKeys: {len(summary['unmatchedReleaseKeys'])}")
    if summary["unmatchedNames"]:
        shown = ", ".join(summary["unmatchedNames"][:10])
        more = len(summary["unmatchedNames"]) - 10
        print(f"    unmatched: {shown}" + (f" (+{more} more)" if more > 0 else ""))
    print(f"  catalog.js:  {summary['catalogBytes']} bytes")
    print(f"  playable.js: {summary['playableBytes']} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
