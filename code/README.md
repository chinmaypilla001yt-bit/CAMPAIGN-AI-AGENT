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
From repo root:
```
py -3 code/main.py
```
Generates `output.csv` at repo root.

## Evaluation
```
py -3 code/evaluation/run_evaluation.py
```

## Notes
Uses SQLite datasets under `dataset/`. No API keys required for fallback mode.
Gemini connectivity is verified only when `GEMINI_API_KEY` is set.
