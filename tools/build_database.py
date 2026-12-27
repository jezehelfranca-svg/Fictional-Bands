#!/usr/bin/env python3
"""Build an offline-ready HTML database site from all Fictional-Bands profile files.

Standard-library only (Python 3.10+). Original band profile files are strictly read-only.
Outputs:
  - <out-dir>/index.html
  - <out-dir>/data/index.js          (gzip+base64 compact search/filter index)
  - <out-dir>/data/chunks/c00.js..c31.js  (gzip+base64 full records + verbatim raw text)
  - <out-dir>/data/catalog-summary.json   (human-readable stats and coverage metrics)
Optionally writes a single self-contained HTML file via --single-file <path>.
"""
from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

NUM_CHUNKS = 32

EXCLUDED_NAMES = frozenset({'README.md', 'AGENTS.md'})
EXCLUDED_SUFFIXES = frozenset({
    '.md', '.py', '.html', '.htm', '.css', '.js', '.json', '.yml', '.yaml',
    '.txt', '.sh', '.toml', '.cfg', '.ini', '.csv', '.xml',
    '.rules', '.mjs', '.cjs', '.lock',
})

# Domain theme taxonomy matching tools/update_song_titles.py (copied rather than
# imported because update_song_titles.py runs at module import time).
CATEGORY_TERMS: dict[str, tuple[str, ...]] = {
    'water': ('water', 'tide', 'salt', 'brine', 'harbor', 'harbour', 'hull', 'dock', 'ocean', 'sea', 'silt', 'sump', 'dredge', 'keel', 'berth', 'hydro', 'aquatic', 'aqueous', 'ferry', 'vessel', 'mooring'),
    'industrial': ('steel', 'iron', 'rust', 'gantry', 'furnace', 'factory', 'piston', 'gear', 'bearing', 'freight', 'crane', 'shaft', 'ore', 'weld', 'mechanical', 'metal'),
    'botanical': ('plant', 'root', 'xylem', 'phloem', 'leaf', 'chlorophyll', 'greenhouse', 'garden', 'germination', 'seed', 'orchid', 'stomata', 'tree', 'fungal', 'mycelium'),
    'space': ('orbit', 'orbital', 'star', 'stellar', 'moon', 'apogee', 'perigee', 'ionosphere', 'gravity', 'vacuum', 'cosmic', 'zenith', 'parallax', 'parsec', 'hadron', 'particle'),
    'ice': ('ice', 'icy', 'frost', 'frozen', 'permafrost', 'glacier', 'glacial', 'cryo', 'krio', 'krios', 'cold', 'thaw', 'sub-zero', 'svalbard', 'hibern'),
    'rail': ('rail', 'train', 'transit', 'platform', 'sleeper', 'commuter', 'station', 'signal', 'switchman', 'carriage', 'terminal'),
    'textile': ('thread', 'stitch', 'seam', 'loom', 'needle', 'fabric', 'vellum', 'knit', 'hem', 'lace', 'weave', 'tailor', 'garment'),
    'electrical': ('circuit', 'voltage', 'current', 'cable', 'wire', 'relay', 'breaker', 'conductor', 'cathode', 'solder', 'signal', 'substation', 'busbar', 'electric'),
    'film': ('film', 'nitrate', 'projection', 'cinema', 'screen', 'reel', 'drive-in', 'polaroid', 'frame', 'aperture', 'glazier', 'glass'),
    'circus': ('circus', 'trapeze', 'ringmaster', 'aerialist', 'roustabout', 'calliope', 'high-wire', 'carnival', 'rigging', 'scaffold'),
    'desert': ('arid', 'desert', 'sand', 'drought', 'heat', 'haze', 'sun-sick', 'salt flat', 'dry'),
    'clock': ('clock', 'pendulum', 'escapement', 'mainspring', 'time', 'gear', 'sprocket', 'calibration', 'chronos', 'ticking'),
}

# Canonical mood archetypes and typo-resilient matchers.
MOOD_PATTERNS: tuple[tuple[str, str], ...] = (
    ('HAUNTING', 'Haunting, Spooky & Ghostly'),
    ('VIBRANT', 'Vibrant, Tropical & Sunny'),
    ('EUPHORIC', 'Euphoric, Energetic & Jolly'),
    ('DARK, SINISTER', 'Dark, Sinister & Gothic'),
    ('CYBERPUNK', 'Cyberpunk & Dystopian'),
    ('ETHEREAL', 'Ethereal, Dreamy & Airy'),
    ('HYPNOTIC', 'Hypnotic, Trance-Like & Minimal'),
    ('MELANCHOLIC', 'Melancholic, Nostalgic & Sad'),
    ('REBEL, ANGRY', 'Rebel, Angry & Aggressive'),
    ('CELESTIAL', 'Celestial, Space & Orbital'),
    ('RAW, GRITTY', 'Raw, Gritty & Brutalist'),
    ('COZY, WARM', 'Cozy, Warm & Chill Lo-Fi'),
    ('432HZ', '432Hz Relaxing Meditative'),
    ('TRIPPY', 'Trippy, Surreal & Psychedelic'),
    ('CINEMATIC, EPIC', 'Cinematic, Epic & Orchestral'),
)

BPM_BUCKETS: tuple[tuple[str, int, int], ...] = (
    ('< 70', 0, 69),
    ('70–89', 70, 89),
    ('90–109', 90, 109),
    ('110–124', 110, 124),
    ('125–139', 125, 139),
    ('140–159', 140, 159),
    ('160+', 160, 999),
)

EXPANSION_RE = re.compile(r'^New Song Titles\s*[—–-]\s*2026 Expansion\b', re.M | re.I)

SECTION_STOP_RE = re.compile(
    r'^(?:Genre DNA(?: Analysis)?|Fusion Architecture|The Sound|Lyrical Identity|'
    r'Creative Philosophy|Sound Description|(?:Genre )?Scene & (?:Origin )?Lore|'
    r'Fictional Origin Lore|Typical Instruments(?: Used)?|Typical Instruments / Instruments|'
    r'Primary Instruments|Central Instruments|Instruments|For Fans Of:?|'
    r'Fictional Band(?: Name)?:?|Band Description:?|Band Visual & Press Photoshoot Prompt:?|'
    r'Descriptive Mood(?: or Vibe|/Vibe)?|Mood or Vibe|Mood/Vibe|Mood:|Vibe:|'
    r'(?:Fictional )?EP Tracklist|Fictional EP:|Consolidated Brief Summary|'
    r'Consolidated Genre Card|Suno Style Prompt|New Song Titles\s*[—–-]\s*2026 Expansion|'
    r'Production Signatures:?|Dynamics:|Harmonic Palette:|Tempo(?: & Pulse)?:?)\b',
    re.M | re.I,
)


