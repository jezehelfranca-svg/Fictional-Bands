import base64
import gzip
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.build_database import (
    NUM_CHUNKS,
    build_database,
    chunk_for_file,
    discover_band_files,
    extract_suno_song_uuid,
    load_suno_releases,
    normalize_takes,
    parse_bpm,
    parse_profile,
    parse_style_keywords,
    suno_embed_url,
    validate_http_url,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

PLAIN_PROFILE = """Sepulcher Stitches
Ingredients: PUNK ROCK + DARK, SINISTER & GOTHIC + Oboe
Creative Catalyst: First performed between rival circus dynasties.

Sound Description
Frantic punk colliding with weeping oboe drones.

Genre DNA
- Tempo & Pulse: 160–190 BPM; frantic pulse.
- Harmonic Palette: Minor keys and altered Dorian scales.
- Production Signatures: 1. Cassette saturation. 2. Heavy plate reverb.
- Dynamics: Quiet crawls exploding into crescendos.

Scene & Origin Lore
Born beneath a border town in the late 1980s.

Typical Instruments
Oboe, distorted guitars, fuzz bass.

For Fans Of: The Damned, Diamanda Galás, Christian Death.

Fictional Band Name: The Test Ringmaster
Band Description: Five-piece circus punk outfit.
Band Visual & Press Photoshoot Prompt: Mist-filled tent at twilight.

Vibe: Morbid, cinematic, chaotic.

Fictional EP Tracklist

Track 1: The Dowry Unravels
- Story & Context: A rusted metal hoop snapped during rehearsal.
- Visual & Lyrics Prompt: Macro close-up of black velvet threads.

Track 2: Pins in the Velvet Seam
- Story & Context: Backstage repairs under cold moonlight.
- Visual & Lyrics Prompt: Silver sewing needle on a cracked mirror.

Consolidated Brief Summary
Genre: Sepulcher Stitches, Sound: Punk and oboe, Central Instruments: Oboe, Fictional Band: The Test Ringmaster, Debut Track: The Dowry Unravels, Vibe: Morbid, chaotic.

Suno Style Prompt
Sepulcher Stitches (PUNK ROCK + DARK, SINISTER & GOTHIC + Oboe), raw punk colliding with classical oboe.

New Song Titles — 2026 Expansion

Track 1: Rigging After the Vows
- Song Description: Families repair wet canvas together after a storm.

Track 2: Sawdust in the Bridal Shoes
- Song Description: An aerialist retrieves a red ribbon after closing.
"""

MARKDOWN_PROFILE = """# Reed-Gap Microhouse

**Ingredients:** LITHUANIAN BIRBYNĖ + MICROHOUSE + 2010s ERA + MELANCHOLIC, NOSATLGIC & SAD

**Creative Catalyst:** Overnight archival residency in Klaipėda.

Tiny kicks and breathy reeds.

## Genre DNA

**Tempo & Pulse:** 116–124 BPM, usually 4/4.

**Harmonic Palette:** Dorian and open fifths.

**Production Signatures:**

1. Pressure Threshold
2. Sub After Speech

**Dynamics:** Intimate, dry peaks.

## Scene & Origin Lore

Formed inside an amber warehouse.

## Typical Instruments / Instruments

Lithuanian birbynė, prepared dulcitone.

**For Fans Of:** microhouse in the lineage of Jan Jelinek, Farben, and early Akufen; Baltic wind timbres.

# Fictional Band Name: St. Jude Amber Unit

## Band Description

Five-member acoustic-electronic ensemble.

## Band Visual & Press Photoshoot Prompt

Documentary warehouse photo.

**Mood:** Minute, breath-led, amber-lit.

# Fictional EP Tracklist

## 1. The Reed Speaks on the Fourth Attempt

**Story & Context:** Four breath attempts build the groove.

**Visual & Lyrics Prompt:** Four paper grading cards.

# Consolidated Brief Summary

**Genre:** Reed-Gap Microhouse

**Vibe:** Warm miniature dance system.

# Suno Style Prompt

**Reed-Gap Microhouse (LITHUANIAN BIRBYNĖ + MICROHOUSE, 116–124 BPM). Build intimate microhouse.**
"""

BULLETED_RESCUE_PROFILE = """Vovó-Tambor
Creative Catalyst: Codified by grandmothers before dawn.

Feverish river rave music.

Genre DNA
 Tempo & Pulse: 128 to 132 BPM. Hyper-hypnotic pulse.
* Harmonic Palette: Minor pentatonic scales.
* Production Signatures: Hydro-Phasing.
* Dynamics: Patient build.

Scene & Origin Lore
Floating market on the river.

* Primary Instruments: TB-303, upright piano.
* For Fans Of: Ricardo Villalobos, DJ Marlboro.
* Fictional Band Name: As Três Avós
* Band Description: Trio on a floating barge.
* Band Visual & Press Photoshoot Prompt: Dawn river photo.

Fictional EP Tracklist

Track 1: Chrysalis Scales
- Story & Context: Recorded during a flood.
- Visual & Lyrics Prompt: Metallic cicada art.

Consolidated Brief Summary
Genre: Vovó-Tambor, Sound: Acid house and baile-funk, Fictional Band: As Três Avós, Debut Track: Chrysalis Scales, Vibe: Wet, hypnotic dawn trance.

Suno Style Prompt
Vovó-Tambor (ACID HOUSE + BAILE-FUNK + Piano), stripped-down tamborzão meets TB-303.
"""


def _decode_js_payload(js_text: str) -> dict:
    m = re.search(r'"([A-Za-z0-9+/=]+)"', js_text)
    assert m is not None, 'No base64 payload found in JS wrapper'
    raw = gzip.decompress(base64.b64decode(m.group(1)))
    return json.loads(raw.decode('utf-8'))


class BuildDatabaseTests(unittest.TestCase):
    def test_discovery_keeps_dot_names_and_excludes_meta_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ['St. Jude', 'Unit 0.4 & The Solder-Saints', 'Normal Band',
                         'README.md', 'AGENTS.md', '.gitignore', 'script.py', 'site.html', 'data.json']:
                (root / name).write_text('sample', encoding='utf-8')
            found = [p.name for p in discover_band_files(root)]
            self.assertEqual(found, ['Normal Band', 'St. Jude', 'Unit 0.4 & The Solder-Saints'])

    def test_parse_bpm_variants(self):
        self.assertEqual(parse_bpm('160–190 BPM; frantic'), (160, 190, 175))
        self.assertEqual(parse_bpm('128 to 132 BPM.'), (128, 132, 130))
        self.assertEqual(parse_bpm('32 BPM glacial pulse'), (32, 32, 32))
        self.assertEqual(parse_bpm('60-100 BPM then 120-160 BPM'), (60, 160, 110))
        self.assertEqual(parse_bpm('free time'), (None, None, None))

    def test_parse_plain_markdown_and_bulleted_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'The Test Ringmaster').write_text(PLAIN_PROFILE, encoding='utf-8')
            (root / 'St. Jude Amber Unit').write_text(MARKDOWN_PROFILE, encoding='utf-8')
            (root / 'As Três Avós').write_text(BULLETED_RESCUE_PROFILE, encoding='utf-8')

            p1 = parse_profile(root / 'The Test Ringmaster')
            self.assertEqual(p1['band'], 'The Test Ringmaster')
            self.assertEqual(p1['genre'], 'Sepulcher Stitches')
            self.assertEqual(p1['bpmMid'], 175)
            self.assertEqual(len(p1['epTracks']), 2)
            self.assertEqual(len(p1['expansionTracks']), 2)
            self.assertIn('Dark, Sinister & Gothic', p1['moodTags'])
            self.assertEqual(p1['raw'], PLAIN_PROFILE)

            p2 = parse_profile(root / 'St. Jude Amber Unit')
            self.assertEqual(p2['band'], 'St. Jude Amber Unit')
            self.assertEqual(p2['genre'], 'Reed-Gap Microhouse')
            self.assertEqual(p2['era'], '2010s')
            self.assertIn('Melancholic, Nostalgic & Sad', p2['moodTags'])
            self.assertEqual(len(p2['epTracks']), 1)
            self.assertEqual(p2['epTracks'][0]['title'], 'The Reed Speaks on the Fourth Attempt')
            self.assertTrue(p2['sunoPrompt'].startswith('Reed-Gap Microhouse'))
            self.assertEqual(p2['raw'], MARKDOWN_PROFILE)

            p3 = parse_profile(root / 'As Três Avós')
            self.assertEqual(p3['band'], 'As Três Avós')
            self.assertEqual(p3['bpmMid'], 130)
            self.assertEqual(p3['ingredientsSource'], 'suno')
            self.assertEqual(p3['ingredients'], ['ACID HOUSE', 'BAILE-FUNK', 'Piano'])
            self.assertEqual(p3['vibe'], 'Wet, hypnotic dawn trance')

    def test_build_chunked_and_single_file_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            out_dir = Path(tmp) / 'docs'
            single = Path(tmp) / 'standalone.html'
            root.mkdir()
            (root / 'Band One').write_text(PLAIN_PROFILE, encoding='utf-8')
            (root / 'Band Two').write_text(BULLETED_RESCUE_PROFILE, encoding='utf-8')

            summary = build_database(root, out_dir=out_dir, single_file=single)
            self.assertEqual(summary['meta']['totalBands'], 2)
            self.assertTrue((out_dir / 'index.html').exists())
            self.assertTrue((out_dir / 'data' / 'index.js').exists())
            self.assertTrue((out_dir / 'data' / 'catalog-summary.json').exists())
            self.assertTrue(single.exists())

            idx_data = _decode_js_payload((out_dir / 'data' / 'index.js').read_text(encoding='utf-8'))
            self.assertEqual(len(idx_data['bands']), 2)

            recovered = {}
            for ci in range(NUM_CHUNKS):
                chunk_path = out_dir / 'data' / 'chunks' / f'c{ci:02d}.js'
                self.assertTrue(chunk_path.exists())
                recovered.update(_decode_js_payload(chunk_path.read_text(encoding='utf-8')))

            for name, expected in [('Band One', PLAIN_PROFILE), ('Band Two', BULLETED_RESCUE_PROFILE)]:
                self.assertIn(name, recovered)
                self.assertEqual(recovered[name]['raw'], expected)
                self.assertEqual(recovered[name]['sha256'], hashlib.sha256(expected.encode('utf-8')).hexdigest())
                self.assertEqual(recovered[name]['chunk'], chunk_for_file(name))

            single_html = single.read_text(encoding='utf-8')
            self.assertIn('window.__FB_INLINE_MODE__ = true;', single_html)
            self.assertIn('window.__FB_CHUNKS_B64__[0] =', single_html)
            self.assertNotIn('<!-- __FB_DATA_MOUNT__ -->', single_html)

    def test_real_catalog_representative_files(self):
        samples = [
            ('The Threadbare Ringmaster', 3, 0, True),
            ('Amber Intake Registry', 3, 0, True),
            ('As Três Avós do Apocalipse', 3, 0, True),
            ('Ablation Cycle', 3, 6, True),
            ('Motel Garden Club', 3, 6, True),
        ]
        for fname, ep_count, exp_count, needs_suno in samples:
            path = REPO_ROOT / fname
            self.assertTrue(path.exists(), f'Missing real sample: {fname}')
            rec = parse_profile(path)
            self.assertEqual(rec['file'], fname)
            self.assertEqual(len(rec['epTracks']), ep_count, fname)
            self.assertEqual(len(rec['expansionTracks']), exp_count, fname)
            if needs_suno:
                self.assertTrue(rec['sunoPrompt'], f'Empty sunoPrompt for {fname}')
            self.assertTrue(rec['bpmMid'] is not None, f'Missing BPM for {fname}')
            self.assertEqual(rec['raw'], path.read_text(encoding='utf-8'))

    def test_validate_http_url_rejects_unsafe_schemes(self):
        self.assertEqual(validate_http_url('https://suno.com/song/abc'), 'https://suno.com/song/abc')
        self.assertEqual(validate_http_url('  http://example.com/x  '), 'http://example.com/x')
        self.assertEqual(validate_http_url('javascript:alert(1)'), '')
        self.assertEqual(validate_http_url('data:text/html,hi'), '')
        self.assertEqual(validate_http_url('not-a-url'), '')
        self.assertEqual(validate_http_url('https://'), '')

    def test_suno_release_ingestion_precedence_and_determinism(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            out1 = Path(tmp) / 'docs1'
            out2 = Path(tmp) / 'docs2'
            root.mkdir()
            (root / 'Band One').write_text(PLAIN_PROFILE, encoding='utf-8')
            (root / 'Band Two').write_text(BULLETED_RESCUE_PROFILE, encoding='utf-8')

            # generated/**/arrangement.json entry
            gen_dir = root / 'generated' / 'band-one' / 'dowry'
            gen_dir.mkdir(parents=True)
            (gen_dir / 'arrangement.json').write_text(json.dumps({
                'source_profile': 'Band One',
                'selected_catalog': 'ep',
                'song': 'The Dowry Unravels',
                'suno_url': 'https://suno.com/song/from-generated',
                'approved': False,
            }), encoding='utf-8')

            # releases/suno_releases.json overrides Band One ep:1 and adds Band Two ep:1 + rejects unsafe URL
            reg_dir = root / 'releases'
            reg_dir.mkdir()
            (reg_dir / 'suno_releases.json').write_text(json.dumps({
                'schema_version': 1,
                'releases': {
                    'Band One': {
                        'ep:1': {
                            'title': 'The Dowry Unravels',
                            'suno_url': 'https://suno.com/song/from-registry',
                            'status': 'approved',
                            'notes': 'Final master',
                        },
                        'ep:2': {
                            'title': 'Pins in the Velvet Seam',
                            'suno_url': 'javascript:alert(1)',
                            'status': 'generated',
                        },
                    },
                    'Band Two': {
                        'ep:1': {
                            'title': 'Chrysalis Scales',
                            'suno_url': 'https://suno.com/song/band-two-ep1',
                            'status': 'generated',
                        },
                    },
                },
            }), encoding='utf-8')

            records = {p.name: parse_profile(p) for p in discover_band_files(root)}
            merged = load_suno_releases(root, records)
            self.assertEqual(merged['Band One']['ep:1']['suno_url'], 'https://suno.com/song/from-registry')
            self.assertEqual(merged['Band One']['ep:1']['status'], 'approved')
            self.assertNotIn('ep:2', merged['Band One'])
            self.assertEqual(merged['Band Two']['ep:1']['suno_url'], 'https://suno.com/song/band-two-ep1')

            s1 = build_database(root, out_dir=out1)
            s2 = build_database(root, out_dir=out2)
            self.assertEqual(s1['meta']['bandsWithSuno'], 2)
            self.assertEqual(s1['meta']['bandsWithoutSuno'], 0)
            self.assertEqual(s1['meta']['totalSunoTracks'], 2)
            self.assertEqual(s1['meta']['approvedSunoTracks'], 1)
            self.assertEqual(s1['meta']['catalogHash'], s2['meta']['catalogHash'])
            for rel in ['index.html', 'data/index.js', 'data/catalog-summary.json',
                        f"data/chunks/c{chunk_for_file('Band One'):02d}.js"]:
                self.assertEqual((out1 / rel).read_bytes(), (out2 / rel).read_bytes())

            idx = _decode_js_payload((out1 / 'data' / 'index.js').read_text(encoding='utf-8'))
            row1 = next(b for b in idx['bands'] if b['f'] == 'Band One')
            self.assertEqual(row1['suno']['ep:1']['s'], 'a')
            self.assertEqual(row1['suno']['ep:1']['u'], 'https://suno.com/song/from-registry')

    def test_record_suno_cli_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            root.mkdir()
            (root / 'Band One').write_text(PLAIN_PROFILE, encoding='utf-8')
            gen_dir = root / 'generated' / 'band-one' / 'rigging'
            gen_dir.mkdir(parents=True)
            (gen_dir / 'suno_style.txt').write_text('circus punk, oboe, 175 bpm, tape saturation\n', encoding='utf-8')
            (gen_dir / 'arrangement.json').write_text(json.dumps({
                'source_profile': 'Band One',
                'selected_catalog': 'expansion',
                'song': 'Rigging After the Vows',
                'suno_url': 'https://suno.com/song/synced-exp1',
                'approved': False,
            }), encoding='utf-8')

            script = REPO_ROOT / 'tools' / 'record_suno.py'
            res_sync = subprocess.run(
                [sys.executable, str(script), '--root', str(root), '--sync-generated'],
                check=True, capture_output=True, text=True,
            )
            self.assertIn('Synced 1', res_sync.stdout)

            subprocess.run(
                [
                    sys.executable, str(script), '--root', str(root),
                    '--band', 'Band One', '--catalog', 'ep', '--track', '1',
                    '--url', 'https://suno.com/song/ep1-master',
                    '--style', 'ambient djent, 110 bpm, ethereal vocals',
                    '--keywords', 'ambient djent, ethereal vocals, glacial reverb',
                    '--approved', '--notes', 'Final mix', '--rebuild',
                ],
                check=True, capture_output=True, text=True,
            )
            reg = json.loads((root / 'releases' / 'suno_releases.json').read_text(encoding='utf-8'))
            self.assertEqual(
                reg['releases']['Band One']['expansion:1']['produced_style'],
                'circus punk, oboe, 175 bpm, tape saturation',
            )
            self.assertIn('oboe', reg['releases']['Band One']['expansion:1']['working_keywords'])
            self.assertEqual(reg['releases']['Band One']['ep:1']['status'], 'approved')
            self.assertEqual(
                reg['releases']['Band One']['ep:1']['working_keywords'],
                ['ambient djent', 'ethereal vocals', 'glacial reverb'],
            )
            self.assertEqual(reg['releases']['Band One']['ep:1']['notes'], 'Final mix')
            self.assertTrue((root / 'archive' / 'index.html').exists())

            summary = json.loads((root / 'archive' / 'data' / 'catalog-summary.json').read_text(encoding='utf-8'))
            self.assertEqual(summary['meta']['bandsWithSuno'], 1)
            self.assertEqual(summary['meta']['totalSunoTracks'], 2)
            self.assertEqual(summary['meta']['approvedSunoTracks'], 1)
            self.assertEqual(summary['meta']['bandsWithProducedStyle'], 1)
            self.assertEqual(summary['meta']['tracksWithProducedStyle'], 2)
            kw_names = [k for k, _ in summary['meta']['topWorkingKeywords']]
            self.assertIn('ambient djent', kw_names)
            self.assertIn('oboe', kw_names)

            idx = _decode_js_payload((root / 'archive' / 'data' / 'index.js').read_text(encoding='utf-8'))
            row = next(b for b in idx['bands'] if b['f'] == 'Band One')
            self.assertEqual(row['suno']['ep:1']['p'], 'ambient djent, 110 bpm, ethereal vocals')
            self.assertEqual(row['suno']['ep:1']['kw'], ['ambient djent', 'ethereal vocals', 'glacial reverb'])

            subprocess.run(
                [
                    sys.executable, str(script), '--root', str(root),
                    '--band', 'Band One', '--catalog', 'ep', '--track', '1', '--remove',
                ],
                check=True, capture_output=True, text=True,
            )
            reg_after = json.loads((root / 'releases' / 'suno_releases.json').read_text(encoding='utf-8'))
            self.assertNotIn('ep:1', reg_after['releases']['Band One'])
            self.assertIn('expansion:1', reg_after['releases']['Band One'])

    def test_parse_style_keywords_and_new_excluded_suffixes(self):
        self.assertEqual(
            parse_style_keywords('', 'ambient djent, 110 bpm, ethereal vocals, ambient djent'),
            ['ambient djent', '110 bpm', 'ethereal vocals'],
        )
        self.assertEqual(
            parse_style_keywords(['oboe, fuzz bass', 'Oboe; tape echo'], 'ignored fallback'),
            ['oboe', 'fuzz bass', 'tape echo'],
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ['Real Band', 'firestore.rules', 'server.mjs', 'helper.cjs', 'package.lock']:
                (root / name).write_text('x', encoding='utf-8')
            self.assertEqual([p.name for p in discover_band_files(root)], ['Real Band'])

    def test_suno_uuid_embed_and_url_hardening(self):
        uid = 'd5c8e72a-8162-47e5-af17-16cc9bbc1df8'
        self.assertEqual(extract_suno_song_uuid(f'https://suno.com/song/{uid.upper()}?sh=abc'), uid)
        self.assertEqual(extract_suno_song_uuid(f'https://www.suno.com/embed/{uid}'), uid)
        self.assertEqual(suno_embed_url(f'https://suno.com/song/{uid}'), f'https://suno.com/embed/{uid}')
        # Reject shortlinks, plaintext http, non-Suno hosts, backslashes, userinfo, delimiters, controls
        for bad in [
            'https://suno.com/s/AbCdEf12',
            f'http://suno.com/song/{uid}',
            f'https://evil.example/song/{uid}',
            f'https://suno.com/song/{uid}\\foo',
            f'https://user:pass@suno.com/song/{uid}',
            f'https://suno.com/song/{uid}"x',
            f"https://suno.com/song/{uid}'x",
            f'https://suno.com/song/{uid}\x07',
        ]:
            self.assertEqual(extract_suno_song_uuid(bad), '', f'should not embed: {bad!r}')
        self.assertEqual(validate_http_url('https://suno.com/s/AbCdEf12'), 'https://suno.com/s/AbCdEf12')
        for unsafe in [
            'https://suno.com/song/a\\b',
            'https://suno.com/song/a b',
            'https://suno.com/song/a\x00b',
            'https://user@suno.com/song/abc',
            'https://suno.com/song/a<script>',
        ]:
            self.assertEqual(validate_http_url(unsafe), '', f'should reject unsafe URL: {unsafe!r}')
        self.assertEqual(
            parse_style_keywords('warm\x07tape,  ambient\x00djent ; ok', ''),
            ['warmtape', 'ambientdjent', 'ok'],
        )

    def test_multi_take_v2_cap_and_cli_exclusions(self):
        u1 = 'https://suno.com/song/11111111-1111-1111-1111-111111111111'
        u2 = 'https://suno.com/song/22222222-2222-2222-2222-222222222222'
        u3 = 'https://suno.com/song/33333333-3333-3333-3333-333333333333'
        u4 = 'https://suno.com/song/44444444-4444-4444-4444-444444444444'
        u5 = 'https://suno.com/song/55555555-5555-5555-5555-555555555555'
        norm = normalize_takes([
            {'label': 'Take 1', 'suno_url': u1, 'status': 'generated'},
            {'label': 'Take 1 dup', 'suno_url': u1, 'status': 'approved'},
            {'label': 'Take 2', 'suno_url': u2, 'status': 'approved'},
            {'label': 'Take 3', 'suno_url': u3, 'status': 'generated'},
            {'label': 'Take 4', 'suno_url': u4, 'status': 'generated'},
            {'label': 'Take 5 over cap', 'suno_url': u5, 'status': 'generated'},
        ])
        self.assertEqual(len(norm), 4)
        self.assertEqual([t['suno_url'] for t in norm], [u1, u2, u3, u4])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            out_dir = Path(tmp) / 'out'
            single = Path(tmp) / 'single.html'
            root.mkdir()
            (root / 'Band One').write_text(PLAIN_PROFILE, encoding='utf-8')
            (root / 'README.md').write_text('# readme', encoding='utf-8')

            script = REPO_ROOT / 'tools' / 'record_suno.py'
            bad = subprocess.run(
                [sys.executable, str(script), '--root', str(root), '--band', 'README.md', '--catalog', 'ep', '--track', '1', '--url', u1],
                capture_output=True, text=True,
            )
            self.assertNotEqual(bad.returncode, 0)

            subprocess.run(
                [
                    sys.executable, str(script), '--root', str(root), '--out-dir', str(out_dir),
                    '--band', 'Band One', '--catalog', 'ep', '--track', '1',
                    '--url', u1, '--take-url', u2,
                    '--take-label', 'Take A', '--take-label', 'Take B',
                    '--approved', '--rebuild',
                ],
                check=True, capture_output=True, text=True,
            )
            reg = json.loads((root / 'releases' / 'suno_releases.json').read_text(encoding='utf-8'))
            self.assertEqual(reg['schema_version'], 2)
            self.assertEqual(len(reg['releases']['Band One']['ep:1']['takes']), 2)
            self.assertEqual(reg['releases']['Band One']['ep:1']['suno_url'], u1)

            summary = build_database(root, out_dir=out_dir, single_file=single)
            self.assertEqual(summary['meta']['totalSunoTracks'], 1)
            self.assertEqual(summary['meta']['totalSunoTakes'], 2)
            self.assertEqual(summary['meta']['embeddableSunoTracks'], 1)
            self.assertEqual(summary['meta']['embeddableSunoTakes'], 2)
            self.assertEqual(summary['meta']['bandsWithEmbeddableSuno'], 1)
            self.assertEqual(summary['output']['indexJsBytes'], (out_dir / 'data' / 'index.js').stat().st_size)
            self.assertEqual(
                summary['output']['totalChunkBytes'],
                sum((out_dir / 'data' / 'chunks' / f'c{i:02d}.js').stat().st_size for i in range(NUM_CHUNKS)),
            )
            self.assertNotIn('data/firebase-sync.js', single.read_text(encoding='utf-8'))
            self.assertIn('data/firebase-sync.js', (out_dir / 'index.html').read_text(encoding='utf-8'))

            idx = _decode_js_payload((out_dir / 'data' / 'index.js').read_text(encoding='utf-8'))
            row = next(b for b in idx['bands'] if b['f'] == 'Band One')
            self.assertEqual(len(row['suno']['ep:1']['tk']), 2)
            self.assertEqual(row['suno']['ep:1']['tk'][1]['l'], 'Take B')

    def test_update_song_titles_import_safe_and_excludes_meta(self):
        import tools.update_song_titles as ust

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in [
                'St. Jude’s Arcade', 'Berth No. 8',
                'README.md', 'AGENTS.md', 'server.mjs', 'package.json',
                'package-lock.json', 'firestore.rules', 'firebase-blueprint.json',
                'firebase-applet-config.json', '.gitignore',
            ]:
                (root / name).write_text('untouched', encoding='utf-8')
            self.assertEqual(
                [p.name for p in ust.iter_band_files(root)],
                ['Berth No. 8', 'St. Jude’s Arcade'],
            )
            for name in ['AGENTS.md', 'server.mjs', 'firestore.rules', 'package.json']:
                self.assertEqual((root / name).read_text(encoding='utf-8'), 'untouched')

    def test_parse_style_keywords_paren_safe(self):
        self.assertEqual(
            parse_style_keywords('', 'Umbra-Canavial (TROPICALIA + TRIPPY, SURREAL & PSYCHEDELIC), warm reverb, analog tape'),
            ['Umbra-Canavial (TROPICALIA + TRIPPY SURREAL & PSYCHEDELIC)', 'warm reverb', 'analog tape'],
        )
        # Unbalanced paren chunk in auto_mode is skipped
        self.assertEqual(
            parse_style_keywords('', 'clean tag, broken (clause, second'),
            ['clean tag'],
        )

    def test_import_suno_showcase_homonyms_and_nondestructive_merge(self):
        from tools.import_suno_showcase import import_playable_into_registry, parse_playable_js

        u1 = 'https://suno.com/song/a547a7c2-a359-46ca-b6c3-8970f4af31c5'
        u2 = 'https://suno.com/song/f4fdbe25-d1f6-436a-b893-512257ee1d97'
        u3 = 'https://suno.com/song/8a17d8b4-794a-4f87-a774-84face42f3fa'
        u4 = 'https://suno.com/song/c3a0ae6b-a00f-4efd-9d1c-67f59725410c'
        u5 = 'https://suno.com/song/74e43caf-e550-48b1-9b00-9f44088ef216'
        u6 = 'https://suno.com/song/91f7c262-6082-4cd9-af11-d8995834bec8'
        u7 = 'https://suno.com/song/4ef9de73-509f-49e1-84d5-173f7dc30d0b'

        records = [
            parse_profile(REPO_ROOT / 'The Silicon Cradle (1796315484034)'),
            parse_profile(REPO_ROOT / 'The Silicon Cradle (1796484708800)'),
            parse_profile(REPO_ROOT / 'The Sprocket Savants'),
            parse_profile(REPO_ROOT / 'The Sprocket Savants (1797282532615)'),
            parse_profile(REPO_ROOT / 'Svalbard Vault-Keepers'),
        ]
        js_payload = 'window.FICTIONAL_BANDS_PLAYABLE=' + json.dumps({
            'the-silicon-cradle-2': {
                'bandName': 'The Silicon Cradle',
                'genreName': records[0]['genre'],
                'title': records[0]['epTracks'][0]['title'],
                'stylePrompt': records[0]['sunoPrompt'],
                'timestamp': '2026-12-03T16:34:14Z',
                'clips': [{'take': 1, 'id': 'a', 'songUrl': u1}, {'take': 2, 'id': 'b', 'songUrl': u2}],
            },
            'the-silicon-cradle-3': {
                'bandName': 'The Silicon Cradle',
                'genreName': records[1]['genre'],
                'title': records[1]['epTracks'][0]['title'],
                'stylePrompt': records[1]['sunoPrompt'],
                'timestamp': '2026-12-05T15:34:32Z',
                'clips': [{'take': 1, 'id': 'c', 'songUrl': u3}, {'take': 2, 'id': 'd', 'songUrl': u4}],
            },
            'the-sprocket-savants': {
                'bandName': 'The Sprocket Savants',
                'genreName': records[3]['genre'],
                'title': records[3]['epTracks'][0]['title'],
                'stylePrompt': records[3]['sunoPrompt'],
                'timestamp': '2026-12-14T21:12:27Z',
                'clips': [{'take': 1, 'id': 'f', 'songUrl': u6}, {'take': 2, 'id': 'g', 'songUrl': u7}],
            },
            'svalbard-vault-keepers': {
                'bandName': 'Svalbard Vault-Keepers',
                'genreName': records[4]['genre'],
                'title': 'Polaris Azimuth',
                'stylePrompt': records[4]['sunoPrompt'],
                'timestamp': '2026-12-05T22:40:03Z',
                'clips': [{'take': 1, 'id': 'e', 'songUrl': u5}],
            },
        }) + ';\n'
        entries = parse_playable_js(js_payload)
        registry = {
            'schema_version': 2,
            'releases': {
                'Svalbard Vault-Keepers': {
                    'ep:1': {
                        'title': records[4]['epTracks'][0]['title'],
                        'suno_url': u5,
                        'status': 'approved',
                        'produced_style': 'curated glacial synth',
                        'working_keywords': ['glacial synth'],
                        'notes': 'keep me',
                        'updated_at': '2026-12-10T00:00:00Z',
                    },
                },
            },
        }
        stats = import_playable_into_registry(records, registry, entries)
        self.assertEqual(stats['homonyms_disambiguated'], 3)
        self.assertEqual(stats['matched_exact_ep'], 3)
        self.assertEqual(stats['matched_norm_ep'], 1)
        self.assertIn('The Silicon Cradle (1796315484034)', registry['releases'])
        self.assertIn('The Silicon Cradle (1796484708800)', registry['releases'])
        self.assertIn('The Sprocket Savants (1797282532615)', registry['releases'])
        self.assertNotIn('The Sprocket Savants', registry['releases'])
        # Option 1 honest provenance: blank produced_style & working_keywords on new imports
        self.assertEqual(registry['releases']['The Silicon Cradle (1796315484034)']['ep:1']['produced_style'], '')
        self.assertEqual(registry['releases']['The Silicon Cradle (1796315484034)']['ep:1']['working_keywords'], [])
        # Existing curated fields preserved non-destructively
        sv = registry['releases']['Svalbard Vault-Keepers']['ep:1']
        self.assertEqual(sv['status'], 'approved')
        self.assertEqual(sv['produced_style'], 'curated glacial synth')
        self.assertEqual(sv['working_keywords'], ['glacial synth'])
        self.assertEqual(sv['notes'], 'keep me')
        self.assertEqual(sv['updated_at'], '2026-12-10T00:00:00Z')

        # Strict fail-fast on truly ambiguous homonyms
        dup1 = dict(records[0], file='Dup A')
        dup2 = dict(records[0], file='Dup B')
        with self.assertRaises(ValueError):
            import_playable_into_registry([dup1, dup2], {'schema_version': 2, 'releases': {}}, {
                'the-silicon-cradle': entries['the-silicon-cradle-2'],
            })

    def test_multi_take_approved_promotes_track_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            root.mkdir()
            (root / 'Band One').write_text(PLAIN_PROFILE, encoding='utf-8')
            (root / 'releases').mkdir()
            u1 = 'https://suno.com/song/11111111-1111-4111-8111-111111111111'
            u2 = 'https://suno.com/song/22222222-2222-4222-8222-222222222222'
            (root / 'releases' / 'suno_releases.json').write_text(json.dumps({
                'schema_version': 2,
                'releases': {
                    'Band One': {
                        'ep:1': {
                            'title': 'The Dowry Unravels',
                            'suno_url': u1,
                            'status': 'generated',
                            'takes': [
                                {'label': 'Take 1', 'suno_url': u1, 'status': 'generated'},
                                {'label': 'Take 2', 'suno_url': u2, 'status': 'approved'},
                            ],
                        },
                    },
                },
            }), encoding='utf-8')
            records = {p.name: parse_profile(p) for p in discover_band_files(root)}
            merged = load_suno_releases(root, records)
            self.assertEqual(merged['Band One']['ep:1']['status'], 'approved')


if __name__ == '__main__':
    unittest.main()
