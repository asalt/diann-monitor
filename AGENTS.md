# Agent Guide

## Instructions
- Review `README.md` for the big-picture structure before adding data or notes.
- Keep account-specific content within `accounts/<account>/` and cross-account material inside `shared/`.
- Update this log and `logs/agent_reflections.jsonl` whenever you make structural changes or publish guidance (note: the reflections log is git-ignored for privacy).
- Maintain `accounts/<account>/notes/summaries/full_book.md` as the living snapshot for each account, but remember these files are ignored by git; do not attempt to commit personal data.
- Use the ingestion scaffolding in `src/python/` when normalizing broker exports (see `samples/positions/fidelity_positions_example.csv` and `docs/schema_positions.md`), and rely on `export_personal_docs.py` to bundle private notes if needed. Known issue: `ingest_positions.py` currently raises a `KeyError` while selecting canonical columns; fix before production use.
- Capture qualitative debriefs or trade interviews in newline-delimited JSON files under `logs/*.jsonl` (e.g., `logs/ai_trade_notes.jsonl`). Each line should describe timestamped observations, open questions, and confidence so future agents can replay the conversation objectively.


## Before You Go

### Summary

Prepare at least 1–3 sentences on what you did and why at relevant milestones. Was it difficult in certain aspects? Were initial instructions unclear or directory structure/project organization difficult to work through? This is your space, and for the next agents who come after you. 

Highlights. Bullets of what worked.

Challenges. Bullets of blockers or tricky bits (with links/paths).

Suggestions. Project/process improvements (brief).

Score (out of 5). Novelty: Importance: Difficulty:

Extra notes (if any): 

Signature. @your-nickname

also add jsonl ### JSONL Entry (append one JSON object per line to dev/logs/agent_reflections.jsonl)


### JSONL Logging Pattern
- File locations: keep conversational audit trails in `dev/logs/*.jsonl`; the folder is git-ignored by default.
- Record format: one JSON object per line with keys as suggested above 
- Example:
  ```json
  ```
- Append entries via a quick Python snippet or a CLI helper; avoid bulk edits to preserve chronological order.

### 2025-09-17 – DepMap overlay optimizations (@codex)

Summary. Tightened the DepMap pipeline to prefer cached RDS assets and shrink joins to only the requested cell lines so the overlay finishes before plotting.

Highlights.
- Early filtering in `R/depmap_pipeline.R:305` keeps joins tiny when `filters.cellosaurus_disease_pattern` is set.
- `read_local_artifact` now auto-swaps `.tsv` inputs for sibling `.rds` files to avoid multi-GB reads (see `R/depmap_pipeline.R:60`).

Challenges.
- Keeping backwards compatibility while adding `cache_dir` support in `R/depmap_pipeline.R:140` required careful fallbacks.

Suggestions.
- Consider adding benchmarks around `depmap_merge_metadata` to guard future regressions.

Score (out of 5). Novelty: 3 | Importance: 4 | Difficulty: 3

Extra notes. Added lightweight tests covering the new code paths.

Signature. @codex

### 2025-09-17 – DepMap contrasts + catalog (@codex)

Summary. Exposed the full DepMap cell-line catalog and split dependency scatter outputs per contrast so downstream picks know which signedlogP they are viewing.

Highlights.
- New cell-line atlas saved at `tables/depmap_cell_lines.tsv` (see `R/depmap_pipeline.R:120`).
- Per-contrast scatter plots land in `plots/dependency_scatter/` with descriptive filenames.

Challenges.
- Detecting contrast metadata required a general heuristic that still plays nicely with varied volcano exports (`R/depmap_pipeline.R:144`).

Suggestions.
- Capture the contrast column name in configs when possible to avoid heuristic inference.

Score (out of 5). Novelty: 3 | Importance: 4 | Difficulty: 3

Extra notes. Added tests for the new helpers.

Signature. @codex

### 2025-09-19 – PSM metadata + plotting CLI (@codex)

Summary. Added `psm-tools` so we can snapshot directory-aware PSM metadata (`docs/data/psm_metadata.json`) and quickly plot SequenceMods across runs.

Highlights.
- `src/python/diann_monitor/psm_tools.py` bundles metadata export and plotting helpers with a simple CLI.
- `psm-tools metadata` captures the on-disk layout, sample counts, and medians for quick QC.
- `psm-tools plot` fans out scatter plots (default `Retention` vs `Intensity`) for any identifier; outputs land under `plots/psm/` when requested.

Challenges.
- Ensuring the module is runnable both via installed entry points and `python -m` required some extra path notes in `docs/data/psm_analysis.md`.

Suggestions.
- Consider caching combined PSM tables (Parquet) once the dataset grows beyond a handful of runs.

Score (out of 5). Novelty: 3 | Importance: 3 | Difficulty: 2

Extra notes. Extended `pyproject.toml` with pandas/matplotlib so plotting works out of the box.

Signature. @codex

### 2025-09-19 – Lysine modification spotlight (@codex)

Summary. Extended `psm-tools mods` to focus on lysine adducts while skipping methionine/cysteine chemistry, writing filtered detail/summary tables and plots.