def discover_band_files(root: Path) -> list[Path]:
    """Return sorted root-level band profile paths, preserving names with dots."""
    files = []
    for p in root.iterdir():
        if not p.is_file():
            continue
        if p.name.startswith('.') or p.name in EXCLUDED_NAMES:
            continue
        if p.suffix.lower() in EXCLUDED_SUFFIXES:
            continue
        files.append(p)
    files.sort(key=lambda p: (p.name.casefold(), p.name))
    return files


def chunk_for_file(filename: str, num_chunks: int = NUM_CHUNKS) -> int:
    digest = hashlib.sha256(filename.encode('utf-8')).hexdigest()
    return int(digest[:8], 16) % num_chunks


def normalize_markdown(text: str) -> str:
    """Strip bold markers FIRST, then heading hashes and bullet prefixes."""
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'\*\*([^*]+?)\*\*', r'\1', text)
    text = re.sub(r'^\s*(?:#+\s+|[\*\-•]\s+)?', '', text, flags=re.M)
    return text


def _clean_space(s: str) -> str:
    return re.sub(r'\s+', ' ', s).strip()


def _truncate(s: str, limit: int) -> str:
    s = _clean_space(s)
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(' ', 1)[0].rstrip(' ,;:')
    return (cut if len(cut) >= limit * 0.6 else s[:limit]).rstrip(' ,;:') + '…'


def _strip_outer_bold(s: str) -> str:
    s = s.strip()
    if s.startswith('**') and s.endswith('**') and len(s) > 4:
        return s[2:-2].strip()
    return s


def _field_value(norm: str, pattern: str) -> str:
    m = re.search(pattern, norm, re.M | re.I)
    return m.group(1).strip() if m else ''


def _extract_block(norm: str, heading_pattern: str, stop_pattern: str | None = None,
                   include_inline: bool = True) -> str:
    """Extract text following a heading until the next recognized section header."""
    m = re.search(heading_pattern, norm, re.M | re.I)
    if not m:
        return ''
    inline = m.group(1).strip() if include_inline and m.lastindex and m.group(1) else ''
    rest = norm[m.end():]
    stop_re = re.compile(stop_pattern, re.M | re.I) if stop_pattern else SECTION_STOP_RE
    lines = rest.splitlines()
    captured: list[str] = []
    if inline:
        captured.append(inline)
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if captured and captured[-1] != '':
                captured.append('')
            continue
        if stop_re.match(stripped):
            break
        captured.append(stripped)
    while captured and captured[-1] == '':
        captured.pop()
    return '\n'.join(captured).strip()


def classify_theme(text: str) -> str:
    low = text.lower()
    scores = {
        cat: sum(low.count(term) for term in terms)
        for cat, terms in CATEGORY_TERMS.items()
    }
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else 'other'


def canonical_mood(ingredient: str) -> str | None:
    up = ingredient.upper()
    for prefix, label in MOOD_PATTERNS:
        if prefix in up:
            return label
    return None


def parse_bpm(tempo_text: str) -> tuple[int | None, int | None, int | None]:
    if not tempo_text:
        return None, None, None
    ranges = [
        (int(a), int(b))
        for a, b in re.findall(r'(\d{2,3})\s*(?:[-–—]|to)\s*(\d{2,3})', tempo_text, re.I)
        if 20 <= int(a) <= 300 and 20 <= int(b) <= 300
    ]
    if ranges:
        lo = min(min(a, b) for a, b in ranges)
        hi = max(max(a, b) for a, b in ranges)
        mid = round(sum((a + b) / 2 for a, b in ranges) / len(ranges))
        return lo, hi, mid
    singles = [
        int(x) for x in re.findall(r'\b(\d{2,3})\s*BPM\b', tempo_text, re.I)
        if 20 <= int(x) <= 300
    ]
    if not singles:
        singles = [
            int(x) for x in re.findall(r'\b(\d{2,3})\b', tempo_text)
            if 20 <= int(x) <= 300
        ]
    if singles:
        return min(singles), max(singles), round(sum(singles) / len(singles))
    return None, None, None


def parse_ingredients(norm: str, suno_prompt: str) -> tuple[list[str], str]:
    raw_ing = _field_value(norm, r'^Ingredients:\s*(.+)$')
    source = 'field' if raw_ing else ''
    if not raw_ing:
        raw_ing = _field_value(norm, r'^Fusion Formula:\s*(.+)$')
        if raw_ing:
            raw_ing = raw_ing.replace('×', '+')
            source = 'formula'
    if not raw_ing and suno_prompt:
        first_line = suno_prompt.splitlines()[0]
        pm = re.search(r'\(([^)]+\+[^)]+)\)', first_line)
        if pm and 'genre fusion' not in pm.group(1).lower():
            raw_ing = pm.group(1).strip()
            source = 'suno'
    if not raw_ing:
        return [], ''
    # Remove trailing BPM clauses accidentally captured inside Suno parentheses.
    raw_ing = re.sub(r',\s*\d{2,3}\s*[-–]\s*\d{2,3}\s*BPM.*$', '', raw_ing, flags=re.I)
    raw_ing = re.sub(r',\s*\d{2,3}\s*BPM.*$', '', raw_ing, flags=re.I)
    raw_ing = re.sub(r'\s+—\s+Experimental$', '', raw_ing, flags=re.I)
    items = []
    seen = set()
    for part in re.split(r'\s*\+\s*', raw_ing):
        cleaned = part.strip().strip('.,;')
        if not cleaned or cleaned.lower() == 'genre fusion':
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            items.append(cleaned)
    return items, source


def parse_ffo_tags(ffo_raw: str) -> list[str]:
    if not ffo_raw:
        return []
    text = _clean_space(ffo_raw).rstrip('.')
    if len(text) <= 130 and ';' not in text:
        parts = [p.strip().rstrip('.') for p in re.split(r',\s*(?![^()]*\))', text)]
        return [p for p in parts if p and len(p) <= 60][:12]
    # Essay-style FFO (e.g., semicolon-separated descriptions)
    segments = [s.strip().rstrip('.') for s in text.split(';')]
    tags = []
    for seg in segments:
        if len(seg) <= 55:
            tags.append(seg)
        else:
            m = re.search(r'lineage of (.+)$', seg, re.I)
            if m:
                for p in re.split(r',\s*|\s+and\s+', m.group(1)):
                    p = re.sub(r'^(?:early|late|stripped)\s+', '', p.strip(), flags=re.I)
                    if p and len(p) <= 40:
                        tags.append(p)
            else:
                tags.append(_truncate(seg, 48))
    return tags[:10]


