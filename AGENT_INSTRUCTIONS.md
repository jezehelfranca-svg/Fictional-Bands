# Agent Instructions — Fictional-Bands Completion & Dual-Site Runbook

> **Universal instruction guide** for any AI agent (Antigravity, Claude Code, Codex, Gemini CLI, local Desktop agent with `SUNO_MCP`, or human contributor) working in `jezehelfranca-svg/Fictional-Bands`.
> For swarm coordination tiers and RBAC lane rules, also read [`AGENTS.md`](AGENTS.md).

---

## 1. Purpose of This Repository & What Has to Be Completed

**Fictional-Bands** is a creative catalog and genre-DNA encyclopedia of **2,984 original fictional bands** (`13,956` written tracks: `8,952` Original EP + `5,004` 2026 Expansion). Each root-level profile file holds a complete dossier: genre DNA ingredients, BPM, era, theme, mood/vibe, central instruments, harmony/production notes, lore, track descriptions, and a Suno style prompt.

### The Completion Mission (What We Have to Complete)
1. **Generate real, playable Suno audio for every remaining ungenerated band** until **all `2,984 / 2,984` bands** have verified playable recordings (starting with `ep:1`, **2 takes per track**, and optionally expanding to remaining EP and 2026 Expansion tracks).
2. **Capture the actual working style prompts & keywords** that succeed when manually curated/verified in Suno, so the archive tracks which style tags actually produce strong audio rather than guessing.
3. **Keep both live archive web sites synchronized and accurate** after every batch:
   - **Suno Listening Showcase:** https://fictional-bands-suno.web.app (served from `docs/`)
   - **Full Fictional-Bands Archive:** https://fictional-bands-archive-211069753413.us-west1.run.app (served from `archive/` via Cloud Run + Firestore)

### Current Baseline Snapshot (Dec 27, 2026)

| Category | Count | Notes |
| :--- | :---: | :--- |
| Total root band profiles | **`2,984`** | `13,956` total tracks (`8,952` EP + `5,004` 2026 Expansion) |
| Already generated in Suno | **`309`** (`10.4%`) | `309` `ep:1` tracks / **`618`** embeddable Suno takes (`2` takes each) |
| **Remaining to complete** | **`2,675`** (`89.6%`) | Goal: reach `2,984 / 2,984` |
| — Clean, unique-name Showcase-ready candidates | `2,344` | Unique band name, valid `ep:1`, `sunoPrompt` 180–950 chars, BPM 40–210, zero FFO artist-name leaks |
| — Duplicate-name homonym family files | `120` | Timestamped variants (e.g., `Band (179xxxxxxxxxx)`) — require exact filename disambiguation |
| — Profiles with `sunoPrompt > 1,000` chars | `~122` | Must be tightened to `<= 1,000` chars before calling Suno |
| — Non-standard band-name header profiles | `25` | Parsed by `tools/build_database.py`, skipped by `tools/build_showcase.py` until header matches |
| Unmerged feature branches with extra clips | `2` branches | `claude/great-euler-0aw7ar` (6 clips) & `claude/great-euler-mmwsnc` (2 clips) — merge only if requested |

---

## 2. Dual-Site Architecture & Strict Directory Ownership

Both web sites share GCP/Firebase project **`gen-lang-client-0740635133`** (`FUTUREMUSIC`), **but own completely separate directories**:

| Path | Owner / Purpose | Build & Deploy Tooling |
| :--- | :--- | :--- |
| Root-level band files (`2,984` files) | **Read-only source of truth** (1 file per band; includes 15 dot-containing band names like `St. Jude’s Arcade`) | Never overwrite unless explicitly adding a brand-new band |
| `docs/` | **Suno Listening Showcase** (`https://fictional-bands-suno.web.app`, Firebase Hosting site `fictional-bands-suno`, plus `docs/podcasts/` & `docs/COMPOSITION_WORKFLOW.md`) | `tools/build_showcase.py` + `tools/update_and_deploy_showcase.ps1` |
| `archive/` | **Full Fictional-Bands Archive** (`https://fictional-bands-archive-211069753413.us-west1.run.app`, Cloud Run `us-west1` + isolated Firestore Enterprise DB `fictional-bands-db`) | `tools/build_database.py` + `npm run build:firebase` + `server.mjs` |
| `releases/suno_releases.json` | Canonical **`schema_version: 2`** release registry (`takes[]`, max 4 per track, deterministic sorted JSON) | `tools/record_suno.py` & `tools/import_suno_showcase.py` |
| `web/firebase-client.js`, `firestore.rules`, `firebase-blueprint.json` | Live Google Sign-In + Firestore sync overlay for `archive/` (`fictional-bands-db` only) | `npm run build:firebase` → `archive/data/firebase-sync.js` |

