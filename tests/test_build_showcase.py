import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from tools import build_showcase as bs

UUID_A1 = "11111111-1111-4111-8111-111111111111"   # Quill & Ember, older run
UUID_A2 = "22222222-2222-4222-8222-222222222222"   # Quill & Ember, latest run (take 1)
UUID_A3 = "33333333-3333-4333-8333-333333333333"   # Quill & Ember, latest run (take 2)
UUID_D1 = "44444444-4444-4444-8444-444444444444"   # D'Artagnan's Echo
UUID_H1 = "55555555-5555-4555-8555-555555555555"   # Hollow-Crest Choir
UUID_M1 = "66666666-6666-4666-8666-666666666666"   # Moth Parade (skipped run only)
UUID_G1 = "77777777-7777-4777-8777-777777777777"   # unmatched ledger row
UUID_R1 = "99999999-9999-4999-8999-999999999999"   # releases-only clip
UUID_R2 = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"   # releases-only clip
UUID_UPPER ="ABCDEFAB-ABCD-4BCD-8BCD-ABCDEFABCDEF"

ARTISTS = ["Zephyrine Vale", "Orchid Harrow", "Krellan Voss", "Mirabel Thorne", "Tobias Quillon"]

BILLING_AND_INTERNAL_KEYS = [
    "credits_before", "credits_after", "run_credit_cost", "renews_on",
    "monthly_headroom_before", "monthly_headroom_after", "download_credits_remaining",
    "credit_drift", "credit_drift_note", "commit_sha", "commit_shas", "git_commit_status",
    "idempotency_key", "trigger_note", "pre_step2_git_diff_stat", "post_step2_git_diff_delta",
    "forFansOf",
]


def profile(genre, name, ffo, vibe, style, title="Opening Night", ingredients="JAZZ + FOLK + Cello",
            instruments="Cello, Upright Bass (slapped), Brushed Snare"):
    return f"""{genre}
Ingredients: {ingredients}
Creative Catalyst: A fixture catalyst.

Genre DNA
*   Tempo & Pulse: 100-120 BPM; a rolling shuffle.
*   Harmonic Palette: Modal.

Typical Instruments Used:
*   Cello (bowed, close-miked)
*   Upright Bass
*   Brushed snare

For Fans Of: {ffo}

Fictional Band Name: {name}

Band Description: {name} is a fixture band.

Mood or Vibe: {vibe}

Fictional EP Tracklist

Track 1: {title}
- Story & Context: Something happens.

Consolidated Brief Summary
Genre: {genre}, Sound: warm fixture sound, Central Instruments: {instruments}, Fictional Band: {name}, Debut Track: {title}, Vibe: {vibe}

Suno Style Prompt
{style}
"""


def make_repo(root: Path) -> None:
    (root / "README.md").write_text(
        "# Fictional Bands\n\nFictional Band Name is a label used in profiles.\n", encoding="utf-8"
    )
    (root / "AGENTS.md").write_text("# Agents\n\nNothing to see.\n", encoding="utf-8")
    (root / ".hidden").write_text("Fictional Band Name: Hidden Band\n", encoding="utf-8")
    (root / "Quill & Ember").write_text(
        profile(
            "Lantern Fuse",
            "Quill & Ember",
            "Zephyrine Vale, Orchid Harrow, Krellan Voss",
            "Warm and hushed, like Zephyrine Vale after midnight </script><!-- and Mirabel Thorne.",
            "Bowed cello and brushed snare in the style of Orchid Harrow, 112 BPM, "
            "with Zephyrine Vale-style vocals </script> <!-- close mics & room tone.",
            title="Krellan Voss Waltz",
            instruments="Cello, Upright Bass, Hans Fixture-style brushed snare",
        ),
        encoding="utf-8",
    )
    (root / "D'Artagnan's Echo").write_text(
        profile(
            "Rapier Hush",
            "D'Artagnan's Echo",
            "Tobias Quillon / Mirabel Thorne",
            "Swashbuckling and tender.",
            "Nylon guitar duels, 140-160 BPM, a nod to Tobias Quillon.",
        ),
        encoding="utf-8",
    )
    (root / "Hollow–Crest Choir").write_text(
        profile(
            "Antler Psalm",
            "Hollow–Crest Choir",
            "Orchid Harrow",
            "Choral and cavernous.",
            "Wide unison choir, 90 BPM.",
        ),
        encoding="utf-8",
    )
    (root / "Moth Parade").write_text(
        profile(
            "Dust Carnival",
            "Moth Parade",
            "Krellan Voss",
            "Flickering and festive.",
            "Accordion and glockenspiel, 128 BPM.",
        ),
        encoding="utf-8",
    )