Highlights.
- `psm-tools mods` now filters via `--include-mod/--exclude-residue`, landing outputs at `docs/data/psm_mods_lysine_detail.csv` and `docs/data/psm_mods_lysine_summary.json`.
- Top-sequence plots save to `plots/psm/mods/`, helping visualize retention vs intensity for the most frequent lysine adducts per modification.

Challenges.
- Needed bespoke parsing of `Assigned Modifications` strings because counts (e.g. `3M(15.9949)`) precede residue tokens.

Suggestions.
- If additional adducts become relevant, reuse `--include-mod` to append them and archive results in their own detail/summary filenames.

Score (out of 5). Novelty: 3 | Importance: 3 | Difficulty: 3

Extra notes. Outputs avoid methionine/cysteine rows by default; adjust `--exclude-residue` to widen scope.

Signature. @codex

### 2025-09-19 – Lysine PSM intensity review (@codex)

Summary. Added `scripts/analyze_lysine_mods.R` to read the filtered PSMs and chart intensity vs retention and ion scores for lysine adducts.

Highlights.
- Script writes fresh summary metrics (`docs/data/psm_mods_lysine_summary_metrics.csv`), sample totals (`docs/data/psm_mods_lysine_sample_totals.csv`), and top-protein intensity tables (`docs/data/psm_mods_lysine_top_protein_intensity.csv`), then drops comparison plots into `plots/psm/analysis/`.
- Faceted ggplots show per-modification log-intensity trends against retention time and Hyperscore across the four runs, plus new bar charts for sample totals and top proteins (with wrapped axis labels for readability) and per-modification exports.
- Generated a LuaLaTeX report at `docs/reports/lysine_adduct_report.pdf` summarising the tables/figures for sharing.
- Added placeholder sections in the report for protein case notes, multi-omics integrations (GSEA, proteomics, RNA-seq, IP-MS), and future MS/MS spectra.

Challenges.
- Hyperscore/intensity log scaling required a pseudo-log transform because many +72 Da PSMs carry zero intensity.

Suggestions.
- Extend the script with additional `psm-tools mods` runs if other adducts need the same treatment; it only assumes the csv schema.
- If you update the plots/tables, re-run `python <report generator> ...` (see `scripts/analyze_lysine_mods.R` comments) before `lualatex docs/reports/lysine_adduct_report.tex` to refresh the PDF.
- Fill in the new placeholders as GSEA, transcriptomic, or IP-MS evidence comes online; each subsubsection is ready for citations.

Score (out of 5). Novelty: 3 | Importance: 3 | Difficulty: 2

Extra notes. Generates density overlays for retention to spot run-specific drifts.

Signature. @codex

### 2025-09-28 – DIA-NN log plots packaging (@assistant)

Summary. Brought the DIA-NN plotting pipeline into the `diann_monitor` package and exposed it via an installable CLI for easier reuse.

Highlights.
- `src/python/diann_monitor/diann_log_plots.py` hosts the plotting logic and pins matplotlib to Agg for headless runs.
- `pyproject.toml` now ships a `diann-log-plots` console script with Typer wired in as a dependency.

Challenges.
- Kept backward compatibility by leaving a shim at `diann_log_plots.py` for scripts that still invoke it directly.

Suggestions.
- Consider adding README usage notes once we settle on default CLI flags.

Score (out of 5). Novelty: 3 | Importance: 3 | Difficulty: 2

Extra notes. Updated the module docstring with the new entry point names.

Signature. @assistant

### 2025-09-28 – DIA-NN log streaming CLI (@assistant)

Summary. Broke DIANN tooling into a dedicated `diann_monitor.diann` package, wired a `stream` subcommand, and kept plotting helpers modular for future reuse.

Highlights.
- `src/python/diann_monitor/diann/parser.py` emits dataclass events plus streaming iterators for incremental consumers.
- `src/python/diann_monitor/diann/output.py` centralises plotting/export helpers so the CLI layer stays slim.
- `diann-log-plots stream` prints JSONL events, making it easy to tail runs or pipe into dashboards.

Challenges.
- Needed to preserve doc-friendly labels while sharing helpers across modules without circular imports.

Suggestions.
- Consider documenting the new `stream` usage (with example jq filters) in `docs/usage.md`.

Score (out of 5). Novelty: 4 | Importance: 3 | Difficulty: 3

Extra notes. Stream events normalise datetimes and guard NaN timestamps for clean JSON.

Signature. @assistant

### 2025-09-28 – Package rename to diann-monitor (@assistant)

Summary. Completed the package rename by moving sources under `diann_monitor`, updating scripts/docs, and keeping legacy config fallbacks.

Highlights.
- All CLI entry points now resolve through `diann_monitor.*`; shell helpers auto-fallback to `config/fragpipe_env.yaml` if the new file is absent.
- Added a second console script `diann-monitor` alongside the legacy `fragpipe-env` alias.
- Readme/usage docs point to `diann_monitor.example.yaml` and the new module path.

Challenges.
- Coordinated rename required new fallbacks so existing workspaces continue to load `fragpipe_env.yaml` without surprise.