**Layered Suno data precedence** (lowest → highest):
1. `docs/data/playable.js` (imported non-destructively via `tools/import_suno_showcase.py`)
2. `generated/**/arrangement.json` (+ sibling `suno_style.txt`)
3. `releases/suno_releases.json` (repo-bundled into `archive/data/index.js` — \$0.00 Firestore cost)
4. Firestore `fictional-bands-db` (`/sunoReleases/{releaseId}` — user's live edits, approvals, & curated working keywords)

---

## 3. Hard Guardrails (Non-Negotiable Rules)

1. **Never fabricate Suno URLs or placeholder tracks.** Only record real playable `https://suno.com/song/<uuid>` URLs produced by Suno (prefer canonical `/song/<uuid>` over `/s/` shortlinks so inline player embeds work).
2. **Run a capability pre-flight before promising audio generation.** Check whether `SUNO_MCP` (`account-usage`, `audio-create`, `audio-wait`) or the local Windows `Genre-Fusion-Lab` runner (`D:\Applications\Genre-Fusion-Lab\output\automation-ledger.jsonl`) is attached. If running in a headless remote VM without Suno access, **stop cleanly after selecting/packaging the batch** and tell the user what needs to be run locally.
3. **Never write Archive files into `docs/`.** `docs/` belongs exclusively to `fictional-bands-suno.web.app`. Writing Archive output into `docs/` clobbers the Showcase and exposes `.firebaserc` / `podcasts/` on Cloud Run.
4. **Never overwrite root band profiles or run `tools/update_song_titles.py` automatically.** `.github/workflows/update-song-titles.yml` is intentionally `workflow_dispatch:` (manual-only) so pushes cannot trigger a catalog-wide rewrite.
5. **Never match `docs/data/playable.js` by bare band name.** Always use `tools/import_suno_showcase.py`, which disambiguates homonyms strictly by `(bandName, genreName, ep:1 title, sunoPrompt)` and fails fast on ambiguity.
6. **Never include real artist names (`For Fans Of`)** in Suno style prompts or lyrics (Suno rejects artist references; `tools/build_showcase.py` scrubs them automatically).
7. **Cloud & Firestore safety:**
   - Never touch the `(default)` Firestore database or any unrelated service in `gen-lang-client-0740635133`.
   - Never use the `firebase` CLI for Cloud Run or Firestore rules; use `gcloud` (`gcloud alpha run deploy` / `gcloud alpha firebase security-rules release`) with `--project="gen-lang-client-0740635133" --billing-project="gen-lang-client-0740635133" --quiet`.
   - Any edit to `firestore.rules` must be independently audited (`>= 4/5`) before releasing to `cloud.firestore/fictional-bands-db` only.
8. **Markdown safety note:** Avoid copying the exact 3-word band-name label string verbatim into root-level `.md` documentation files, because `tools/build_showcase.py` filters root files by searching for that header marker.

---

## 4. Step-by-Step Playbook: Completing a Suno Batch (10 / 25 / 50 Bands)

### Phase 1 — Sync & Pre-Flight
```bash
git pull --ff-only origin main
git status -s
```
- Confirm `SUNO_MCP` is connected and inspect credits & allowed models via `account-usage` (each `audio-create` call produces **2 takes** — e.g., 50 bands = 50 calls / 100 takes).
- Verify whether the Windows ledger (`D:\Applications\Genre-Fusion-Lab\output\automation-ledger.jsonl`) or direct `SUNO_MCP` recording is being used.

### Phase 2 — Select the Next Ungenerated Batch
Pick bands that are **not** yet in `releases/suno_releases.json` (defaulting to `ep:1`), unique-named, Showcase-compatible, under Suno's `1,000`-char style prompt cap, and free of `For Fans Of` artist-name leaks:

```bash
python3 - <<'PY'
import json
from collections import Counter, defaultdict
from pathlib import Path
from tools.build_database import discover_band_files, parse_profile
from tools.import_suno_showcase import _clean_showcase_title, _norm_key
import tools.build_showcase as bs

LIMIT = 50  # adjust batch size (e.g. 10, 25, 50)
root = Path('.')
reg = json.loads((root / 'releases' / 'suno_releases.json').read_text(encoding='utf-8'))['releases']
scanned = bs.scan_profiles(root)
profiles_list = scanned[0] if isinstance(scanned, tuple) else scanned
showcase_files = {p['file'] for p in profiles_list if isinstance(p, dict)}
recs = [parse_profile(p) for p in discover_band_files(root)]
name_counts = Counter(_norm_key(r['band']) for r in recs)

by_theme = defaultdict(list)
for r in recs:
    sp = (r['sunoPrompt'] or '').strip()
    if (
        r['file'] in reg or r['file'] not in showcase_files or not r['epTracks']
        or not (180 <= len(sp) <= 950) or r['bpmMid'] is None
        or not (40 <= r['bpmMid'] <= 210) or not r['vibe'] or not r['instruments']
        or name_counts[_norm_key(r['band'])] > 1
        or any(len(a.strip()) >= 5 and a.strip().casefold() in sp.casefold() for a in r['ffo'])
    ):
        continue
    bpm = r['bpmMid']
    bpm_bin = 'glacial' if bpm < 75 else ('mid' if bpm <= 114 else ('groove' if bpm <= 139 else 'fast'))
    by_theme[r['theme'] or 'other'].append((r, bpm_bin))

themes = sorted(by_theme, key=lambda t: -len(by_theme[t]))
for t in themes:
    by_theme[t].sort(key=lambda pair: (-int(bool(pair[0]['expansionTracks'])), -pair[0]['wordCount'], pair[0]['file']))

selected, used, bpm_cnt, era_cnt = [], set(), Counter(), Counter()
while len(selected) < LIMIT:
    progressed = False
    for t in themes:
        if len(selected) >= LIMIT:
            break
        cands = [p for p in by_theme[t][:40] if p[0]['file'] not in used]
        if not cands:
            continue
        r, bb = min(cands, key=lambda p: (bpm_cnt[p[1]], era_cnt[p[0]['era'] or 'Timeless'], -int(bool(p[0]['expansionTracks'])), -p[0]['wordCount']))
        selected.append(r)
        used.add(r['file'])
        bpm_cnt[bb] += 1
        era_cnt[r['era'] or 'Timeless'] += 1
        progressed = True
    if not progressed:
        break

for i, r in enumerate(selected, 1):
    title = _clean_showcase_title(r['epTracks'][0]['title'])
    print(f"{i:02d} | {r['file']} | {r['genre']} | {title} | {r['bpmMid']} BPM | {len(r['sunoPrompt'])}c")
PY
```

To build a structured arrangement scaffold (`suno_style.txt` + `suno_sections.txt` + `arrangement.json`) for any band before rendering:
```bash
python3 tools/compose_song.py --band "<Exact Root Filename>" --catalog ep --track 1 --mode suno
```
*(Add actual sung lyrics under section tags in `suno_sections.txt`, or use Suno's instrumental mode.)*

### Phase 3 — Generate Real Audio in Suno
For each selected track (using `SUNO_MCP` Custom mode — **never** combine `description` with `style`):
1. Map `title` (cleaned of prompt annotations like `(Technique: ...)`), `style` (`<= 1,000` chars, zero artist names), `negative_style`, `lyrics` (or `instrumental: true`), and a unique `idempotency_key`.
2. Call `audio-create` (returns 2 takes), then `audio-wait` (`until: "playable"`).
3. Capture both canonical `https://suno.com/song/<uuid>` URLs (**Take 1** and **Take 2**).
4. Run listen QA (`audio-analysis` + `audio-listen` → `audio-listen-wait`). Note whether the style prompt actually worked and which keywords produced the best result; retry with a revised prompt if a take clearly misses (max 2 failed rounds on the same issue before changing direction).

### Phase 4 — Record Releases & Working Prompt Keywords

- **Flow A — Direct CLI / `SUNO_MCP` recording into `releases/suno_releases.json`:**
  ```bash
  python3 tools/record_suno.py \
    --band "<Exact Root Filename>" --catalog ep --track 1 \
    --url "https://suno.com/song/<take1-uuid>" \
    --take-url "https://suno.com/song/<take2-uuid>" \
    --take-label "Take 1" --take-label "Take 2" \
    --notes "Batch summary / QA note"
  ```
  - **Working prompt signal policy:** Only pass `--style "<actual working prompt>"` and `--keywords "tag1, tag2"` (plus `--approved`) when you have **verified/curated** that the prompt/keywords actually worked in Suno. Leave `--style` empty on bulk uncurated imports so the archive's **`Curated Prompt` / green `✓` pills** remain a clean, high-signal metric.

- **Flow B — Windows `Genre-Fusion-Lab` ledger → Showcase import:**
  1. On Windows, run `tools/update_and_deploy_showcase.ps1` (rebuilds `docs/data/catalog.js` & `docs/data/playable.js` and deploys `fictional-bands-suno.web.app`).
  2. Commit/push `docs/data/playable.js` (or import from the live URL with `--extra-playable https://fictional-bands-suno.web.app/data/playable.js`):
     ```bash
     python3 tools/import_suno_showcase.py --playable docs/data/playable.js
     ```
     This performs a **non-destructive merge** (never overwrites existing `approved` status, curated `produced_style`, `working_keywords`, `notes`, or newer timestamps) and strictly disambiguates homonyms.

### Phase 5 — Rebuild & Deploy BOTH Web Sites

1. **Showcase (`docs/` → `https://fictional-bands-suno.web.app`):**
   - Run `tools/update_and_deploy_showcase.ps1` on Windows (or verify `docs/data/playable.js` and `docs/data/catalog.js` are rebuilt via `tools/build_showcase.py` when the ledger is available). Never overwrite `docs/` with `archive/`.
2. **Full Archive (`archive/` → `https://fictional-bands-archive-211069753413.us-west1.run.app`):**
   ```bash
   # Only if web/firebase-client.js changed:
   npm install --no-audit --no-fund && npm run build:firebase

   # Rebuild archive/ from root profiles + releases/suno_releases.json:
   python3 tools/build_database.py

   # Verify tests & server syntax:
   python3 -m unittest discover -s tests -v
   node --check server.mjs

   # Remove devDependencies before Cloud Run upload:
   npm prune --omit=dev

   # Deploy to Cloud Run (us-west1, BYOP):
   CLOUDSDK_CORE_INTERACTIVE_UX_STYLE=OFF gcloud alpha run deploy fictional-bands-archive \
     --project="gen-lang-client-0740635133" \
     --billing-project="gen-lang-client-0740635133" \
     --source . --no-build --base-image=nodejs22 --run-upload \
     --region="us-west1" --allow-unauthenticated \
     --labels=managed-by=antigravity --quiet

   # Confirm Ready: True and updated live count:
   gcloud run services describe fictional-bands-archive \
     --project="gen-lang-client-0740635133" \
     --billing-project="gen-lang-client-0740635133" \
     --region="us-west1" \
     --format="yaml(status.url,status.conditions)" --quiet
   curl -s https://fictional-bands-archive-211069753413.us-west1.run.app/data/catalog-summary.json | head -n 20
   ```
   *(If `firestore.rules` was modified, re-audit independently to `>= 4/5` and release ONLY to `cloud.firestore/fictional-bands-db` via `gcloud alpha firebase security-rules release`.)*

### Phase 6 — Commit & Push Cleanly
```bash
git status -s
git diff -- docs/    # verify only intended Showcase files changed
git add releases/suno_releases.json archive/   # plus docs/data/* if Showcase was updated
git commit -m "Record <N> new Suno bands (<total>/2984) and rebuild archive sites"
git push origin main
gh run list -R jezehelfranca-svg/Fictional-Bands --limit 5
```
Confirm **`Rebuild Fictional-Bands HTML database`** and **`Test Suno/MIDI song composer`** succeed, and **`Update fictional band song concepts`** did **not** trigger.

---

## 5. Handling Edge Cases Later in the Catalog
- **Duplicate-name homonyms (`120` files):** Always pass the exact root filename (including timestamp, e.g., `The Silicon Cradle (1796315484034)`) to `tools/record_suno.py --band`. When importing from `playable.js`, let `tools/import_suno_showcase.py` disambiguate strictly by `(bandName, genreName, ep:1 title, sunoPrompt)`.
- **Long style prompts (`> 1,000` chars, `~122` bands):** Condense to `<= 1,000` chars preserving genre DNA, BPM, instruments, and mood before sending to Suno. Store the condensed text only in `releases/suno_releases.json` / Firestore if curated — never edit the original root profile file.
- **Non-standard header files (`25` bands):** Included in `archive/` (`2,984`) and skipped by `tools/build_showcase.py` (`2,959`). Only standardize their header lines if the user explicitly asks to edit root profiles.
- **Multi-take & remaining album tracks:** `releases/suno_releases.json` supports up to `4` takes per track (`takes[]`, deduplicated by Suno UUID) and tracks `ep:1..N`, `expansion:1..N`, and `custom:<slug>`.

---

## 6. Definition of Done (Per Batch)
- [ ] Every recorded URL is a real, playable canonical `https://suno.com/song/<uuid>` link (no fabricated URLs, no `/s/` shortlinks unless noted external-only).
- [ ] Zero FFO artist-name leaks in submitted Suno prompts.
- [ ] Zero unintended edits to existing root band profile files and zero cross-contamination between `docs/` and `archive/`.
- [ ] `python3 -m unittest discover -s tests -v` passes 100% and `node --check server.mjs` exits 0.
- [ ] `archive/data/catalog-summary.json` (and live Cloud Run `/data/catalog-summary.json` + Showcase `docs/data/playable.js` when updated) reflect the exact new band & take totals.
- [ ] Changes committed & pushed to `origin/main` with green CI (`Rebuild Fictional-Bands HTML database` + `Test Suno/MIDI song composer`).