def parse_ep_tracks(norm: str) -> list[dict[str, Any]]:
    m = re.search(r'^(?:Fictional )?EP Tracklist\b.*$', norm, re.M | re.I)
    if not m:
        m = re.search(r'^Fictional EP:\s*.*$', norm, re.M | re.I)
    if not m:
        return []
    part = norm[m.end():]
    stop = re.search(
        r'^(?:Consolidated Brief Summary|Consolidated Genre Card|New Song Titles\s*[—–-]\s*2026 Expansion)\b',
        part,
        re.M | re.I,
    )
    if stop:
        part = part[:stop.start()]
    # Only stop at standalone "Suno Style Prompt" section when not inside a custom per-track essay format.
    entries = list(re.finditer(r'^Track\s+(\d+):\s*(.+?)\s*$', part, re.M | re.I))
    if not entries:
        entries = list(re.finditer(r'^(\d+)\.\s+([^\n]+?)\s*$', part, re.M))
    else:
        suno_stop = re.search(r'^Suno Style Prompt\b', part, re.M | re.I)
        if suno_stop:
            part = part[:suno_stop.start()]
            entries = list(re.finditer(r'^Track\s+(\d+):\s*(.+?)\s*$', part, re.M | re.I))

    tracks: list[dict[str, Any]] = []
    for i, match in enumerate(entries):
        end_pos = entries[i + 1].start() if i + 1 < len(entries) else len(part)
        sec = part[match.end():end_pos].strip()
        num = int(match.group(1))
        title = match.group(2).strip()
        # Strip inline Track headings or leftover quotes.
        story = _extract_block(
            sec,
            r'^(?:Story & Context|Song Concept|Song Description):\s*(.*)$',
            stop_pattern=r'^(?:Visual & Lyrics Prompt|Visual Imagery Palette|Suno Style Prompt|Elements to Avoid|Arrangement Map|Narrative Story Arc)\b',
        )
        visual = _extract_block(
            sec,
            r'^(?:Visual & Lyrics Prompt|Visual Imagery Palette):\s*(.*)$',
            stop_pattern=r'^(?:Story & Context|Writing Style|Chorus Objective|Suno Style Prompt|Elements to Avoid)\b',
        )
        if not story and sec:
            # Preserve complete per-track details for custom essay profiles like Motel Garden Club.
            story = sec
        tracks.append({
            'num': num,
            'title': title,
            'story': story,
            'visual': visual,
        })
    return tracks


def parse_expansion_tracks(norm: str) -> list[dict[str, Any]]:
    m = EXPANSION_RE.search(norm)
    if not m:
        return []
    part = norm[m.end():]
    entries = list(re.finditer(r'^Track\s+(\d+):\s*(.+?)\s*$', part, re.M | re.I))
    tracks: list[dict[str, Any]] = []
    for i, match in enumerate(entries):
        end_pos = entries[i + 1].start() if i + 1 < len(entries) else len(part)
        sec = part[match.end():end_pos].strip()
        num = int(match.group(1))
        title = match.group(2).strip()
        desc = _extract_block(
            sec,
            r'^(?:Song Description|Story & Context):\s*(.*)$',
            stop_pattern=r'^Track\s+\d+:',
        )
        if not desc:
            desc = sec
        tracks.append({'num': num, 'title': title, 'description': desc})
    return tracks


