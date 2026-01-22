# MCP integrataed FPL Optimizer

A Python-based Fantasy Premier League (FPL) optimization and decision-support system that combines:
- deterministic squad optimization
- lightweight predictive modeling
- MCP (Model Context Protocol) tools for interactive analysis

The project is designed for **FPL managers**, **developers**, and **agent-based systems** who want reproducible, explainable, and extensible decision-making for squad building and point chasing.

---

## Overview

The FPL Optimizer (fpl_optimizer_v3.p) builds optimal squads and provides player-level insights using:
- official FPL data (players, teams, fixtures, prices)
- short-term (horizon) projections (e.g. next 4–6 gameweeks)
- rule-constrained optimization
- MCP tools for structured querying, analysis and comparisons

The system supports **CLI execution** for batch optimization and an **MCP server** for interactive or agent-driven usage.

---

## Key Features

- Optimal 15-man squad construction under official FPL rules
- Short-term expected points projection
- Captaincy analysis
- Low-ownership - differential analysis
- Player-to-player comparison tools
- Team snapshot and transfer-aware logic
- Aggressive caching to minimize API calls and compute cost

---

## Installation

### Prerequisites
- Python **3.9+**
- Internet access (for FPL endpoints)
- macOS, Linux, or Windows

### Setup (recommended)

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .\.venv\Scripts\Activate.ps1
pip install -U pip
pip install -r requirements.txt
```

### Setup (uv package manager alternative)

If you use `uv` (recommended for faster, reproducible installs), you can create the same `.venv` and install dependencies using the lockfile (`uv.lock`) and `pyproject.toml`.

#### Install uv (once)
Follow the official installation instructions for your OS, or install via pip:
```bash
pip install uv
```
Create a `requirements.txt` file, 
```bash
uv venv .venv
source .venv/bin/activate  # Windows: .\.venv\Scripts\Activate.ps1
uv add -r requirements.txt
```


## CLI Usage (Optimizer)

### Run a standard optimization
```bash
python fpl_optimizer_v3.py --horizon 6 --budget 100.0
````

### Key flags

* `--horizon INT`
  Number of future gameweeks to project.
  **Default:** 6 (used consistently across optimizer and MCP tools).

* `--budget FLOAT`
  Total squad budget in millions (default FPL budget: `100.0`).

* `--threads INT`
  Number of parallel threads for data fetching and preprocessing.

### Outputs

Optimizer artifacts are written to:

* `./output/` — optimized squads (CSV) and human-readable summaries
* Cached data is stored under:

  * `./cache/`
  * `./.cache_fpl/`

These caches significantly reduce repeated API calls and improve runtime.

---

## MCP Server Usage

The project includes an MCP (Model Context Protocol) server that exposes structured, decision-oriented tools built on top of the optimizer logic.

This enables:

* interactive usage
* agent-based querying
* UI or orchestration-layer integration

### Start the MCP server

From the project root:

```bash
python mcp/mcp_fpl.py
```

---

### MCP configuration

Relevant files:

* `.mcp.json` — MCP configuration
* `mcp/mcp_fpl.py` — MCP server entrypoint and tool definitions

When registering this project with an MCP-compatible client, point the command to:

```bash
python mcp/mcp_fpl.py
```

<!-- ---

## MCP Tools

The MCP server exposes the following tools:

- `player_lookup` — Resolve player names to canonical FPL player IDs
- `differential_picks` — Identify low-ownership, high-upside players over a short horizon
- `compare_players` — Compare two players using recent performance and forward projections
- `optimize_squad` — Generate an optimized 15-man squad under FPL constraints
- `captaincy_picks` — Rank captain and vice-captain options for the upcoming gameweek -->

---

<!-- ## Data & Caching

To minimize API calls and improve performance, the project caches data aggressively.

Key cached artifacts:

* `fpl_data_cache.json` — bootstrap, fixtures, derived summaries
* `./cache/` and `./.cache_fpl/` — endpoint responses
* `fpl_real_data.parquet` — optional processed dataset for analysis

If you encounter stale data during development, you can safely delete:

* `fpl_data_cache.json`
* `cache/`
* `.cache_fpl/`

They will be rebuilt automatically.

--- -->

## API Keys (Claude) – Optional

Claude may be used in some environments, but:

* **No API keys are required** for CLI or MCP usage
* No `.env` file is required
* Claude configuration may be resolved via a local `.claude/` directory depending on your setup

All optimizer and MCP functionality works without any external LLM dependency.

---
