# CampaignIQ

AI-powered marketing budget optimizer (HackerRank Orchestrate December 2026).

## Setup (Windows PowerShell)
```
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
notepad .env
```

Set `GEMINI_API_KEY` in `.env` to enable AI mode. Leave empty for deterministic fallback.

## Run
From the repository root (with `dataset/` beside `code/`):
```
py -3 code/main.py
```
Or from an extracted archive directory with `dataset/` in its parent:
```
py main.py
```
Generates `output.csv` at the repository root.

## Evaluation
```
py -3 code/evaluation/run_evaluation.py
```
or, from an extracted archive directory:
```
py evaluation/run_evaluation.py
```

## Notes
Uses SQLite datasets under `dataset/`. No API keys required for fallback mode.
Gemini connectivity is verified only when `GEMINI_API_KEY` is set.