def parse_profile(path: Path) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    raw = raw_bytes.decode('utf-8', errors='replace')
    norm = normalize_markdown(raw)
    sha256 = hashlib.sha256(raw_bytes).hexdigest()

    # Work on main body (before 2026 expansion) for header/genre/suno extraction.
    exp_match = EXPANSION_RE.search(norm)
    main_norm = norm[:exp_match.start()] if exp_match else norm

    # Genre name (first non-empty line unless it looks like a label).
    first_line = next((l.strip() for l in main_norm.splitlines() if l.strip()), '')
    genre = first_line if (first_line and ':' not in first_line) else ''
    brief = _extract_block(
        main_norm,
        r'^(?:Consolidated Brief Summary|Consolidated Genre Card)\b[:\s]*(.*)$',
        stop_pattern=r'^(?:Suno Style Prompt|New Song Titles\s*[—–-]\s*2026 Expansion)\b',
    )
    if not genre:
        g_field = _field_value(main_norm, r'^Genre:\s*(.+)$')
        if g_field:
            genre = g_field.split(', Sound:', 1)[0].strip()
    if not genre:
        genre = first_line or 'Unknown Genre'

    # Band name
    band = _field_value(main_norm, r'^Fictional Band(?: Name)?:\s*(.+)$')
    if not band:
        # Custom heading format: "Fictional Band\n\nMotel Garden Club"
        bm = re.search(r'^Fictional Band\s*\n+\s*([^\n]+)', main_norm, re.M | re.I)
        if bm:
            band = bm.group(1).strip()
    if not band:
        band = path.name
    # Preserve real names, only strip trailing single period if filename omits it.
    if band.endswith('.') and not path.name.endswith('.') and band[:-1].strip() == path.name:
        band = band[:-1].strip()

    # Suno Style Prompt (use last standalone block in main body, or first if inside tracks)
    suno_matches = list(re.finditer(r'^Suno Style Prompt\b[:\s]*(.*)$', main_norm, re.M | re.I))
    suno_prompt = ''
    if suno_matches:
        sm = suno_matches[-1]
        if sm.group(1).strip():
            suno_prompt = _strip_outer_bold(sm.group(1).strip())
        else:
            # Find matching text in normalized body until New Song Titles / Elements to Avoid / blank+heading
            rest = main_norm[sm.end():].lstrip('\n')
            stop = re.search(r'^(?:Elements to Avoid|Track\s+\d+:|\d+\.\s+[A-Z]|New Song Titles\s*[—–-]\s*2026 Expansion|Consolidated )', rest, re.M | re.I)
            suno_prompt = _strip_outer_bold((rest[:stop.start()] if stop else rest).strip())
        # Prefer the richer first prompt if the last one was shorter single-line track prompt
        if len(suno_matches) > 1 and len(suno_prompt) < 150:
            first_sm = suno_matches[0]
            if first_sm.group(1).strip():
                cand = _strip_outer_bold(first_sm.group(1).strip())
            else:
                r0 = main_norm[first_sm.end():].lstrip('\n')
                st0 = re.search(r'^(?:Elements to Avoid|Track\s+\d+:|\d+\.\s+[A-Z]|New Song Titles)', r0, re.M | re.I)
                cand = _strip_outer_bold((r0[:st0.start()] if st0 else r0).strip())
            if len(cand) > len(suno_prompt):
                suno_prompt = cand

    ingredients, ingredients_source = parse_ingredients(main_norm, suno_prompt)
    mood_tags = []
    era = ''
    seen_moods = set()
    for ing in ingredients:
        em = re.search(r'\b(19\d0|20\d0)s\s*ERA\b', ing, re.I)
        if em and not era:
            era = f'{em.group(1)}s'
        cm = canonical_mood(ing)
        if cm and cm not in seen_moods:
            seen_moods.add(cm)
            mood_tags.append(cm)

    catalyst = _field_value(main_norm, r'^Creative Catalyst:\s*(.+)$')
    tempo_text = _extract_block(
        main_norm,
        r'^Tempo(?: & Pulse)?:\s*(.*)$',
        stop_pattern=r'^(?:Harmonic Palette|Harmony|Production Signatures|Production|Dynamics|Drums|Bass|Rhythm guitar|Lead guitar|Vocals|Genre DNA|Scene &|Typical Instruments|Fictional)',
    )
    bpm_min, bpm_max, bpm_mid = parse_bpm(tempo_text)

    harmony = _extract_block(
        main_norm,
        r'^(?:Harmonic Palette|Harmony):\s*(.*)$',
        stop_pattern=r'^(?:Production Signatures|Production|Dynamics|Vocals|Signature mechanism|Scene &|Typical Instruments|Fictional)',
    )
    production = _extract_block(
        main_norm,
        r'^(?:Production Signatures|Production):\s*(.*)$',
        stop_pattern=r'^(?:Dynamics|Signature mechanism|Lyrical Identity|Scene &|Genre Scene|Fictional Origin|Typical Instruments|Primary Instruments|Central Instruments|Instruments|For Fans Of)',
    )
    dynamics = _extract_block(
        main_norm,
        r'^Dynamics:\s*(.*)$',
        stop_pattern=r'^(?:Scene &|Genre Scene|Fictional Origin|Typical Instruments|Primary Instruments|Central Instruments|Instruments|For Fans Of)',
    )

    # Sound description: between Sound Description / Catalyst / The Sound and Genre DNA
    sound_desc = _extract_block(
        main_norm,
        r'^Sound Description\b[:\s]*(.*)$',
        stop_pattern=r'^(?:Genre DNA|Scene &|Typical Instruments)',
    )
    if not sound_desc:
        # Capture prose paragraphs right after Creative Catalyst (or Genre header) before Genre DNA
        head_stop = re.search(r'^Genre DNA(?: Analysis)?\b|^Creative Philosophy\b', main_norm, re.M | re.I)
        if head_stop:
            intro_chunk = main_norm[:head_stop.start()]
            cat_m = re.search(r'^Creative Catalyst:.*$', intro_chunk, re.M | re.I)
            if cat_m:
                sound_desc = intro_chunk[cat_m.end():].strip()
            else:
                lines = [l for l in intro_chunk.splitlines()]
                # Drop first line (genre title) and Ingredients/Fusion Formula line
                filtered = []
                for idx, line in enumerate(lines):
                    st = line.strip()
                    if idx == 0 and st == first_line:
                        continue
                    if re.match(r'^(?:Ingredients|Fusion Formula):', st, re.I):
                        continue
                    filtered.append(st)
                sound_desc = '\n'.join(filtered).strip()
            sound_desc = re.sub(r'\n{3,}', '\n\n', sound_desc).strip()

    lore = _extract_block(
        main_norm,
        r'^(?:(?:Genre )?Scene & (?:Origin )?Lore|Fictional Origin Lore)\b[:\s]*(.*)$',
        stop_pattern=r'^(?:Typical Instruments(?: Used)?|Typical Instruments / Instruments|Primary Instruments|Central Instruments|Instruments|For Fans Of|Fictional Band(?: Name)?)\b',
    )
    instruments = _extract_block(
        main_norm,
        r'^(?:Typical Instruments(?: Used)?|Typical Instruments / Instruments|Primary Instruments|Central Instruments|Instruments):\s*(.*)$',
        stop_pattern=r'^(?:For Fans Of|Fictional Band|Band Description|Mood|Vibe|Descriptive Mood|Fictional EP)',
    )
    if not instruments:
        instruments = _extract_block(
            main_norm,
            r'^(?:Typical Instruments(?: Used)?|Typical Instruments / Instruments|Primary Instruments|Central Instruments|Instruments)\s*$',
            stop_pattern=r'^(?:For Fans Of|Fictional Band|Band Description|Mood|Vibe|Descriptive Mood|Fictional EP)',
            include_inline=False,
        )
    if not instruments:
        im = re.search(r'\bCentral Instruments:\s*([^\n]+?)(?:,\s*Fictional Band:|\n|$)', brief, re.I)
        if im:
            instruments = im.group(1).strip()

    ffo_raw = _extract_block(
        main_norm,
        r'^For Fans Of:\s*(.*)$',
        stop_pattern=r'^(?:Fictional Band|Band Description|Band Visual|Vibe|Mood|Descriptive Mood|Fictional EP)',
    )
    ffo = parse_ffo_tags(ffo_raw)

    band_desc = _extract_block(
        main_norm,
        r'^Band Description:\s*(.*)$',
        stop_pattern=r'^(?:Band Visual & Press Photoshoot Prompt|Mood|Vibe|Descriptive Mood|Fictional EP)',
    )
    if not band_desc:
        band_desc = _extract_block(
            main_norm,
            r'^Band Description\s*$',
            stop_pattern=r'^(?:Band Visual & Press Photoshoot Prompt|Mood|Vibe|Descriptive Mood|Fictional EP)',
            include_inline=False,
        )
    if not band_desc:
        # Custom essay format ("Fictional Band\n\nMotel Garden Club\n\nDescription...")
        bm = re.search(r'^Fictional Band\s*\n+\s*[^\n]+\n+(.+?)(?=\nFictional EP|\Z)', main_norm, re.M | re.S | re.I)
        if bm:
            band_desc = bm.group(1).strip()

    visual_prompt = _extract_block(
        main_norm,
        r'^Band Visual & Press Photoshoot Prompt:\s*(.*)$',
        stop_pattern=r'^(?:Vibe|Mood|Descriptive Mood|Fictional EP|Consolidated Brief)',
    )
    if not visual_prompt:
        visual_prompt = _extract_block(
            main_norm,
            r'^Band Visual & Press Photoshoot Prompt\s*$',
            stop_pattern=r'^(?:Vibe|Mood|Descriptive Mood|Fictional EP|Consolidated Brief)',
            include_inline=False,
        )

    vibe = _field_value(
        main_norm,
        r'^(?:Descriptive Mood(?: or Vibe|/Vibe)?|Mood or Vibe|Mood/Vibe|Vibe|Mood):\s*(.+)$',
    )
    if not vibe and brief:
        vm = re.search(r'\bVibe:\s*([^\n]+?)(?:\.\s*$|\n|$)', brief, re.M | re.I)
        if vm:
            vibe = vm.group(1).strip().rstrip('.')

    debut_track = ''
    if brief:
        dm = re.search(r'\bDebut Track:\s*([^,\n]+?)(?:,\s*Vibe:|\.\s*$|\n|$)', brief, re.I)
        if dm:
            debut_track = dm.group(1).strip().strip('*“”"')

    ep_tracks = parse_ep_tracks(norm)
    expansion_tracks = parse_expansion_tracks(norm)
    if not debut_track and ep_tracks:
        debut_track = ep_tracks[0]['title']

    word_count = len(raw.split())
    byte_size = len(raw_bytes)
    theme = classify_theme(f'{path.name} {band} {genre} {raw[:1200]}')

    return {
        'file': path.name,
        'chunk': chunk_for_file(path.name),
        'band': band,
        'genre': genre,
        'ingredients': ingredients,
        'ingredientsSource': ingredients_source,
        'moodTags': mood_tags,
        'era': era,
        'theme': theme,
        'tempoText': tempo_text,
        'bpmMin': bpm_min,
        'bpmMax': bpm_max,
        'bpmMid': bpm_mid,
        'harmony': harmony,
        'production': production,
        'dynamics': dynamics,
        'catalyst': catalyst,
        'soundDesc': sound_desc,
        'lore': lore,
        'instruments': instruments,
        'ffoRaw': ffo_raw,
        'ffo': ffo,
        'bandDesc': band_desc,
        'visualPrompt': visual_prompt,
        'vibe': vibe,
        'debutTrack': debut_track,
        'epTracks': ep_tracks,
        'expansionTracks': expansion_tracks,
        'brief': brief,
        'sunoPrompt': suno_prompt,
        'wordCount': word_count,
        'byteSize': byte_size,
        'sha256': sha256,
        'raw': raw,
    }


