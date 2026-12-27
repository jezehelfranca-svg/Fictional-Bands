# Fictional-Bands

A fictional artist and genre-DNA catalog with a **Suno-first composition workflow**. Every original band profile remains the source of truth; no profile migrations or Suno account credentials are required.

> **For AI Agents & Contributors:** Read [`AGENT_INSTRUCTIONS.md`](AGENT_INSTRUCTIONS.md) for the repository's completion mission (`2,984` bands), dual-site architecture (`docs/` Showcase vs `archive/` Cloud Run Archive), and step-by-step Suno batch & deployment runbook (see [`AGENTS.md`](AGENTS.md) for swarm RBAC lanes and guardrails).

## Generate a full-song Suno arrangement

Requires Python 3.10+ and no third-party packages.

```bash
python tools/compose_song.py --band "Ablation Cycle" --track 1 --mode suno
```

Output under `generated/ablation-cycle/<song>/`:

- `suno_style.txt` — existing band Suno style combined with full-song tempo, key, meter, and arrangement guidance.
- `suno_sections.txt` — structurally differentiated section tags for Suno's lyrics field. **Add your own sung lyrics beneath the tags**; generated tags are not finished vocal lyrics.
- `song_brief.txt` — source concept and instructions.
- `arrangement.json` — reproducible sections, bar counts, chord labels, provenance, seed, and fields for tracking an approved Suno generation.

For an editable five-track MIDI **composition sketch** alongside Suno files:

```bash
python tools/compose_song.py --band "Weather-Fault" --track 1 --mode both --key "C major" --tempo 108 --form rnb --seed 9
```

MIDI is a standard Type 1 file with a conductor/chord-marker track plus GM harmony, bass, melodic guide, and drum tracks. Import it into compatible DAWs or MIDI-compatible production workflows. **It is generated locally from deterministic harmonic/rhythm templates, not extracted from Suno or Google Flow.** MIDI does not encode real VST instruments, custom tabla samples, acoustic production, or finished vocals.

Use `--catalog ep` for the original EP instead of the expansion; `--track N` selects the song. `--form auto|pop|lofi|cinematic|progressive|rnb` chooses an arrangement; `--key auto` follows the band's documented harmonic mode (C major or C minor), and explicit keys override it. `--meter 4/4|5/4|7/8` sets time signature; `--seed` controls reproducible variation.

See [docs/COMPOSITION_WORKFLOW.md](docs/COMPOSITION_WORKFLOW.md) for DAW, Suno, and batch usage.

## Testing

```bash
python -m unittest discover -s tests -v
```

The existing `tools/update_song_titles.py` workflow remains separate and unchanged. Compositions are created only by explicitly running the new command. Generated outputs are gitignored until you choose to archive approved releases.

## HTML Database Site (`archive/`)

Browse, search, filter, and inspect all written band profiles in an offline-ready database generated under `archive/` (keeping `docs/` dedicated to the separate `fictional-bands-suno` Firebase Hosting Showcase):

- **Direct open (offline):** Open `archive/index.html` directly in any modern browser (uses chunked `data/chunks/*.js` script loading — no CORS issues on `file://`).
- **Local HTTP server:** `python3 -m http.server -d archive`
- **Cloud Run server:** `npm start` serves `archive/` with CSP, `ETag`, gzip, and dotfile protection.

Rebuild the site after adding or editing band profiles (requires Python 3.10+, stdlib only; original band files remain read-only):

```bash
python3 tools/build_database.py
```

Import playable Suno releases from the Showcase `docs/data/playable.js` into `releases/suno_releases.json` (homonym-safe, non-destructive merge):

```bash
python3 tools/import_suno_showcase.py --playable docs/data/playable.js
```

Export a single self-contained portable `.html` file (with all profiles embedded inline):

```bash
python3 tools/build_database.py --single-file generated/fictional-bands-database.html --no-docs
```

### Tracking New Suno Songs & Working Prompt Keywords

Generated and approved Suno URLs, the **actual produced Suno style prompt (`produced_style`)**, and **working style keywords (`working_keywords`)** are tracked in two ways (original band profile files stay untouched):

- **Live Cloud Sync (Firebase / Cloud Run):** On the deployed Cloud Run site (connected to the existing `FUTUREMUSIC` Firebase project `gen-lang-client-0740635133`, isolated Firestore Enterprise database `fictional-bands-db`), click **Sign in with Google** to save Suno URLs, actual produced style prompts (with a **Use Band Prompt** prefill button), and working keywords directly to Firestore.
- **Offline / Repo Registry (`releases/suno_releases.json`):** Stored outside the repo root so `tools/update_song_titles.py` never scans it.
  - **In the browser UI (offline):** Filter by **Not Generated Yet**, open a band's **Discography** tab, click **+ Add Suno URL**, paste the actual style prompt & keywords that worked in Suno, save, then click **Save Suno JSON** to update `releases/suno_releases.json`.
  - **From the CLI:**
    ```bash
    python3 tools/record_suno.py --band "Ablation Cycle" --catalog ep --track 1 \
      --url "https://suno.com/song/..." \
      --style "ambient djent, 110 bpm, ethereal vocals, glacial reverb" \
      --approved --notes "Final master" --rebuild
    ```
    Add `--keywords "ambient djent, glacial reverb"` to override auto-extracted tags, or import from `generated/**/arrangement.json` (plus sibling `suno_style.txt`) with:
    ```bash
    python3 tools/record_suno.py --sync-generated --rebuild
    ```
- **Automatic site rebuild:** Pushing changes to `releases/suno_releases.json`, `docs/data/playable.js`, or any band profile on `main` triggers `.github/workflows/build-database.yml`, which builds `archive/data/firebase-sync.js`, runs tests, imports Showcase releases, and commits updated `archive/` output automatically.

To rebuild the Firebase client bundle after editing `web/firebase-client.js`:

```bash
npm install && npm run build:firebase
```



