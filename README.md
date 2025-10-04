# diann-monitor

Command line tools for synchronising DIA-NN workspaces, parsing log files, and building quick-turn summaries from report/XIC/PSM exports.

## Installation

```bash
pip install diann-monitor
```

For local development use editable installs:

```bash
pip install --no-deps -e .
```

The project targets Python 3.9+.

## Available commands

- `diann-monitor`: manage rsync sync/pull cycles and execute FragPipe/DIA-NN commands on a remote host.
- `diann-log-plots`: parse DIA-NN log files, stream JSON events, and render progress plots/CSV exports.
- `diann-report`: summarise DIA-NN main report parquet exports.
- `diann-xic`: summarise DIA-NN chromatogram parquet exports.
- `psm-tools`: inspect FragPipe PSM exports, capture metadata, and generate targeted plots.
- `fragpipe-env`: legacy alias for `diann-monitor`.
- `diann-monitor generate-scripts`: render bash scripts from Jinja2 templates driven by TOML configs.
- `diann-monitor analyze-reflections`: cluster agent reflections JSONL logs to surface recurring themes.

Each CLI supports `--help` for usage details.

## Project layout

Source code lives under `src/diann_monitor/`, including the `diann` helpers shared by multiple CLIs. Logs and agent reflections stay in `logs/`.

## Development notes

- Update `pyproject.toml` when adding new dependencies or console entry points.
- Keep Typer apps exportable via module execution (e.g. `python -m diann_monitor.diann_log_plots`).
- Prefer appending to JSONL logs rather than rewriting them to preserve history.

## Script generation with TOML + Jinja2

Define script renders in `config/scripts.toml` (or pass `--scripts-config`):

```toml
[aliases.hs]
fasta = "inputs/human.fasta"
library = "libraries/human.speclib"

[[scripts]]
name = "run_pipeline"
template = "templates/pipeline.sh.j2"
output = "scripts/run_pipeline.sh"
chmod = "755"
context = { sample = "SampleA", threads = 16 }
```

Then render the scripts:

```bash
diann-monitor generate-scripts --scripts-config config/scripts.toml --alias hs --var project=novel_run
```

The `--alias` flag merges predefined context maps (e.g., `hs` for a human FASTA/library), while `--var` injects ad-hoc `KEY=VALUE` overrides. Use `--dry-run` to preview without writing files.

## Reflection analytics

Generate thematic clusters from the running `dev/logs/agent_reflections.jsonl` journal:

```bash
diann-monitor analyze-reflections --log dev/logs/agent_reflections.jsonl --clusters 3 --export dev/logs/reflection_summary.json
```

The tool projects each entry into a low-dimensional latent space (Torch-backed TF-IDF + SVD), runs k-means to group similar notes, and prints the dominant terms per cluster alongside per-entry highlights. Supplying `--export` writes the raw JSON summary for dashboards or follow-up analysis.