MAX_TAKES = 4
_CTRL_CHARS_RE = re.compile(r'[\x00-\x1f\x7f]')
_URL_UNSAFE_RE = re.compile(r'[\s\x00-\x1f\x7f"\'<>\\`]')
SUNO_EMBED_URL_RE = re.compile(
    r'^https://(?:www\.)?suno\.com/(?:song|embed)/'
    r'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})'
    r'(?:[?#][^\s\x00-\x1f\x7f"\'<>\\`]*)?$',
    re.I,
)


def validate_http_url(url: str) -> str:
    """Return stripped safe http(s) URL (no spaces, controls, creds, or delimiters), else ''."""
    candidate = str(url or '').strip()
    if not candidate or len(candidate) > 2048 or _URL_UNSAFE_RE.search(candidate):
        return ''
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in ('http', 'https') or not parsed.netloc:
        return ''
    if parsed.username or parsed.password or not parsed.hostname:
        return ''
    return candidate


def extract_suno_song_uuid(url: str) -> str:
    """Extract lowercase Suno song UUID from strict https://suno.com/(song|embed)/<uuid> URLs."""
    valid = validate_http_url(url)
    if not valid:
        return ''
    match = SUNO_EMBED_URL_RE.match(valid)
    return match.group(1).lower() if match else ''


def suno_embed_url(url: str) -> str:
    """Return canonical https://suno.com/embed/<uuid> URL or empty string if non-embeddable."""
    song_uuid = extract_suno_song_uuid(url)
    return f'https://suno.com/embed/{song_uuid}' if song_uuid else ''


def normalize_status(status: str) -> str:
    return 'approved' if str(status or '').strip().lower() == 'approved' else 'generated'


def _slugify_key(value: str) -> str:
    ascii_val = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', ascii_val.lower()).strip('-') or 'untitled'


def _split_outside_parens(text: str) -> list[str]:
    """Split on comma, semicolon, or newline only when parenthesis depth is 0."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch == '(':
            depth += 1
            buf.append(ch)
        elif ch == ')':
            if depth > 0:
                depth -= 1
            buf.append(ch)
        elif depth == 0 and ch in ',;\n\r':
            parts.append(''.join(buf))
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append(''.join(buf))
    return parts


def parse_style_keywords(keywords: Any, produced_style: str = '') -> list[str]:
    """Normalize explicit working keywords or auto-extract concise tags from produced_style."""
    items: list[str] = []
    if isinstance(keywords, list):
        for raw in keywords:
            if isinstance(raw, str):
                items.extend(_split_outside_parens(raw))
    elif isinstance(keywords, str) and keywords.strip():
        items.extend(_split_outside_parens(keywords))

    auto_mode = not any(_CTRL_CHARS_RE.sub('', s).strip() for s in items)
    if auto_mode and produced_style:
        items = _split_outside_parens(str(produced_style))

    out: list[str] = []
    seen: set[str] = set()
    min_len = 2 if auto_mode else 1
    limit = 16 if auto_mode else 25
    for raw in items:
        clean = _CTRL_CHARS_RE.sub('', raw)
        clean = re.sub(r'[,;]+', ' ', clean)
        clean = _clean_space(clean).strip('. ')
        if len(clean) < min_len or len(clean) > 60:
            continue
        if auto_mode and clean.count('(') != clean.count(')'):
            continue
        low = clean.casefold()
        if low in seen:
            continue
        seen.add(low)
        out.append(clean)
        if len(out) >= limit:
            break
    return out


def normalize_takes(
    raw_takes: Any,
    fallback_url: str = '',
    fallback_status: str = 'generated',
) -> list[dict[str, str]]:
    """Normalize up to MAX_TAKES Suno take entries, preserving order and deduplicating by URL."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    if isinstance(raw_takes, list):
        for item in raw_takes:
            if not isinstance(item, dict):
                continue
            url = validate_http_url(str(item.get('suno_url') or item.get('sunoUrl') or item.get('u') or ''))
            if not url or url in seen:
                continue
            seen.add(url)
            raw_label = _clean_space(_CTRL_CHARS_RE.sub('', str(item.get('label') or item.get('l') or '')))[:32].strip()
            label = raw_label or f'Take {len(out) + 1}'
            raw_status = item.get('status')
            if raw_status is None and 's' in item:
                raw_status = 'approved' if item.get('s') == 'a' else 'generated'
            status = normalize_status(str(raw_status or fallback_status))
            out.append({
                'label': label,
                'suno_url': url,
                'status': status,
            })
            if len(out) >= MAX_TAKES:
                break
    if not out:
        fb = validate_http_url(fallback_url)
        if fb:
            out.append({
                'label': 'Take 1',
                'suno_url': fb,
                'status': normalize_status(fallback_status),
            })
    return out


def _read_sibling_suno_style(arr_path: Path) -> str:
    style_path = arr_path.parent / 'suno_style.txt'
    if not style_path.is_file():
        return ''
    try:
        return style_path.read_text(encoding='utf-8', errors='replace').strip()[:1000]
    except OSError:
        return ''


