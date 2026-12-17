# knowpiler

[![Tests](https://github.com/Nittaany/knowpiler/actions/workflows/tests.yml/badge.svg)](https://github.com/Nittaany/knowpiler/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> knowpiler is a local-first Python CLI in active development that collects scattered engineering project evidence (codebases, READMEs, reports, slides, and notes) into a versioned manifest and compiles it toward canonical, evidence-linked Markdown knowledge files for LLM-driven career artifacts (BYOK via LiteLLM / Ollama). Currently implemented and verified: project collection, guided wizard, Manifest v3 with SHA-256 drift detection, BYOK credential vault, symlink-safe scanning, and defensive document conversion (**80 passing `pytest` tests**, **0 secret leaks**).

## Architecture

```text
Scattered Evidence (codebases, READMEs, PDFs, slides, notes)
        |
        v
Collection & Manifest v3 [Built]
        |
        v
Normalize & Semantic Compile [In Development]
        |
        v
Canonical PKB (Layers 0-3)
        |
        v
Downstream Projections (CV, GitHub, interview prep) [Planned]
```

- **Engine / Projections / Adapters split:** Core logic (`src/knowpiler/core/`) has zero UI imports and returns structured `Result`/`Problem` objects; `src/knowpiler/cli/` is a thin Typer + InquirerPy + Rich wrapper.
- **Evidence-first rule:** Preserve Level-2 engineering rationale (decisions, constraints, workflows) rather than raw README boilerplate; unsupported claims stay `[UNKNOWN]` and require human approval (design rule; enforcement arrives with `normalize` and `rewrite`).
- **Local-first storage:** Hidden `~/.knowpiler/` holds `config.toml` and `0600` `.env` credentials; visible `~/knowpiler-projects/` holds per-project manifests and outputs.

## Current Status (Built vs. In Development)

| Area | Commands / Modules | Status |
|---|---|---|
| Environment check | `knowpiler doctor` (`core/doctor.py`) | Built (venv-scoped tool checks) |
| BYOK config & vault | `knowpiler config set-backend`, `config show` (`core/config.py`) | Built (`claude`, `gemini`, `openai`, `deepseek`, `kimi`, `ollama`; base-URL poisoning guard) |
| Project collection & wizard | `knowpiler init [-w]`, `wizard`, `add input`, `add evidence`, `remove` (`core/manifest.py`, `core/discover.py`, `cli/wizard.py`) | Built (Manifest v3, disjoint multi-root inputs, deterministic candidate discovery, atomic saves) |
| Readiness & drift check | `knowpiler status` (`core/status.py`) | Built (size + streamed SHA-256 drift check, scope & role findings) |
| Ignore & tree scanning | `core/ignore.py` | Built (`pathspec` gitignore semantics, `.graphifyignore` precedence, in-place pruned `os.walk`, symlink-loop guard) |
| Defensive conversion | `core/convert.py` | Built (UTF-8-sig text passthrough, lazy local `MarkItDown().convert_local()`, 50-char scanned-PDF guard, isolated `ConversionResult`) |
| Compilation pipeline | `normalize`, `rewrite`, `assemble`, `review`, `store`, `run` | In Development (CLI stubs) |
| Projections, TUI & adapters | Textual shell, Docling OCR option, CV/GitHub/interview projections | Planned |

## Key Engineering Decisions

- **Zero-UI core:** `core/` never imports `typer`, `InquirerPy`, or `rich`, keeping every operation unit-testable and reusable across future interfaces.
- **SSRF-safe conversion & scanned-PDF guard:** Binary documents (`.pdf`, `.docx`, `.pptx`) run only through `MarkItDown().convert_local()` (never remote-URI `.convert()` and never `[all]` to avoid ARM64/ffmpeg crashes), and outputs under 50 characters are flagged as failed conversions instead of silently passing blank scans.
- **Base-URL poisoning protection:** Switching from a local OpenAI-compatible endpoint back to a cloud API key purges stale `OPENAI_BASE_URL` values and resets the active model.
- **Disjoint multi-root discovery:** Inputs cannot nest inside each other; discovery stops descending once a codebase marker is found and enforces whole-token matching with a workspace cap.
- **Licence hygiene:** no AGPL dependencies (an AGPL PDF library was rejected on licence grounds); `memory_guide.md` logs real design decisions and bug catches chronologically.

## Quick Start

Prerequisites: Python `>=3.11` (`uv` or `pip`).

```bash
git clone https://github.com/Nittaany/knowpiler.git
cd knowpiler
python3 -m venv venv && source venv/bin/activate
pip install -e ".[dev]"

knowpiler doctor
knowpiler config show
knowpiler init -w
knowpiler status
```

Run tests:

```bash
pytest -v   # 80 passing tests
```

## Repository Structure

```text
.
├── .github/workflows/tests.yml
├── LICENSE
├── src/knowpiler/
│   ├── cli/
│   └── core/
├── tests/ (8 test modules)
├── memory_guide.md (append-only engineering decision log)
└── normalize.sh (archived Level-0 shell prototype kept for reference)
```

## License

[MIT](LICENSE) © 2026 Satyam Chaudhary