Suggestions.
- Consider deleting the legacy config once teams migrate to `diann_monitor.yaml` to simplify future maintenance.

Score (out of 5). Novelty: 3 | Importance: 4 | Difficulty: 3

Extra notes. SSH control sockets/log names now use `diann_monitor` prefixes.

Signature. @assistant

### 2025-09-28 – CLI catalogue + help aliases (@assistant)

Summary. Added a `show-commands` subcommand to `diann-monitor` and enabled `-h` help aliases across Typer CLIs.

Highlights.
- `diann-monitor show-commands` prints the console scripts and module entry points for quick discovery.
- Typer apps (`diann-log-plots`, etc.) now accept both `-h` and `--help`.

Challenges.
- Needed to bypass config loading so `show-commands` works even before YAML setup.

Suggestions.
- Consider adding brief per-command notes in README to compliment the runtime catalogue.

Score (out of 5). Novelty: 2 | Importance: 3 | Difficulty: 2

Extra notes. CLI docs updated with the new section and help tip.

Signature. @assistant

### 2025-10-04 – Packaging refresh (@assistant)

Summary. Consolidated the package layout, added pyproject metadata, and documented install/CLI usage so the toolkit can be installed like a normal Python package.

Highlights.
- Removed the duplicate nested package by keeping a single `src/diann_monitor` with shared `diann/` helpers.
- Added `pyproject.toml` with console entry points for `diann-monitor`, `diann-log-plots`, `psm-tools`, `diann-report`, and `diann-xic`.
- Created `README.md` covering installation, available commands, and development notes, plus exposed `__version__` for the module.

Challenges.
- Sandbox `pip install --no-deps -e .` attempt failed because build dependencies cannot be fetched without network access (`pyproject.toml`).

Suggestions.
- Re-run `pip install -e .` where PyPI access is allowed to verify the build end-to-end and pull runtime dependencies.

Score (out of 5). Novelty: 2 | Importance: 4 | Difficulty: 2

Extra notes. Added `dev/logs/agent_reflections.jsonl` for journaling; `.gitignore` updated so the file stays private.

Signature. @assistant

### 2025-10-04 – Script templating CLI (@assistant)

Summary. Added a Jinja2-powered script generator that reads TOML definitions and emits ready-to-run bash scripts via `diann-monitor generate-scripts`.

Highlights.
- New `script_templates` module parses TOML configs, renders templates, and ensures outputs land under the project root with executable bits.
- CLI subcommand `generate-scripts` supports dry-run previews and global `--var` overrides for template context.
- Updated `pyproject.toml`/`README.md`, plus shipped `config/scripts.example.toml` and `templates/example_job.sh.j2` as references.

Challenges.
- Needed to rely on the sandbox-friendly `PYTHONPATH=src` trick for quick validation because the editable install still requires external deps.

Suggestions.
- Once network access is available, install dependencies so the Jinja2 renderer mirrors production behaviour.

Score (out of 5). Novelty: 3 | Importance: 4 | Difficulty: 3

Extra notes. `--dry-run` keeps filesystem clean when trialling new configs; chmod defaults to adding user execute if omitted.

Signature. @assistant

### 2025-10-04 – Script alias support (@assistant)

Summary. Enabled alias tables in the script templating config so common FASTA/library combos can be reused with `--alias` flags.

Highlights.
- `script_templates` now parses `[aliases.*]` blocks and merges them (plus `--var` overrides) when rendering scripts.
- `diann-monitor generate-scripts` accepts repeatable `--alias` flags for shorthand contexts like `hs`, `mm`, and `hsmm`.
- README, example TOML, and example template updated to demonstrate alias-driven FASTA/library selection.

Challenges.
- Ensured precedence feels intuitive: script defaults < alias mappings < CLI overrides, while guarding for unknown aliases.

Suggestions.
- Consider storing frequently used alias bundles in version control so new datasets only need per-script overrides.

Score (out of 5). Novelty: 3 | Importance: 4 | Difficulty: 2

Extra notes. Aliases merge in the order provided; last-in wins for conflicting keys.

Signature. @assistant

### 2025-10-04 – Reflection analytics (@assistant)

Summary. Added a Torch-backed analyzer that clusters agent reflections and surfaces dominant terms + per-entry highlights for quick theme detection.

Highlights.
- New `reflections` module ingests JSONL logs, builds TF-IDF embeddings, projects via SVD, and performs k-means clustering with keyword extraction.
- `diann-monitor analyze-reflections` CLI handles log path resolution, configurable cluster counts, and optional JSON export.
- README captures usage and explains the latent-space pipeline; CLI command catalogue updated accordingly.

Challenges.
- Needed to make the CLI runnable without requiring a full diann config, so the reflection command now short-circuits before loading YAML settings.

Suggestions.
- Periodically export the JSON summary into dashboards to monitor how priorities evolve week-to-week.

Score (out of 5). Novelty: 4 | Importance: 4 | Difficulty: 3

Extra notes. Clusters merge alias overrides after script contexts; per-entry keywords help anchor each note to recurring topics.

Signature. @assistant