def load_suno_releases(
    root: Path,
    records_by_file: dict[str, dict[str, Any]],
    releases_path: Path | None = None,
    generated_dir: Path | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Load Suno releases from generated/**/arrangement.json and releases/suno_releases.json.

    Supports both schema_version 1 (single suno_url) and schema_version 2 (takes[], max 4).
    Multiple generated/ arrangement.json files for the same (filename, track_key) are
    grouped into ordered takes[]. Registry entries override generated/ entries while
    preserving non-empty produced_style / working_keywords if omitted.
    """
    if releases_path is None:
        releases_path = root / 'releases' / 'suno_releases.json'
    if generated_dir is None:
        generated_dir = root / 'generated'

    merged: dict[str, dict[str, dict[str, Any]]] = {}

    if generated_dir.is_dir():
        for arr_path in sorted(generated_dir.rglob('arrangement.json')):
            try:
                arr = json.loads(arr_path.read_text(encoding='utf-8'))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(arr, dict):
                continue
            url = validate_http_url(arr.get('suno_url') or '')
            raw_takes = arr.get('takes')
            status = 'approved' if arr.get('approved') else 'generated'
            arr_takes = normalize_takes(raw_takes, fallback_url=url, fallback_status=status)
            if not arr_takes:
                continue
            band_file = arr.get('source_profile')
            if not isinstance(band_file, str) or band_file not in records_by_file:
                continue
            rec = records_by_file[band_file]
            song = str(arr.get('song') or '').strip()
            pref = str(arr.get('selected_catalog') or 'expansion').lower()
            order = ('ep', 'expansion') if pref == 'ep' else ('expansion', 'ep')
            track_key = ''
            for cat in order:
                pool = rec['epTracks'] if cat == 'ep' else rec['expansionTracks']
                for t in pool:
                    if t['title'].casefold() == song.casefold():
                        track_key = f'{cat}:{t["num"]}'
                        song = t['title']
                        break
                if track_key:
                    break
            if not track_key:
                track_key = f'custom:{_slugify_key(song or "untitled")}'
            produced_style = str(arr.get('produced_style') or '').strip()[:1000]
            if not produced_style:
                produced_style = _read_sibling_suno_style(arr_path)
            working_keywords = parse_style_keywords(arr.get('working_keywords'), produced_style)

            band_bucket = merged.setdefault(band_file, {})
            existing = band_bucket.get(track_key)
            if existing is None:
                band_bucket[track_key] = {
                    'title': song,
                    'suno_url': arr_takes[0]['suno_url'],
                    'status': 'approved' if any(t['status'] == 'approved' for t in arr_takes) else status,
                    'takes': arr_takes,
                    'produced_style': produced_style,
                    'working_keywords': working_keywords,
                    'notes': '',
                    'updated_at': '',
                    'source': 'generated',
                }
            else:
                combined_takes = normalize_takes(existing.get('takes', []) + arr_takes)
                existing['takes'] = combined_takes
                existing['suno_url'] = combined_takes[0]['suno_url']
                if any(t['status'] == 'approved' for t in combined_takes):
                    existing['status'] = 'approved'
                if not existing['produced_style'] and produced_style:
                    existing['produced_style'] = produced_style
                if not existing['working_keywords'] and working_keywords:
                    existing['working_keywords'] = working_keywords

    if releases_path.is_file():
        try:
            reg = json.loads(releases_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            reg = {}
        rel_map = reg.get('releases', {}) if isinstance(reg, dict) else {}
        if isinstance(rel_map, dict):
            for band_file, tracks in rel_map.items():
                if band_file not in records_by_file or not isinstance(tracks, dict):
                    continue
                for track_key, entry in tracks.items():
                    if not isinstance(track_key, str) or not isinstance(entry, dict):
                        continue
                    reg_status = normalize_status(entry.get('status') or 'generated')
                    takes = normalize_takes(
                        entry.get('takes'),
                        fallback_url=entry.get('suno_url') or '',
                        fallback_status=reg_status,
                    )
                    if not takes:
                        continue
                    existing = merged.get(band_file, {}).get(track_key)
                    produced_style = str(entry.get('produced_style') or '').strip()[:1000]
                    if not produced_style and existing:
                        produced_style = existing.get('produced_style', '')
                    raw_kw = entry.get('working_keywords')
                    working_keywords = parse_style_keywords(raw_kw, produced_style)
                    if not working_keywords and existing and not raw_kw:
                        working_keywords = existing.get('working_keywords', [])
                    entry_title = str(entry.get('title') or '').strip()[:200]
                    if not entry_title and existing:
                        entry_title = existing.get('title', '')
                    effective_status = (
                        'approved'
                        if (reg_status == 'approved' or any(t['status'] == 'approved' for t in takes))
                        else 'generated'
                    )
                    merged.setdefault(band_file, {})[track_key] = {
                        'title': entry_title,
                        'suno_url': takes[0]['suno_url'],
                        'status': effective_status,
                        'takes': takes,
                        'produced_style': produced_style,
                        'working_keywords': working_keywords,
                        'notes': str(entry.get('notes') or '').strip()[:500],
                        'updated_at': str(entry.get('updated_at') or '').strip(),
                        'source': 'registry',
                    }

    return {
        f: {k: tracks[k] for k in sorted(tracks.keys())}
        for f, tracks in sorted(merged.items())
        if tracks
    }


def gzip_b64(obj: Any) -> str:
    payload = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    compressed = gzip.compress(payload, compresslevel=9, mtime=0)
    return base64.b64encode(compressed).decode('ascii')


def _compute_catalog_hash(
    records: list[dict[str, Any]],
    suno_releases: dict[str, dict[str, dict[str, Any]]],
) -> str:
    h = hashlib.sha256()
    for r in records:
        h.update(f"{r['file']}:{r['sha256']}\n".encode('utf-8'))
    h.update(json.dumps(suno_releases, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    return h.hexdigest()[:16]


def build_index_and_summary(
    records: list[dict[str, Any]],
    suno_releases: dict[str, dict[str, dict[str, Any]]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if suno_releases is None:
        suno_releases = {}
    band_name_counts = Counter(r['band'].casefold() for r in records)
    unique_genres = len({r['genre'].casefold() for r in records})
    era_counts = Counter(r['era'] for r in records if r['era'])
    mood_counts = Counter()
    theme_counts = Counter(r['theme'] for r in records)
    ing_counts = Counter()
    kw_counts = Counter()
    bpm_buckets = Counter()
    total_ep = 0
    total_exp = 0
    total_bytes = 0
    total_words = 0
    bands_with_suno = 0
    total_suno_tracks = 0
    total_suno_takes = 0
    approved_suno_tracks = 0
    embeddable_suno_tracks = 0
    embeddable_suno_takes = 0
    bands_with_embeddable_suno = 0
    bands_with_prompt = 0
    tracks_with_prompt = 0

    coverage = Counter()
    index_rows: list[dict[str, Any]] = []

    for idx, r in enumerate(records):
        total_ep += len(r['epTracks'])
        total_exp += len(r['expansionTracks'])
        total_bytes += r['byteSize']
        total_words += r['wordCount']

        for m in r['moodTags']:
            mood_counts[m] += 1
        for ing in r['ingredients']:
            ing_counts[ing] += 1
        if r['bpmMid'] is not None:
            coverage['bpm'] += 1
            for label, lo, hi in BPM_BUCKETS:
                if lo <= r['bpmMid'] <= hi:
                    bpm_buckets[label] += 1
                    break
        if r['sunoPrompt']:
            coverage['sunoPrompt'] += 1
        if r['ingredients']:
            coverage['ingredients'] += 1
        if r['vibe']:
            coverage['vibe'] += 1
        if r['ffoRaw']:
            coverage['ffo'] += 1
        if r['lore']:
            coverage['lore'] += 1
        if r['bandDesc']:
            coverage['bandDesc'] += 1
        if r['visualPrompt']:
            coverage['visualPrompt'] += 1
        if r['brief']:
            coverage['brief'] += 1
        if r['epTracks']:
            coverage['epTracks'] += 1
        if r['expansionTracks']:
            coverage['expansion'] += 1
        if r['ingredientsSource'] == 'suno':
            coverage['ingredientsRescuedFromSuno'] += 1

        rel_map = suno_releases.get(r['file'], {})
        if rel_map:
            bands_with_suno += 1
            total_suno_tracks += len(rel_map)
            approved_suno_tracks += sum(1 for v in rel_map.values() if v.get('status') == 'approved')
            band_prompt_hit = False
            band_embed_hit = False
            for v in rel_map.values():
                takes = normalize_takes(
                    v.get('takes'),
                    fallback_url=v.get('suno_url') or '',
                    fallback_status=v.get('status') or 'generated',
                )
                total_suno_takes += len(takes)
                embed_cnt = sum(1 for tk in takes if extract_suno_song_uuid(tk['suno_url']))
                embeddable_suno_takes += embed_cnt
                if embed_cnt > 0:
                    embeddable_suno_tracks += 1
                    band_embed_hit = True
                if v.get('produced_style') or v.get('working_keywords'):
                    tracks_with_prompt += 1
                    band_prompt_hit = True
                for kw in v.get('working_keywords') or ():
                    kw_counts[kw] += 1
            if band_prompt_hit:
                bands_with_prompt += 1
            if band_embed_hit:
                bands_with_embeddable_suno += 1

        is_dup = band_name_counts[r['band'].casefold()] > 1
        row: dict[str, Any] = {
            'i': idx,
            'f': r['file'],
            'c': r['chunk'],
            'b': r['band'],
            'g': r['genre'],
            'ing': r['ingredients'],
            'm': r['moodTags'],
            'e': r['era'],
            'th': r['theme'],
            'bMin': r['bpmMin'],
            'bMax': r['bpmMax'],
            'bpm': r['bpmMid'],
            'v': _truncate(r['vibe'], 180),
            'ffo': r['ffo'][:8],
            'ffoStr': _truncate(r['ffoRaw'], 220),
            'inst': _truncate(r['instruments'], 200),
            'snd': _truncate(r['soundDesc'] or r['catalyst'], 220),
            'ep': [t['title'] for t in r['epTracks']],
            'exp': [t['title'] for t in r['expansionTracks']],
            'hasExp': bool(r['expansionTracks']),
            'dup': is_dup,
            'wc': r['wordCount'],
            'sz': r['byteSize'],
        }
        if rel_map:
            suno_idx = {}
            for k, v in sorted(rel_map.items()):
                takes = normalize_takes(
                    v.get('takes'),
                    fallback_url=v.get('suno_url') or '',
                    fallback_status=v.get('status') or 'generated',
                )
                entry_idx: dict[str, Any] = {
                    'u': takes[0]['suno_url'] if takes else v['suno_url'],
                    's': 'a' if v.get('status') == 'approved' else 'g',
                    't': v.get('title', ''),
                    'n': v.get('notes', ''),
                    'at': v.get('updated_at', ''),
                }
                if len(takes) > 1:
                    entry_idx['tk'] = [
                        {
                            'u': tk['suno_url'],
                            'l': tk['label'],
                            's': 'a' if tk['status'] == 'approved' else 'g',
                        }
                        for tk in takes
                    ]
                if v.get('produced_style'):
                    entry_idx['p'] = v['produced_style']
                if v.get('working_keywords'):
                    entry_idx['kw'] = v['working_keywords']
                suno_idx[k] = entry_idx
            row['suno'] = suno_idx
        index_rows.append(row)

    # Canonical ingredient casing: merge case-insensitive duplicates using most common spelling.
    ing_by_low: dict[str, Counter[str]] = {}
    for ing, cnt in ing_counts.items():
        ing_by_low.setdefault(ing.casefold(), Counter())[ing] += cnt
    merged_ing = [
        [counter.most_common(1)[0][0], sum(counter.values())]
        for counter in ing_by_low.values()
    ]
    merged_ing.sort(key=lambda pair: (-pair[1], pair[0].casefold()))

    # Canonical working keyword casing.
    kw_by_low: dict[str, Counter[str]] = {}
    for kw, cnt in kw_counts.items():
        kw_by_low.setdefault(kw.casefold(), Counter())[kw] += cnt
    merged_kw = [
        [counter.most_common(1)[0][0], sum(counter.values())]
        for counter in kw_by_low.values()
    ]
    merged_kw.sort(key=lambda pair: (-pair[1], pair[0].casefold()))

    meta = {
        'catalogHash': _compute_catalog_hash(records, suno_releases),
        'numChunks': NUM_CHUNKS,
        'totalBands': len(records),
        'uniqueGenres': unique_genres,
        'totalEpTracks': total_ep,
        'totalExpansionTracks': total_exp,
        'totalTracks': total_ep + total_exp,
        'bandsWithExpansion': coverage['expansion'],
        'bandsWithSuno': bands_with_suno,
        'bandsWithoutSuno': len(records) - bands_with_suno,
        'totalSunoTracks': total_suno_tracks,
        'totalSunoTakes': total_suno_takes,
        'approvedSunoTracks': approved_suno_tracks,
        'embeddableSunoTracks': embeddable_suno_tracks,
        'embeddableSunoTakes': embeddable_suno_takes,
        'bandsWithEmbeddableSuno': bands_with_embeddable_suno,
        'bandsWithProducedStyle': bands_with_prompt,
        'tracksWithProducedStyle': tracks_with_prompt,
        'topWorkingKeywords': merged_kw[:50],
        'totalBytes': total_bytes,
        'totalWords': total_words,
        'duplicateBandFiles': sum(1 for r in index_rows if r['dup']),
        'eras': sorted(era_counts.items(), key=lambda x: x[0]),
        'moods': mood_counts.most_common(),
        'themes': theme_counts.most_common(),
        'topIngredients': merged_ing[:120],
        'allIngredientCount': len(merged_ing),
        'bpmBuckets': [[label, bpm_buckets.get(label, 0)] for label, _, _ in BPM_BUCKETS],
    }
    summary = {
        'meta': meta,
        'coverage': dict(sorted(coverage.items())),
    }
    return {'meta': meta, 'bands': index_rows}, summary


def render_html(template: str, data_mount: str) -> str:
    marker = '<!-- __FB_DATA_MOUNT__ -->'
    if marker not in template:
        raise ValueError(f'Missing template marker: {marker}')
    return template.replace(marker, data_mount, 1)


def _attach_suno_releases(
    records: list[dict[str, Any]],
    suno_releases: dict[str, dict[str, dict[str, Any]]],
) -> None:
    for r in records:
        rel_map = suno_releases.get(r['file'], {})
        r['sunoReleases'] = rel_map
        for t in r['epTracks']:
            hit = rel_map.get(f"ep:{t['num']}")
            if hit:
                t['suno'] = hit
        for t in r['expansionTracks']:
            hit = rel_map.get(f"expansion:{t['num']}")
            if hit:
                t['suno'] = hit


def build_database(root: Path, out_dir: Path | None = None,
                   single_file: Path | None = None,
                   template_path: Path | None = None,
                   releases_path: Path | None = None,
                   generated_dir: Path | None = None) -> dict[str, Any]:
    if template_path is None:
        template_path = Path(__file__).resolve().parent / 'site_template.html'
    template = template_path.read_text(encoding='utf-8')

    files = discover_band_files(root)
    records = [parse_profile(p) for p in files]
    records_by_file = {r['file']: r for r in records}
    suno_releases = load_suno_releases(
        root,
        records_by_file,
        releases_path=releases_path,
        generated_dir=generated_dir,
    )
    _attach_suno_releases(records, suno_releases)
    index_obj, summary = build_index_and_summary(records, suno_releases)

    chunks: list[dict[str, dict[str, Any]]] = [{} for _ in range(NUM_CHUNKS)]
    for r in records:
        chunks[r['chunk']][r['file']] = r

    index_b64 = gzip_b64(index_obj)
    chunk_b64s = [gzip_b64(c) for c in chunks]

    index_js_text = f'window.__FB_INDEX_B64__ = "{index_b64}";\n'
    chunk_js_texts = [
        f'window.__FB_CHUNK_LOAD__({ci}, "{b64}");\n'
        for ci, b64 in enumerate(chunk_b64s)
    ]
    chunk_sizes = [len(txt.encode('utf-8')) for txt in chunk_js_texts]
    summary['output'] = {
        'indexJsBytes': len(index_js_text.encode('utf-8')),
        'chunkSizesBytes': chunk_sizes,
        'totalChunkBytes': sum(chunk_sizes),
    }

    if out_dir is not None:
        chunks_dir = out_dir / 'data' / 'chunks'
        chunks_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / 'data' / 'index.js').write_text(index_js_text, encoding='utf-8')
        for ci, txt in enumerate(chunk_js_texts):
            (chunks_dir / f'c{ci:02d}.js').write_text(txt, encoding='utf-8')
        (out_dir / 'data' / 'catalog-summary.json').write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + '\n',
            encoding='utf-8',
        )
        mount = (
            '<script>window.__FB_INLINE_MODE__ = false;</script>\n'
            '<script src="data/index.js"></script>\n'
            '<script src="data/firebase-sync.js"></script>'
        )
        (out_dir / 'index.html').write_text(render_html(template, mount), encoding='utf-8')

    if single_file is not None:
        single_file.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            '<script>',
            'window.__FB_INLINE_MODE__ = true;',
            f'window.__FB_INDEX_B64__ = "{index_b64}";',
            'window.__FB_CHUNKS_B64__ = {};',
            '</script>',
        ]
        for ci, b64 in enumerate(chunk_b64s):
            lines.append(f'<script>window.__FB_CHUNKS_B64__[{ci}] = "{b64}";</script>')
        single_file.write_text(render_html(template, '\n'.join(lines)), encoding='utf-8')

    return summary


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description='Build the Fictional-Bands HTML database site.')
    parser.add_argument('--root', type=Path, default=repo_root, help='Repository root containing band files')
    parser.add_argument('--out-dir', type=Path, default=repo_root / 'archive', help='Output directory for multi-file site')
    parser.add_argument('--releases', type=Path, default=None, help='Optional path to suno_releases.json override')
    parser.add_argument('--single-file', type=Path, default=None, help='Optional standalone single-file HTML output')
    parser.add_argument('--no-docs', '--no-site', action='store_true', dest='no_docs', help='Skip writing --out-dir (use with --single-file)')
    args = parser.parse_args()

    out_dir = None if args.no_docs else args.out_dir
    summary = build_database(
        args.root,
        out_dir=out_dir,
        single_file=args.single_file,
        releases_path=args.releases,
    )
    m = summary['meta']
    o = summary['output']
    print("Built Fictional-Bands database:")
    print(f"  Catalog hash:      {m['catalogHash']}")
    print(f"  Bands:             {m['totalBands']:,} ({m['uniqueGenres']:,} unique genres)")
    print(f"  Tracks:            {m['totalTracks']:,} ({m['totalEpTracks']:,} EP + {m['totalExpansionTracks']:,} 2026 expansion)")
    print(f"  Expansion bands:   {m['bandsWithExpansion']:,}")
    print(f"  Suno generated:    {m['bandsWithSuno']:,} bands ({m['totalSunoTracks']:,} tracks, {m['approvedSunoTracks']:,} approved)")
    print(f"  Total source size: {m['totalBytes'] / 1024 / 1024:.2f} MB ({m['totalWords']:,} words)")
    print(f"  Coverage:          {summary['coverage']}")
    print(f"  Index JS size:     {o['indexJsBytes'] / 1024:.1f} KB")
    print(f"  Chunks total:      {o['totalChunkBytes'] / 1024 / 1024:.2f} MB ({m['numChunks']} chunks, max {max(o['chunkSizesBytes']) / 1024:.1f} KB)")
    if out_dir is not None:
        print(f"  Multi-file site:   {out_dir / 'index.html'}")
    if args.single_file is not None:
        print(f"  Standalone file:   {args.single_file} ({args.single_file.stat().st_size / 1024 / 1024:.2f} MB)")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