def make_ledger(path: Path) -> None:
    def row(**kw):
        base = {
            "timestamp": "2026-01-01T00:00:00Z",
            "git_commit_status": "Committed",
            "commit_sha": "abc1234",
            "commit_shas": ["abc1234"],
            "credits_before": 100,
            "credits_after": 90,
            "run_credit_cost": 10,
            "monthly_headroom_before": 9000,
            "monthly_headroom_after": 8990,
            "download_credits_remaining": 60,
            "renews_on": "2027-01-01T00:00:00Z",
            "credit_drift": -5,
            "credit_drift_note": "billing note",
            "idempotency_key": "fusion-key",
            "trigger_note": "internal",
            "exit_status": "SUCCESS",
        }
        base.update(kw)
        return json.dumps(base)

    lines = [
        row(timestamp="2026-01-01T00:00:00Z", fusion_id="quill-ember", bandName="Quill & Ember",
            suno_clip_ids=[UUID_A1]),
        row(timestamp="2026-03-01T12:00:00Z", fusion_id="quill-ember", bandName="Quill & Ember",
            suno_clip_ids=[UUID_A2, UUID_A3],
            analysis_summary={UUID_A2: {"bpm": 111.5, "key": "D minor", "duration_s": 201.25}}),
        "",
        row(timestamp="2026-04-01T00:00:00Z", fusion_id="moth-parade", bandName="Moth Parade",
            exit_status="QUOTA_GUARD_SKIPPED", suno_clip_ids=[UUID_M1]),
        # curly apostrophe in the ledger, straight in the profile
        row(timestamp="2026-02-01T00:00:00Z", fusion_id="zzz-unknown", bandName="D’Artagnan’s Echo",
            suno_clip_ids=[UUID_UPPER]),
        # en-dash in the profile, hyphen in the ledger; one bad id is rejected
        row(timestamp="2026-02-15T00:00:00Z", fusion_id="nope", bandName="Hollow-Crest Choir",
            suno_clip_ids=["not-a-uuid", UUID_H1]),
        row(timestamp="2026-02-20T00:00:00Z", fusion_id="ghost-ensemble", bandName="Ghost Ensemble",
            suno_clip_ids=[UUID_G1]),
        row(timestamp="2026-02-21T00:00:00Z", fusion_id="moth-parade", bandName="Moth Parade",
            suno_clip_ids=["definitely-not-a-uuid"]),
        "{this is not json",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_js(path: Path, var: str):
    text = path.read_text(encoding="utf-8")
    prefix = f"window.{var}="
    start = text.index(prefix) + len(prefix)
    return json.loads(text[start:].strip().rstrip(";"))


class BuildShowcaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        make_repo(self.repo)
        self.ledger = self.tmp / "ledger.jsonl"
        make_ledger(self.ledger)

    def run_build(self, out_name="out", **kwargs):
        out = self.tmp / out_name
        with contextlib.redirect_stderr(io.StringIO()):
            summary = bs.build(self.repo, kwargs.pop("ledger", self.ledger), out, **kwargs)
        return summary, out

    def load(self, out):
        return read_js(out / "catalog.js", "FICTIONAL_BANDS_CATALOG"), read_js(
            out / "playable.js", "FICTIONAL_BANDS_PLAYABLE"
        )

    # 1 ---------------------------------------------------------------
    def test_ignores_readme_agents_and_hidden_files(self):
        summary, out = self.run_build()
        catalog, _ = self.load(out)
        names = sorted(b["bandName"] for b in catalog["bands"])
        self.assertEqual(names, ["D'Artagnan's Echo", "Hollow–Crest Choir", "Moth Parade", "Quill & Ember"])
        self.assertEqual(summary["totalBands"], 4)
        self.assertNotIn("Hidden Band", names)

    def test_profile_fields_are_parsed(self):
        prof = bs.parse_profile((self.repo / "Quill & Ember").read_text(encoding="utf-8"), "Quill & Ember")
        self.assertEqual(prof["bandName"], "Quill & Ember")
        self.assertEqual(prof["genreName"], "Lantern Fuse")
        self.assertEqual(prof["ingredients"], ["JAZZ", "FOLK", "Cello"])
        self.assertEqual(prof["title"], "Krellan Voss Waltz")
        self.assertEqual(prof["bpm"], 110)  # midpoint of 100-120 BPM
        self.assertTrue(prof["stylePrompt"].startswith("Bowed cello"))
        self.assertEqual(prof["instruments"][:2], ["Cello", "Upright Bass"])
        self.assertIn("Zephyrine Vale", prof["ffoNames"])

    def test_prompt_annotations_are_stripped_from_titles(self):
        cases = {
            "Polaris Azimuth (Technique: a technical or production term used poetically)": "Polaris Azimuth",
            "Whistle-Buoy Slalom (a concrete image doing an unexpected verb)": "Whistle-Buoy Slalom",
            "Chronoslip (a technical or production term used poetically)": "Chronoslip",
            "Odd Title (an unexpected juxtaposition)": "Odd Title",
            "Song Name (Live)": "Song Name (Live)",
            "Title (Remix)": "Title (Remix)",
            "Hymn (Reprise) (Technique: reverb as noun)": "Hymn (Reprise)",
        }
        for raw, expected in cases.items():
            self.assertEqual(bs.clean_title(raw), expected)
            text = profile("Genre X", "Annotated Band", "Orchid Harrow", "Calm.", "Style.", title=raw)
            prof = bs.parse_profile(text, "Annotated Band")
            self.assertEqual(prof["title"], expected, raw)

    def test_annotated_titles_never_reach_payloads(self):
        raw = "Chronoslip (a technical or production term used poetically)"
        (self.repo / "Annotated Band").write_text(
            profile("Genre X", "Annotated Band", "Orchid Harrow", "Calm.", "Style.", title=raw), encoding="utf-8"
        )
        _, out = self.run_build()
        text = (out / "catalog.js").read_text(encoding="utf-8")
        self.assertIn('"title":"Chronoslip"', text)
        self.assertNotIn("production term", text)

    def test_bullet_instruments_and_multiline_vibe(self):
        text = (
            "Genre X\nIngredients: A + B\n\nTypical Instruments Used:\n- Lute (gut strings)\n- Frame drum\n\n"
            "Fictional Band Name: Bulleted\n\nVibe\nSlow and golden.\nStill golden.\n\n"
            "Debut Track: Amber Hour\n"
        )
        prof = bs.parse_profile(text, "Bulleted")
        self.assertEqual(prof["instruments"], ["Lute (gut strings)", "Frame drum"])
        self.assertEqual(prof["vibe"], "Slow and golden. Still golden.")
        self.assertEqual(prof["title"], "Amber Hour")

    def test_bpm_extraction(self):
        self.assertEqual(bs.extract_bpm("a steady 148 BPM pulse"), 148)
        self.assertEqual(bs.extract_bpm("210-240 BPM"), 225)
        self.assertEqual(bs.extract_bpm("108 to 118 BPM"), 113)
        self.assertIsNone(bs.extract_bpm("no tempo here"))

    # 2 ---------------------------------------------------------------
    def test_ledger_join_latest_run_normalization_and_unmatched(self):
        summary, out = self.run_build()
        catalog, playable = self.load(out)

        quill = playable["quill-ember"]
        self.assertEqual([c["id"] for c in quill["clips"]], [UUID_A2, UUID_A3])  # latest run only
        self.assertEqual([c["take"] for c in quill["clips"]], [1, 2])
        self.assertEqual(quill["timestamp"], "2026-03-01T12:00:00Z")
        self.assertEqual(quill["clips"][0]["bpm"], 111.5)
        self.assertEqual(quill["clips"][0]["key"], "D minor")
        self.assertEqual(quill["clips"][0]["duration_s"], 201.25)
        self.assertIsNone(quill["clips"][1]["bpm"])
        self.assertEqual(quill["bpm"], 111.5)
        self.assertEqual(quill["clips"][0]["embedUrl"], f"https://suno.com/embed/{UUID_A2}")
        self.assertEqual(quill["clips"][0]["songUrl"], f"https://suno.com/song/{UUID_A2}")

        dart = playable["d-artagnan-s-echo"]  # curly-apostrophe ledger name still joins
        self.assertEqual([c["id"] for c in dart["clips"]], [UUID_UPPER.lower()])
        self.assertEqual(dart["bpm"], 110)  # profile fallback: midpoint of 100-120 BPM

        hollow = playable["hollow-crest-choir"]  # en-dash vs hyphen; non-UUID rejected
        self.assertEqual([c["id"] for c in hollow["clips"]], [UUID_H1])

        self.assertNotIn("moth-parade", playable)  # QUOTA_GUARD_SKIPPED / invalid id only
        moth = next(b for b in catalog["bands"] if b["id"] == "moth-parade")
        self.assertFalse(moth["hasSuno"])
        self.assertEqual(moth["clipCount"], 0)

        self.assertEqual(summary["unmatchedLedgerRows"], 1)
        self.assertEqual(summary["unmatchedNames"], ["ghost ensemble"])
        self.assertEqual(
            catalog["stats"], {"totalBands": 4, "playableBands": 3, "totalClips": 4}
        )
        self.assertNotIn("not-a-uuid", (out / "playable.js").read_text(encoding="utf-8"))

    def test_catalog_ordering_playable_newest_then_alphabetical(self):
        _, out = self.run_build()
        catalog, _ = self.load(out)
        self.assertEqual(
            [b["id"] for b in catalog["bands"]],
            ["quill-ember", "hollow-crest-choir", "d-artagnan-s-echo", "moth-parade"],
        )

    def test_single_and_multi_clip_bands(self):
        _, out = self.run_build()
        catalog, _ = self.load(out)
        counts = {b["id"]: b["clipCount"] for b in catalog["bands"]}
        self.assertEqual(counts["quill-ember"], 2)
        self.assertEqual(counts["hollow-crest-choir"], 1)

    def test_allowlist_filters_clip_ids(self):
        allow = self.tmp / "allow.txt"
        allow.write_text(f"# comment\n{UUID_A3}\n\n{UUID_H1.upper()}\nnot-a-uuid\n", encoding="utf-8")
        _, out = self.run_build(allowlist=allow)
        catalog, playable = self.load(out)
        self.assertEqual([c["id"] for c in playable["quill-ember"]["clips"]], [UUID_A3])
        self.assertEqual(playable["quill-ember"]["clips"][0]["take"], 1)
        self.assertIn("hollow-crest-choir", playable)
        self.assertNotIn("d-artagnan-s-echo", playable)
        self.assertEqual(catalog["stats"]["playableBands"], 2)

    def test_slug_collisions_are_disambiguated(self):
        (self.repo / "Quill and Ember copy").write_text(
            profile("Other", "Quill & Ember!", "Orchid Harrow", "Same slug.", "Style."), encoding="utf-8"
        )
        _, out = self.run_build()
        catalog, _ = self.load(out)
        ids = sorted(b["id"] for b in catalog["bands"] if b["id"].startswith("quill-ember"))
        self.assertEqual(ids, ["quill-ember", "quill-ember-2"])
        self.assertTrue(all(i.isascii() for i in (b["id"] for b in catalog["bands"])))

    def test_duplicate_band_names_join_on_profile_file_name(self):
        dup_uuid = "88888888-8888-4888-8888-888888888888"
        (self.repo / "Moth Parade (1700000000000)").write_text(
            profile("Dust Carnival II", "Moth Parade", "Krellan Voss", "Second pressing.", "Style."),
            encoding="utf-8",
        )
        with self.ledger.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "timestamp": "2026-05-01T00:00:00Z", "fusion_id": "moth-parade-1700000000000",
                "bandName": "Moth Parade (1700000000000)", "exit_status": "SUCCESS",
                "suno_clip_ids": [dup_uuid],
            }) + "\n")
        summary, out = self.run_build()
        catalog, playable = self.load(out)
        self.assertEqual(summary["unmatchedLedgerRows"], 1)  # only the ghost row
        self.assertEqual(playable["moth-parade-2"]["genreName"], "Dust Carnival II")
        self.assertEqual([c["id"] for c in playable["moth-parade-2"]["clips"]], [dup_uuid])
        self.assertNotIn("moth-parade", playable)

    # 3 ---------------------------------------------------------------
    def test_whitelist_no_billing_or_internal_fields(self):
        _, out = self.run_build()
        for name in ("catalog.js", "playable.js"):
            text = (out / name).read_text(encoding="utf-8")
            for key in BILLING_AND_INTERNAL_KEYS:
                self.assertNotIn(key, text, f"{key} leaked into {name}")
            self.assertNotIn("billing note", text)
            self.assertNotIn("abc1234", text)
        catalog, playable = self.load(out)
        self.assertEqual(set(catalog), {"stats", "bands"})
        self.assertEqual(set(catalog["stats"]), {"totalBands", "playableBands", "totalClips"})
        for band in catalog["bands"]:
            self.assertEqual(
                set(band),
                {"id", "bandName", "genreName", "title", "vibe", "ingredients", "hasSuno", "clipCount", "timestamp"},
            )
        for entry in playable.values():
            self.assertEqual(
                set(entry),
                {"id", "bandName", "genreName", "title", "vibe", "ingredients", "instruments", "stylePrompt",
                 "bpm", "key", "duration_s", "clips", "timestamp"},
            )
            for clip in entry["clips"]:
                self.assertEqual(set(clip), set(bs.CLIP_KEYS))

    # 4 ---------------------------------------------------------------
    def test_no_artist_names_anywhere_in_payloads(self):
        _, out = self.run_build()
        for name in ("catalog.js", "playable.js"):
            text = (out / name).read_text(encoding="utf-8").lower()
            for artist in ARTISTS:
                self.assertNotIn(artist.lower(), text, f"{artist} leaked into {name}")
        _, playable = self.load(out)
        quill = playable["quill-ember"]
        self.assertIn("Bowed cello and brushed snare", quill["stylePrompt"])  # surrounding text survives
        self.assertEqual(quill["title"], "Waltz")
        self.assertEqual(quill["instruments"][:2], ["Cello", "Upright Bass"])
        self.assertNotIn("  ", quill["stylePrompt"])
        self.assertNotIn(" ,", quill["stylePrompt"])

    def test_scrubber_phrase_boundaries_and_cleanup(self):
        scrub = bs.ArtistScrubber(["Zephyrine Vale", "Tobias Quillon"]).scrub
        self.assertEqual(scrub("Voices like Zephyrine Vale, warm"), "Voices, warm")
        self.assertEqual(scrub("zephyrine   VALE-style pads over drums"), "pads over drums")
        self.assertEqual(scrub("Tobias Quillons stays"), "Tobias Quillons stays")  # no partial-word hit
        self.assertEqual(scrub("Plain text"), "Plain text")
        self.assertEqual(scrub("(Tobias Quillon) and Zephyrine Vale"), "")

    def test_generic_single_words_are_not_scrubbed(self):
        scrub = bs.ArtistScrubber(["Soul", "Sun", "Quillfeather"]).scrub
        self.assertEqual(scrub("soul and sun"), "soul and sun")
        self.assertEqual(scrub("a quillfeather solo"), "a solo")

    # 5 ---------------------------------------------------------------
    def test_safe_js_escaping(self):
        _, out = self.run_build()
        for name in ("catalog.js", "playable.js"):
            text = (out / name).read_text(encoding="utf-8")
            self.assertNotIn("</script>", text)
            self.assertNotIn("<!--", text)
            self.assertNotIn("<", text.split("\n", 1)[1])
            self.assertNotIn(">", text.split("\n", 1)[1])
        text = (out / "playable.js").read_text(encoding="utf-8")
        self.assertIn("\\u003c/script\\u003e", text)
        self.assertIn("\\u003c!--", text)
        self.assertIn("\\u0026", text)
        _, playable = self.load(out)
        self.assertIn("</script>", playable["quill-ember"]["stylePrompt"])  # round-trips through JS

    def test_js_literal_escapes_line_separators(self):
        out = bs.js_literal({"k": "a\u2028b\u2029c<d>&e"})
        for raw in ("\u2028", "\u2029", "<", ">", "&"):
            self.assertNotIn(raw, out)
        self.assertEqual(json.loads(out), {"k": "a\u2028b\u2029c<d>&e"})

    def test_output_encoding_is_utf8_lf_no_bom(self):
        _, out = self.run_build()
        for name in ("catalog.js", "playable.js"):
            data = (out / name).read_bytes()
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(b"\r", data)
            self.assertTrue(data.endswith(b";\n"))
            data.decode("utf-8")
        self.assertIn("Hollow–Crest Choir", (out / "catalog.js").read_text(encoding="utf-8"))  # not \u-escaped

    # 6 ---------------------------------------------------------------
    def test_deterministic_output(self):
        _, out1 = self.run_build("out1")
        _, out2 = self.run_build("out2")
        for name in ("catalog.js", "playable.js"):
            self.assertEqual((out1 / name).read_bytes(), (out2 / name).read_bytes())

    # 7 ---------------------------------------------------------------
    def test_missing_ledger_is_graceful(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            summary, out = self.run_build(ledger=self.tmp / "does-not-exist.jsonl")
        self.assertEqual(summary["playableBands"], 0)
        self.assertEqual(summary["totalClips"], 0)
        self.assertEqual(summary["unmatchedLedgerRows"], 0)
        self.assertIn("ledger not found", buf.getvalue())
        catalog, playable = self.load(out)
        self.assertEqual(playable, {})
        self.assertEqual(catalog["stats"]["totalBands"], 4)
        self.assertEqual([b["bandName"] for b in catalog["bands"]][:1], ["D'Artagnan's Echo"])

    # Releases --------------------------------------------------------
    def write_releases(self, mapping, path=None):
        path = path or (self.tmp / "releases.json")
        path.write_text(json.dumps({"schema_version": 2, "releases": mapping}), encoding="utf-8")
        return path

    @staticmethod
    def release_track(*uuids, updated_at="2026-12-03T10:00:00Z", title="Release Title"):
        return {
            "title": title,
            "suno_url": f"https://suno.com/song/{uuids[0]}",
            "status": "generated",
            "updated_at": updated_at,
            "takes": [
                {"label": f"Take {i}", "suno_url": f"https://suno.com/song/{u}", "status": "generated"}
                for i, u in enumerate(uuids, 1)
            ],
        }

    def test_releases_add_playable_band_without_ledger_row(self):
        rel = self.write_releases(
            {"Moth Parade": {"ep:1": self.release_track(UUID_R1.upper(), UUID_R2, UUID_R1)}}
        )
        summary, out = self.run_build(releases=rel)
        catalog, playable = self.load(out)
        moth = playable["moth-parade"]
        self.assertEqual([c["id"] for c in moth["clips"]], [UUID_R1, UUID_R2])  # lowercased, deduped
        self.assertEqual(moth["timestamp"], "2026-12-03T10:00:00Z")
        self.assertIsNone(moth["clips"][0]["key"])
        self.assertEqual(catalog["stats"], {"totalBands": 4, "playableBands": 4, "totalClips": 6})
        self.assertEqual(summary["eligibleReleaseRows"], 1)
        self.assertEqual(catalog["bands"][0]["id"], "moth-parade")  # newest first

    def test_releases_keep_ledger_row_when_it_covers_release_clips(self):
        rel = self.write_releases(
            {"Quill & Ember": {"ep:1": self.release_track(UUID_A3, UUID_A2, updated_at="2027-01-01T00:00:00Z")}}
        )
        _, out = self.run_build(releases=rel)
        _, playable = self.load(out)
        quill = playable["quill-ember"]
        self.assertEqual([c["id"] for c in quill["clips"]], [UUID_A2, UUID_A3])  # ledger order kept
        self.assertEqual(quill["timestamp"], "2026-03-01T12:00:00Z")
        self.assertEqual(quill["clips"][0]["bpm"], 111.5)
        self.assertEqual(quill["clips"][0]["key"], "D minor")
        self.assertEqual(quill["clips"][0]["duration_s"], 201.25)

    def test_releases_update_ledger_band_and_reuse_clip_analysis(self):
        rel = self.write_releases(
            {"Quill & Ember": {"ep:1": self.release_track(UUID_A2, UUID_R1, updated_at="2027-01-01T00:00:00Z")}}
        )
        _, out = self.run_build(releases=rel)
        _, playable = self.load(out)
        quill = playable["quill-ember"]
        self.assertEqual([c["id"] for c in quill["clips"]], [UUID_A2, UUID_R1])
        self.assertEqual(quill["timestamp"], "2027-01-01T00:00:00Z")
        self.assertEqual(quill["clips"][0]["bpm"], 111.5)  # analysis reused from the ledger
        self.assertIsNone(quill["clips"][1]["bpm"])

    def test_releases_match_exact_file_name_never_bare_band_name(self):
        (self.repo / "Moth Parade (1700000000000)").write_text(
            profile("Dust Carnival II", "Moth Parade", "Krellan Voss", "Second pressing.", "Style."),
            encoding="utf-8",
        )
        rel = self.write_releases(
            {
                "Moth Parade (1700000000000)": {"ep:1": self.release_track(UUID_R2)},
                "Moth Parade Imposter": {"ep:1": self.release_track(UUID_R1)},  # no such file
            }
        )
        summary, out = self.run_build(releases=rel)
        _, playable = self.load(out)
        self.assertEqual([c["id"] for c in playable["moth-parade-2"]["clips"]], [UUID_R2])
        self.assertNotIn("moth-parade", playable)
        self.assertEqual(summary["unmatchedReleaseKeys"], ["moth parade imposter"])

    def test_releases_fall_back_to_first_track_and_track_url(self):
        track = {"title": "T", "suno_url": f"https://suno.com/song/{UUID_R1}", "updated_at": "2026-12-01T00:00:00Z"}
        rel = self.write_releases(
            {
                "Moth Parade": {"ep:2": track},  # no ep:1, no takes[]: use first track's suno_url
                "Quill & Ember": {"ep:1": {"suno_url": "https://example.com/song/" + UUID_R2, "takes": []}},
            }
        )
        _, out = self.run_build(releases=rel)
        _, playable = self.load(out)
        self.assertEqual([c["id"] for c in playable["moth-parade"]["clips"]], [UUID_R1])
        self.assertEqual([c["id"] for c in playable["quill-ember"]["clips"]], [UUID_A2, UUID_A3])

    def test_releases_respect_allowlist(self):
        rel = self.write_releases({"Moth Parade": {"ep:1": self.release_track(UUID_R1, UUID_R2)}})
        allow = self.tmp / "allow.txt"
        allow.write_text(f"{UUID_R2}\n", encoding="utf-8")
        _, out = self.run_build(releases=rel, allowlist=allow)
        _, playable = self.load(out)
        self.assertEqual([c["id"] for c in playable["moth-parade"]["clips"]], [UUID_R2])
        allow.write_text(f"{UUID_H1}\n", encoding="utf-8")
        _, out = self.run_build("out2", releases=rel, allowlist=allow)
        _, playable = self.load(out)
        self.assertNotIn("moth-parade", playable)

    def test_releases_default_path_autoload_and_missing_fallback(self):
        baseline, out0 = self.run_build("base")  # no releases file in the repo
        self.assertEqual(baseline["eligibleReleaseRows"], 0)
        (self.repo / "releases").mkdir()
        self.write_releases(
            {"Moth Parade": {"ep:1": self.release_track(UUID_R1)}}, self.repo / "releases" / "suno_releases.json"
        )
        summary, out = self.run_build("auto")
        self.assertEqual(summary["eligibleReleaseRows"], 1)
        self.assertIn("moth-parade", self.load(out)[1])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            _, out2 = self.run_build("missing", releases=self.tmp / "nope.json")
        self.assertIn("releases file not found", buf.getvalue())
        self.assertNotIn("moth-parade", self.load(out2)[1])
        self.assertEqual((out0 / "playable.js").read_bytes(), (out2 / "playable.js").read_bytes())

    def test_releases_output_is_deterministic_and_malformed_file_is_ignored(self):
        rel = self.write_releases({"Moth Parade": {"ep:1": self.release_track(UUID_R1, UUID_R2)}})
        _, o1 = self.run_build("d1", releases=rel)
        _, o2 = self.run_build("d2", releases=rel)
        self.assertEqual((o1 / "playable.js").read_bytes(), (o2 / "playable.js").read_bytes())
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        summary, _ = self.run_build("d3", releases=bad)
        self.assertEqual(summary["eligibleReleaseRows"], 0)

    def test_cli_releases_flag(self):
        rel = self.write_releases({"Moth Parade": {"ep:1": self.release_track(UUID_R1)}})
        out = self.tmp / "cli-rel"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = bs.main(
                ["--repo", str(self.repo), "--ledger", str(self.ledger), "--out-dir", str(out),
                 "--releases", str(rel)]
            )
            bad = bs.main(["--repo", str(self.repo), "--releases", str(self.tmp / "nope.json")])
        self.assertEqual(code, 0)
        self.assertEqual(bad, 2)
        self.assertIn("moth-parade", self.load(out)[1])

    # CLI -------------------------------------------------------------
    def test_cli_main_prints_summary_and_emits_json(self):
        out = self.tmp / "cli-out"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = bs.main(
                ["--repo", str(self.repo), "--ledger", str(self.ledger), "--out-dir", str(out), "--emit-json"]
            )
        self.assertEqual(code, 0)
        printed = buf.getvalue()
        for label in ("totalBands", "playableBands", "totalClips", "unmatchedLedgerRows"):
            self.assertIn(label, printed)
        catalog_json = json.loads((out / "catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(catalog_json["stats"]["playableBands"], 3)

    def test_cli_rejects_bad_repo(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(bs.main(["--repo", str(self.tmp / "nope")]), 2)


if __name__ == "__main__":
    unittest.main()
