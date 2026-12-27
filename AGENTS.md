# Project Agent Rules (Fictional-Bands)

> Inherits the global NEXUS L1–L6 Constitution from [`nexus-swarm-core/AGENTS.base.md`](https://github.com/jezehelfranca-svg/nexus-swarm-core/blob/main/AGENTS.base.md).
> Global Plugin / Skills: `nexus-swarm-core` (`multi-model-advisor`, `nexus-sob-gate`, `nexus-attach`).
> Core Swarm Rule: *"Swarm only work that splits into non-colliding lanes, and let a separate verifier check every claim."*

## Default NEXUS Activation Tier
- **Default Tier:** `Tier 1` (override any task explicitly with `[Tier 1]`, `[Tier 2]`, or `[Tier 3]`).
- **Tier 1 (Routine Fixes):** Native Antigravity `/swarm` (Gemini 4 Neon + Hydrogen + Carbon) — 0 external MCP quota burn.
- **Tier 2 (New Features / Schema Changes):** Pre-split `claude-advisor` (`claude_advise`, Sage/Judge) + `@verifier` with `codex-worker` (`sandbox: "read-only"`, Guardian).
- **Tier 3 (New Projects / Major Architecture):** Full 4-archetype SOB deliberation + GATO Alignment Scorecard via `nexus-sob-gate` before L4 lane decomposition.

## Repository Purpose & Completion Mission
- **Purpose:** Catalog of **2,984 original fictional bands** (`13,956` tracks: `8,952` EP + `5,004` 2026 Expansion) powering **two separate web apps** on GCP project `gen-lang-client-0740635133` (`FUTUREMUSIC`):
  - **Suno Listening Showcase (`docs/`):** https://fictional-bands-suno.web.app (Firebase Hosting)
  - **Full Archive (`archive/`):** https://fictional-bands-archive-211069753413.us-west1.run.app (Cloud Run `us-west1` + Firestore Enterprise DB `fictional-bands-db`)
- **What We Have to Complete:** Systematically generate real playable Suno audio (starting with `ep:1`, 2 takes/track) for all remaining ungenerated bands until **`2,984 / 2,984`** are completed (baseline: `309 / 2,984`, `2,675` remaining), capture verified working style prompts & keywords, and keep both web sites in sync.
- **Full Step-by-Step Runbook:** Read [`AGENT_INSTRUCTIONS.md`](AGENT_INSTRUCTIONS.md) before selecting, rendering, importing, or deploying a batch.

## Suggested Non-Colliding RBAC Worker Lanes

| Lane | Owned Paths (RBAC) | Verification Command |
| :--- | :--- | :--- |
| `#1` Band Profiles (read-only unless adding a band) | Root band profile files (excl. `.md`, code, config) | Verify parser coverage without modifying existing profiles |
| `#2` Showcase Site (`fictional-bands-suno`) | `docs/**`, `tools/build_showcase.py`, `tools/update_and_deploy_showcase.ps1`, `tests/test_build_showcase.py` | `python3 -m unittest tests/test_build_showcase.py` |
| `#3` Full Archive & Suno Registry | `archive/**`, `releases/suno_releases.json`, `tools/build_database.py`, `tools/import_suno_showcase.py`, `tools/record_suno.py`, `tools/site_template.html`, `tests/test_build_database.py` | `python3 tools/build_database.py && python3 -m unittest discover -s tests -v` |
| `#4` Cloud Run & Firebase Sync | `server.mjs`, `web/**`, `firestore.rules`, `firebase-blueprint.json`, `package.json`, `package-lock.json`, `.gcloudignore` | `node --check server.mjs`, `npm run build:firebase`, rules audit `>= 4/5` |
| `#5` Documentation & Workflows | `AGENT_INSTRUCTIONS.md`, `AGENTS.md`, `README.md`, `.github/workflows/**`, `.gitignore` | Validate markdown, workflow YAML, & 0 `.md` scanner leaks |

## Project-Specific Guardrails
- Workers **MUST NOT** edit files outside their assigned RBAC lane. Escalate cross-lane dependencies via `[question]` to `@coordinator`.
- **Never fabricate Suno URLs** — run a `SUNO_MCP` / local runner capability pre-flight before promising audio rendering.
- **Strict `docs/` vs `archive/` isolation** — never write Archive builds into `docs/`.
- **Never overwrite root band files** or trigger `tools/update_song_titles.py` (`.github/workflows/update-song-titles.yml` is `workflow_dispatch:` manual-only).
- **Always disambiguate homonyms** via `tools/import_suno_showcase.py` (never match `playable.js` by bare band name).
- **Cloud & Firestore safety:** Never touch `(default)` DB or unrelated `FUTUREMUSIC` services; use `gcloud` (not `firebase` CLI) with `--project="gen-lang-client-0740635133" --billing-project="gen-lang-client-0740635133"`; release audited rules only to `cloud.firestore/fictional-bands-db`.
- Use isolated `git worktree` copies whenever parallel edits risk overlapping builds or shared configs.
- External MCP servers (`claude-advisor`, `codex-worker`) stay idle unless triggered by Tier 2/3 or explicit user request. On rate-limit or `Killed` state, pause immediately and fall back to native Gemini 4 tiers (no retry loops).
