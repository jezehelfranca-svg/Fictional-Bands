#!/usr/bin/env python3
"""Import playable Suno releases from docs/data/playable.js into releases/suno_releases.json.

Standard-library only (Python 3.10+). Original band profile files remain read-only.
Uses strict (bandName, genreName, ep:1 title, sunoPrompt) homonym disambiguation so
duplicate band names (e.g. timestamped variant files) can never silently mis-attach.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.build_database import (
    MAX_TAKES,
    _slugify_key,
    discover_band_files,
    extract_suno_song_uuid,
    normalize_takes,
    parse_profile,
    parse_style_keywords,
    validate_http_url,
)
from tools.record_suno import load_registry, save_registry

ALLOWED_PLAYABLE_HOSTS = frozenset({'fictional-bands-suno.web.app'})
MAX_REMOTE_BYTES = 10 * 1024 * 1024

_WS_RE = re.compile(r'\s+')
_APOS_RE = re.compile(r"['’‘ʼ]")
_DASH_RE = re.compile(r'[\u2010-\u2015\u2212-]')
_TITLE_ANNOTATION_RE = re.compile(
    r'\s*\((?:Technique:[^)]*'
    r'|(?:a |an )?(?:concrete image|technical or production term|production term|surreal|poetic'
    r'|unexpected|metaphor|idiom|juxtaposition)[^)]*)\)\s*$',
    re.IGNORECASE,
)


def _collapse_ws(text: str) -> str:
    return _WS_RE.sub(' ', str(text or '')).strip()


def _strip_wrappers(text: str) -> str:
    t = str(text or '').strip()
    for _ in range(3):
        t = t.strip().strip('*_`').strip()
        if len(t) >= 2 and t[0] in '"\'“‘' and t[-1] in '"\'”’':
            t = t[1:-1]
    return _collapse_ws(t)


def _norm_key(value: Any) -> str:
    s = unicodedata.normalize('NFKC', str(value or '')).casefold()
    s = _APOS_RE.sub("'", s)
    s = _DASH_RE.sub('-', s)
    s = _collapse_ws(s).rstrip('.').strip()
    return s


def _clean_showcase_title(title: str) -> str:
    t = _strip_wrappers(title)
    prev = None
    while prev != t:
        prev = t
        t = _TITLE_ANNOTATION_RE.sub('', t).strip()
    return _strip_wrappers(t)


def _validate_remote_playable_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    if (
        parsed.scheme != 'https'
        or parsed.hostname not in ALLOWED_PLAYABLE_HOSTS
        or parsed.username
        or parsed.password
        or parsed.port is not None
    ):
        raise ValueError(
            f'Remote --extra-playable URL must be https://{sorted(ALLOWED_PLAYABLE_HOSTS)[0]}/... : {url}'
        )
    return urllib.parse.urlunparse(parsed)


class _SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        _validate_remote_playable_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_playable_text(source: str) -> str:
    if source.startswith(('http://', 'https://')):
        safe_url = _validate_remote_playable_url(source)
        opener = urllib.request.build_opener(_SameHostRedirectHandler())
        req = urllib.request.Request(safe_url, headers={'User-Agent': 'FictionalBandsImporter/1.0'})
        with opener.open(req, timeout=20) as resp:
            data = resp.read(MAX_REMOTE_BYTES + 1)
        if len(data) > MAX_REMOTE_BYTES:
            raise ValueError(f'Remote playable.js exceeded {MAX_REMOTE_BYTES} bytes: {safe_url}')
        return data.decode('utf-8')
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f'Playable file not found: {path}')
    return path.read_text(encoding='utf-8')


def parse_playable_js(text: str) -> dict[str, dict[str, Any]]:
    idx = text.find('{')
    if idx == -1:
        raise ValueError('No JSON object found in playable.js')
    raw_json = text[idx:].strip()
    if raw_json.endswith(';'):
        raw_json = raw_json[:-1].strip()
    data = json.loads(raw_json)
    if not isinstance(data, dict):
        raise ValueError('playable.js payload must be a JSON object')
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def _disambiguate_band_record(
    slug: str,
    entry: dict[str, Any],
    by_band_key: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, Any] | None, bool, str]:
    """Return (record, was_homonym, reason_if_failed)."""
    band_key = _norm_key(entry.get('bandName', ''))
    if not band_key:
        return None, False, f'Empty bandName for slug "{slug}"'
    candidates = by_band_key.get(band_key, [])
    if not candidates:
        return None, False, f'No band profile matching "{entry.get("bandName")}" (slug "{slug}")'
    if len(candidates) == 1:
        return candidates[0], False, ''

    entry_genre = _norm_key(entry.get('genreName', ''))
    entry_title = _norm_key(_clean_showcase_title(str(entry.get('title', ''))))
    entry_prompt = _collapse_ws(str(entry.get('stylePrompt', '')))

    scored: list[tuple[tuple[int, int, int], dict[str, Any]]] = []
    for rec in candidates:
        genre_ok = 1 if (entry_genre and _norm_key(rec.get('genre', '')) == entry_genre) else 0
        ep1 = rec['epTracks'][0]['title'] if rec.get('epTracks') else ''
        title_ok = 1 if (entry_title and _norm_key(_clean_showcase_title(ep1)) == entry_title) else 0
        prompt_ok = 1 if (entry_prompt and _collapse_ws(rec.get('sunoPrompt', '')) == entry_prompt) else 0
        scored.append(((genre_ok, title_ok, prompt_ok), rec))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    top_score, top_rec = scored[0]
    if top_score[0] != 1:
        names = [c['file'] for c in candidates]
        return None, True, (
            f'Homonym "{slug}" ({entry.get("bandName")} / {entry.get("genreName")}) '
            f'had no exact genre match among {names}'
        )
    if len(scored) > 1 and scored[1][0] == top_score:
        tied = [rec['file'] for sc, rec in scored if sc == top_score]
        return None, True, (
            f'Ambiguous homonym "{slug}" ({entry.get("bandName")} / {entry.get("genreName")}): '
            f'tied score {top_score} across {tied}'
        )
    return top_rec, True, ''


def _resolve_track_key(rec: dict[str, Any], raw_title: str, slug: str) -> tuple[str, str, str]:
    """Return (track_key, resolved_title, match_kind)."""
    target = str(raw_title or '').strip()
    if target:
        target_cf = target.casefold()
        for t in rec.get('epTracks', []):
            if t['title'].casefold() == target_cf:
                return f"ep:{t['num']}", t['title'], 'exact_ep'
        for t in rec.get('expansionTracks', []):
            if t['title'].casefold() == target_cf:
                return f"expansion:{t['num']}", t['title'], 'exact_expansion'
        target_norm = _norm_key(_clean_showcase_title(target))
        if target_norm:
            for t in rec.get('epTracks', []):
                if _norm_key(_clean_showcase_title(t['title'])) == target_norm:
                    return f"ep:{t['num']}", t['title'], 'norm_ep'
            for t in rec.get('expansionTracks', []):
                if _norm_key(_clean_showcase_title(t['title'])) == target_norm:
                    return f"expansion:{t['num']}", t['title'], 'norm_expansion'
    fallback_title = target or slug
    return f'custom:{_slugify_key(fallback_title)}', fallback_title, 'custom'


def _extract_entry_takes(entry: dict[str, Any]) -> list[dict[str, str]]:
    clips = entry.get('clips')
    if not isinstance(clips, list):
        return []
    ordered = sorted(
        [c for c in clips if isinstance(c, dict)],
        key=lambda c: (int(c['take']) if isinstance(c.get('take'), int) else 99, str(c.get('id') or '')),
    )
    raw_takes: list[dict[str, str]] = []
    for idx, clip in enumerate(ordered):
        raw_url = str(clip.get('songUrl') or clip.get('embedUrl') or '').strip()
        valid_url = validate_http_url(raw_url)
        if not valid_url:
            continue
        take_num = clip.get('take') if isinstance(clip.get('take'), int) and clip.get('take') > 0 else idx + 1
        raw_takes.append({
            'label': f'Take {take_num}',
            'suno_url': valid_url,
            'status': 'generated',
        })
    return normalize_takes(raw_takes)


def _take_dedupe_key(url: str) -> str:
    uid = extract_suno_song_uuid(url)
    return f'uuid:{uid}' if uid else f'url:{url}'


def import_playable_into_registry(
    records: list[dict[str, Any]],
    registry: dict[str, Any],
    playable_entries: dict[str, dict[str, Any]],
    *,
    allow_skip: bool = False,
    seed_profile_prompt: bool = False,
) -> dict[str, int]:
    by_band_key: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        key = _norm_key(rec.get('band', ''))
        if key:
            by_band_key.setdefault(key, []).append(rec)

    stats = {
        'total_entries': len(playable_entries),
        'matched_exact_ep': 0,
        'matched_norm_ep': 0,
        'matched_expansion': 0,
        'matched_custom': 0,
        'homonyms_disambiguated': 0,
        'added': 0,
        'updated': 0,
        'unchanged': 0,
        'skipped': 0,
        'total_takes': 0,
    }
    releases = registry.setdefault('releases', {})

    for slug in sorted(playable_entries.keys()):
        entry = playable_entries[slug]
        takes = _extract_entry_takes(entry)
        if not takes:
            stats['skipped'] += 1
            continue
        rec, was_homonym, err = _disambiguate_band_record(slug, entry, by_band_key)
        if rec is None:
            if allow_skip:
                print(f'warning: skipping {err}', file=sys.stderr)
                stats['skipped'] += 1
                continue
            raise ValueError(err)
        if was_homonym:
            stats['homonyms_disambiguated'] += 1

        band_file = rec['file']
        track_key, resolved_title, match_kind = _resolve_track_key(rec, str(entry.get('title') or ''), slug)
        if match_kind == 'exact_ep':
            stats['matched_exact_ep'] += 1
        elif match_kind == 'norm_ep':
            stats['matched_norm_ep'] += 1
        elif match_kind in ('exact_expansion', 'norm_expansion'):
            stats['matched_expansion'] += 1
        else:
            stats['matched_custom'] += 1

        ts = str(entry.get('timestamp') or '').strip()
        band_bucket = releases.setdefault(band_file, {})
        existing = band_bucket.get(track_key)

        if existing is None:
            produced_style = ''
            working_keywords: list[str] = []
            if seed_profile_prompt:
                produced_style = str(entry.get('stylePrompt') or rec.get('sunoPrompt') or '').strip()[:1000]
                working_keywords = parse_style_keywords('', produced_style)
            item: dict[str, Any] = {
                'title': resolved_title[:200],
                'suno_url': takes[0]['suno_url'],
                'status': 'generated',
                'produced_style': produced_style,
                'working_keywords': working_keywords,
                'notes': '',
                'updated_at': ts,
            }
            if len(takes) > 1:
                item['takes'] = takes
            band_bucket[track_key] = item
            stats['added'] += 1
            stats['total_takes'] += len(takes)
        else:
            old_status = 'approved' if existing.get('status') == 'approved' else 'generated'
            old_takes = normalize_takes(
                existing.get('takes'),
                fallback_url=existing.get('suno_url') or '',
                fallback_status=old_status,
            )
            seen_keys = {_take_dedupe_key(t['suno_url']) for t in old_takes}
            merged_takes = list(old_takes)
            added_take = False
            for tk in takes:
                dk = _take_dedupe_key(tk['suno_url'])
                if dk in seen_keys:
                    continue
                if len(merged_takes) >= MAX_TAKES:
                    break
                seen_keys.add(dk)
                merged_takes.append(tk)
                added_take = True

            old_at = str(existing.get('updated_at') or '').strip()
            next_at = max(old_at, ts) if (old_at and ts) else (old_at or ts)
            next_status = 'approved' if (old_status == 'approved' or any(t['status'] == 'approved' for t in merged_takes)) else 'generated'
            produced_style = str(existing.get('produced_style') or '').strip()[:1000]
            working_keywords = existing.get('working_keywords') if isinstance(existing.get('working_keywords'), list) else []
            if seed_profile_prompt and not produced_style:
                produced_style = str(entry.get('stylePrompt') or rec.get('sunoPrompt') or '').strip()[:1000]
                if not working_keywords:
                    working_keywords = parse_style_keywords('', produced_style)

            changed = (
                added_take
                or next_at != old_at
                or next_status != old_status
                or produced_style != str(existing.get('produced_style') or '').strip()[:1000]
            )
            existing['title'] = str(existing.get('title') or resolved_title).strip()[:200]
            existing['suno_url'] = merged_takes[0]['suno_url']
            existing['status'] = next_status
            existing['produced_style'] = produced_style
            existing['working_keywords'] = working_keywords
            existing['notes'] = str(existing.get('notes') or '').strip()[:500]
            existing['updated_at'] = next_at
            if len(merged_takes) > 1:
                existing['takes'] = merged_takes
            else:
                existing.pop('takes', None)

            if changed:
                stats['updated'] += 1
            else:
                stats['unchanged'] += 1
            stats['total_takes'] += len(merged_takes)

    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='Repository root containing band files')
    parser.add_argument('--playable', type=str, default=None, help='Path to docs/data/playable.js (default: <root>/docs/data/playable.js)')
    parser.add_argument(
        '--extra-playable',
        action='append',
        default=[],
        help='Optional extra playable.js path or https://fictional-bands-suno.web.app/... URL (repeatable)',
    )
    parser.add_argument('--releases', type=Path, default=None, help='Path to suno_releases.json (default: <root>/releases/suno_releases.json)')
    parser.add_argument('--allow-skip', action='store_true', help='Warn and skip ambiguous/missing homonyms instead of aborting')
    parser.add_argument('--seed-profile-prompt', action='store_true', help='Opt-in: copy playable.js stylePrompt into produced_style & paren-safe keywords')
    parser.add_argument('--dry-run', action='store_true', help='Report stats without writing suno_releases.json')
    args = parser.parse_args()

    root = args.root.resolve()
    releases_path = (args.releases or (root / 'releases' / 'suno_releases.json')).resolve()
    sources: list[str] = [str(Path(args.playable).resolve() if args.playable else (root / 'docs' / 'data' / 'playable.js'))]
    sources.extend(args.extra_playable or [])

    merged_entries: dict[str, dict[str, Any]] = {}
    for src in sources:
        try:
            text = read_playable_text(src)
        except urllib.error.URLError as exc:
            print(f'error: failed to fetch {src}: {exc}', file=sys.stderr)
            return 2
        entries = parse_playable_js(text)
        print(f'Loaded {len(entries)} entries from {src}')
        for slug, entry in entries.items():
            # Later sources (e.g. live web.app) fill missing entries or prefer newer timestamp.
            prev = merged_entries.get(slug)
            if prev is None or str(entry.get('timestamp') or '') >= str(prev.get('timestamp') or ''):
                merged_entries[slug] = entry

    records = [parse_profile(p) for p in discover_band_files(root)]
    registry = load_registry(releases_path)
    stats = import_playable_into_registry(
        records,
        registry,
        merged_entries,
        allow_skip=args.allow_skip,
        seed_profile_prompt=args.seed_profile_prompt,
    )

    if not args.dry_run:
        save_registry(releases_path, registry)
        print(f'Wrote {releases_path}')

    print('Import summary:')
    for k, v in stats.items():
        print(f'  {k}: {v}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
