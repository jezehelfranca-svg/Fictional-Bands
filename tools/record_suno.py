#!/usr/bin/env python3
"""Record, update, remove, or sync Suno release URLs in releases/suno_releases.json.

Standard-library only (Python 3.10+). Original band profile files remain read-only.
Supports schema_version 2 multi-take entries (up to 4 takes per track) while reading v1 files.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.build_database import (
    EXCLUDED_NAMES,
    EXCLUDED_SUFFIXES,
    MAX_TAKES,
    _read_sibling_suno_style,
    _slugify_key,
    build_database,
    discover_band_files,
    normalize_status,
    normalize_takes,
    parse_profile,
    parse_style_keywords,
    validate_http_url,
)


def load_registry(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {'schema_version': 2, 'releases': {}}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'Registry must be a JSON object: {path}')
    releases = data.get('releases')
    if not isinstance(releases, dict):
        releases = {}
    return {'schema_version': 2, 'releases': releases}


def save_registry(path: Path, data: dict[str, Any]) -> None:
    cleaned: dict[str, dict[str, dict[str, Any]]] = {}
    for band_file in sorted(data.get('releases', {}).keys(), key=lambda s: (s.casefold(), s)):
        tracks = data['releases'][band_file]
        if not isinstance(tracks, dict) or not tracks:
            continue
        band_out: dict[str, dict[str, Any]] = {}
        for k in sorted(tracks.keys()):
            entry = tracks[k]
            if not isinstance(entry, dict):
                continue
            status = normalize_status(entry.get('status') or 'generated')
            takes = normalize_takes(
                entry.get('takes'),
                fallback_url=entry.get('suno_url') or '',
                fallback_status=status,
            )
            if not takes:
                continue
            effective_status = 'approved' if (status == 'approved' or any(t['status'] == 'approved' for t in takes)) else 'generated'
            produced_style = str(entry.get('produced_style') or '').strip()[:1000]
            working_keywords = parse_style_keywords(entry.get('working_keywords'), produced_style)
            item: dict[str, Any] = {
                'title': str(entry.get('title') or '').strip()[:200],
                'suno_url': takes[0]['suno_url'],
                'status': effective_status,
                'produced_style': produced_style,
                'working_keywords': working_keywords,
                'notes': str(entry.get('notes') or '').strip()[:500],
                'updated_at': str(entry.get('updated_at') or '').strip(),
            }
            if len(takes) > 1:
                item['takes'] = takes
            band_out[k] = item
        if band_out:
            cleaned[band_file] = band_out
    payload = {'schema_version': 2, 'releases': cleaned}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def resolve_band_file(root: Path, band: str) -> Path:
    if not band or band.startswith('.') or band in EXCLUDED_NAMES:
        raise ValueError(f'Not a valid band profile filename: {band}')
    path = root / band
    if path.parent != root or not path.is_file():
        raise ValueError(f'Band profile not found in repository root: {band}')
    if path.suffix.lower() in EXCLUDED_SUFFIXES:
        raise ValueError(f'Excluded non-band file extension: {band}')
    return path


def resolve_track_key_and_title(
    profile: dict[str, Any],
    catalog: str,
    track: int | None,
    title: str | None,
) -> tuple[str, str]:
    if catalog in ('ep', 'expansion'):
        if track is None or track < 1:
            raise ValueError(f'--track <positive int> is required for --catalog {catalog}')
        pool = profile['epTracks'] if catalog == 'ep' else profile['expansionTracks']
        found = next((t for t in pool if t['num'] == track), None)
        resolved_title = title.strip() if title else (found['title'] if found else f'Track {track}')
        return f'{catalog}:{track}', resolved_title
    if not title or not title.strip():
        raise ValueError('--title is required for --catalog custom')
    clean_title = title.strip()
    return f'custom:{_slugify_key(clean_title)}', clean_title


def sync_from_generated(
    root: Path,
    registry: dict[str, Any],
    generated_dir: Path,
    overwrite: bool = False,
) -> int:
    if not generated_dir.is_dir():
        return 0
    records_by_file = {p.name: parse_profile(p) for p in discover_band_files(root)}
    imported = 0
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    touched: set[tuple[str, str]] = set()
    for arr_path in sorted(generated_dir.rglob('arrangement.json')):
        try:
            arr = json.loads(arr_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(arr, dict):
            continue
        url = validate_http_url(str(arr.get('suno_url') or ''))
        status = 'approved' if arr.get('approved') else 'generated'
        arr_takes = normalize_takes(arr.get('takes'), fallback_url=url, fallback_status=status)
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
        band_bucket = registry['releases'].setdefault(band_file, {})
        key_pair = (band_file, track_key)
        if track_key in band_bucket and not overwrite and key_pair not in touched:
            continue
        produced_style = str(arr.get('produced_style') or '').strip()[:1000]
        if not produced_style:
            produced_style = _read_sibling_suno_style(arr_path)
        working_keywords = parse_style_keywords(arr.get('working_keywords'), produced_style)
        if key_pair in touched and track_key in band_bucket:
            existing = band_bucket[track_key]
            combined = normalize_takes(existing.get('takes', []) + arr_takes)
            existing['takes'] = combined if len(combined) > 1 else []
            if not existing['takes']:
                existing.pop('takes', None)
            existing['suno_url'] = combined[0]['suno_url']
            if any(t['status'] == 'approved' for t in combined):
                existing['status'] = 'approved'
            if not existing['produced_style'] and produced_style:
                existing['produced_style'] = produced_style
            if not existing['working_keywords'] and working_keywords:
                existing['working_keywords'] = working_keywords
            existing['updated_at'] = now
        else:
            item: dict[str, Any] = {
                'title': song[:200],
                'suno_url': arr_takes[0]['suno_url'],
                'status': 'approved' if any(t['status'] == 'approved' for t in arr_takes) else status,
                'produced_style': produced_style,
                'working_keywords': working_keywords,
                'notes': '',
                'updated_at': now,
            }
            if len(arr_takes) > 1:
                item['takes'] = arr_takes
            band_bucket[track_key] = item
            touched.add(key_pair)
            imported += 1
    return imported


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='Repository root containing band files')
    parser.add_argument('--releases', type=Path, default=None, help='Path to suno_releases.json (default: <root>/releases/suno_releases.json)')
    parser.add_argument('--generated-dir', type=Path, default=None, help='Path to generated/ directory (default: <root>/generated)')
    parser.add_argument('--out-dir', type=Path, default=None, help='Output directory for --rebuild (default: <root>/archive)')
    parser.add_argument('--band', help='Exact root-level band profile filename')
    parser.add_argument('--catalog', choices=['ep', 'expansion', 'custom'], default='ep')
    parser.add_argument('--track', type=int, help='Track number (1-based; required for ep/expansion)')
    parser.add_argument('--title', help='Track title (optional override for ep/expansion; required for custom)')
    parser.add_argument('--url', help='Primary Suno song URL (Take 1; must be http:// or https://)')
    parser.add_argument('--take-url', action='append', default=[], help=f'Additional take URL (repeatable, max {MAX_TAKES} total takes)')
    parser.add_argument('--take-label', action='append', default=[], help='Optional label matching each take in order (defaults to Take 1, Take 2, ...)')
    parser.add_argument('--style', default='', help='Actual style prompt text produced in Suno (max 1000 chars)')
    parser.add_argument('--keywords', default='', help='Comma-separated working style keywords (auto-split from --style if omitted)')
    parser.add_argument('--approved', action='store_true', help='Mark track status as approved (default: generated)')
    parser.add_argument('--notes', default='', help='Optional release note')
    parser.add_argument('--remove', action='store_true', help='Remove the specified track entry')
    parser.add_argument('--sync-generated', action='store_true', help='Import non-empty suno_url values from generated/**/arrangement.json')
    parser.add_argument('--overwrite', action='store_true', help='Overwrite existing registry entries when using --sync-generated')
    parser.add_argument('--rebuild', action='store_true', help='Rebuild archive/ HTML database after updating the registry')
    args = parser.parse_args()

    root = args.root.resolve()
    releases_path = (args.releases or (root / 'releases' / 'suno_releases.json')).resolve()
    generated_dir = (args.generated_dir or (root / 'generated')).resolve()
    out_dir = (args.out_dir or (root / 'archive')).resolve()
    registry = load_registry(releases_path)

    did_action = False
    if args.sync_generated:
        count = sync_from_generated(root, registry, generated_dir, overwrite=args.overwrite)
        print(f'Synced {count} Suno release(s) from {generated_dir}')
        did_action = True

    if args.band:
        profile_path = resolve_band_file(root, args.band)
        profile = parse_profile(profile_path)
        track_key, resolved_title = resolve_track_key_and_title(profile, args.catalog, args.track, args.title)
        band_bucket = registry['releases'].setdefault(args.band, {})
        if args.remove:
            removed = band_bucket.pop(track_key, None)
            if not band_bucket:
                registry['releases'].pop(args.band, None)
            print(f"{'Removed' if removed else 'No entry for'} {args.band} [{track_key}]")
        else:
            raw_urls: list[str] = []
            if args.url:
                raw_urls.append(args.url)
            raw_urls.extend(args.take_url or [])
            if not raw_urls:
                parser.error('--url or --take-url is required unless using --remove or --sync-generated')
            status = 'approved' if args.approved else 'generated'
            raw_takes = []
            for idx, u in enumerate(raw_urls):
                valid_u = validate_http_url(u)
                if not valid_u:
                    raise ValueError(f'Invalid Suno URL (must be safe http:// or https://): {u}')
                lbl = args.take_label[idx] if idx < len(args.take_label) else f'Take {idx + 1}'
                raw_takes.append({'label': lbl, 'suno_url': valid_u, 'status': status})
            takes = normalize_takes(raw_takes)
            produced_style = str(args.style or '').strip()[:1000]
            working_keywords = parse_style_keywords(args.keywords, produced_style)
            now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            item = {
                'title': resolved_title[:200],
                'suno_url': takes[0]['suno_url'],
                'status': status,
                'produced_style': produced_style,
                'working_keywords': working_keywords,
                'notes': args.notes.strip()[:500],
                'updated_at': now,
            }
            if len(takes) > 1:
                item['takes'] = takes
            band_bucket[track_key] = item
            print(f"Recorded {args.band} [{track_key}] ({status}, {len(takes)} take(s)): {takes[0]['suno_url']}")
        did_action = True

    if not did_action:
        parser.error('Specify --band ... or --sync-generated')

    save_registry(releases_path, registry)
    print(f'Saved {releases_path}')

    if args.rebuild:
        summary = build_database(root, out_dir=out_dir, releases_path=releases_path, generated_dir=generated_dir)
        m = summary['meta']
        print(
            f"Rebuilt {out_dir}/ — {m['bandsWithSuno']} / {m['totalBands']} bands with Suno "
            f"({m['totalSunoTracks']} tracks, {m['totalSunoTakes']} takes, {m['approvedSunoTracks']} approved, "
            f"{m['embeddableSunoTracks']} embeddable)"
        )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
