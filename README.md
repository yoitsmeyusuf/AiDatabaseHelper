# PostgreSQL AI Agent (Python)

This project is a local-first PostgreSQL optimization engine + agent workflow.
It analyzes PostgreSQL logs, classifies issues, generates remediation plans, applies only safe actions when allowed, and blocks hazardous actions with explicit guidance.

## Current status

- Core engine is implemented and running.
- Live database workload runner is implemented and tested.
- Deep evaluator with confusion breakdown is implemented.
- Safety gate (non-hazardous vs hazardous) is implemented.
- Local HuggingFace LLM is integrated and cached in-process.
- LLM advisory layer is hardened with strict JSON extraction/parsing and deterministic fallback summary logic.

## Implementation recap (so far)

This is the current end-to-end state of the project:

- Built a full Python agent pipeline (`parse -> analyze -> plan -> policy -> execute -> report`).
- Added schema-aware and SQL-target-aware planning to avoid placeholder/irrelevant SQL suggestions.
- Added safe/hazardous split:
  - non-hazardous actions can execute when explicitly enabled,
  - hazardous actions are blocked and reported.
- Added production controls:
  - SQL allowlist,
  - retry/backoff,
  - audit log (`JSONL`),
  - approval gating,
  - deployment profiles (`dev`, `stage`, `prod`).
- Added deep evaluation with confusion metrics (TP/FP/FN, precision/recall/F1) and completeness status.
- Added continuous live runner:
  - generates DB workload,
  - writes workload logs,
  - runs periodic analysis,
  - writes trend reports and heartbeat.
- Added Streamlit operations UI:
  - DSN input/use/save from sidebar,
  - run deep eval / one-shot analysis / short live run,
  - background runner start/stop/status controls,
  - reports, approvals, audit, alerts, and log/request monitoring in one panel.
- Improved LLM decision quality:
  - richer prompt context (severity/category/action risk),
  - stricter JSON-only parsing with duplicate cleanup,
  - reliable fallback summary when model output is malformed.

Important note about log source:

- Current live monitoring uses the runner-produced log file: `reports/live/live_workload.log`.
- This is real DB traffic executed via DSN, then logged by the runner for analysis.
- It is not yet a direct tail of PostgreSQL server log file (`postgresql.log`).

## What is implemented

- Log analysis categories:
  `index`, `query_rewrite`, `tuning`, `deadlock`, `bloat_vacuum`, `schema_type`
- Safe/hazardous action planning and execution policy.
- JSON + Markdown reporting for every run.
- Continuous live runner:
  sends real SQL load to PostgreSQL, writes workload logs, and generates cycle-based analysis reports.
- Evaluation pipeline:
  synthetic/adversarial test cases, confusion breakdown, and ingestion status (`complete` / `incomplete`).

## Project structure and file responsibilities

### Core package (`src/pg_ai_agent`)

- `models.py`: shared data models (`Finding`, `ActionPlan`, `AgentReport`, enums).
- `config.py`: YAML config loading + `PG_DSN` environment override.
- `log_parser.py`: PostgreSQL log line parsing (`duration`, `statement`, `ERROR`).
- `analyzers/rules.py`: rule engine that converts events into findings/signals.
- `planner.py`: converts analyzer signals to executable action plans.
- `policy.py`: safety/risk policy (`NON_HAZARDOUS`, `HAZARDOUS`).
- `executor.py`: executes only safe actions when enabled.
- `db_schema.py`: schema snapshot + index existence checks.
- `sql_hints.py`: SQL parsing helpers (table/column and index target extraction).
- `llm/local_hf.py`: local HuggingFace advisor (pipeline cache by model id).
- `engine.py`: end-to-end orchestration (parse -> analyze -> plan -> LLM -> execute -> report).
- `reporter.py`: Markdown/JSON report writers.
- `cli.py`: `pg-ai-agent` command entrypoint.
- `live_runner.py`: `pg-ai-live-runner` continuous DB tester + periodic analysis + trend report.
- `ui_dashboard.py`: Streamlit UI dashboard for operations and report monitoring.
- `ui_launcher.py`: `pg-ai-ui` launcher entrypoint.
- `training/prepare_dataset.py`: converts analysis output to instruction dataset.
- `training/finetune_lora.py`: LoRA fine-tuning pipeline (fresh + resume-from-adapter modes).
- `training/synthesize_openai.py`: OpenAI-based synthetic dataset generator (batch progress + robust JSON parsing).

### Utility scripts (`scripts`)

- `run_deep_eval.py`: deep evaluator runner with confusion metrics and ingestion status.
- `live_problem_flow.sql`: SQL workload for manual issue simulation.
- `deadlock_session_a.sql`, `deadlock_session_b.sql`: manual two-session deadlock simulation.
- `run_live_demo.ps1`: helper script for manual demo execution.
- `check_eval_gate.py`: CI quality gate checker for deep eval score/status.
- `approve_pending_actions.py`: reads pending approval file and prints approval token command.
- `live_runner_control.py`: start/stop/status manager for background live runner service.
- `ab_compare_lora.py`: base vs LoRA A/B comparison with raw LLM output capture.
- `build_hard_logset.py`: builds a mixed/harder log input for robust A/B testing.

### Data and reports

- `data/logs`: sample raw PostgreSQL logs.
- `data/eval/cases.yaml`: evaluator test case definitions.
- `data/eval/logs`: synthetic/adversarial evaluation logs.
- `data/eval/real_labels.example.yaml`: label template for real log ingestion.
- `reports`: generated analysis/evaluation outputs.
- `reports/live`: cycle-based live runner outputs and trend files.

### Tests (`tests`)

- `test_smoke.py`: high-level smoke test.
- `test_analyzer_rules.py`: analyzer edge cases.
- `test_live_runner_helpers.py`: log windowing/rotation helper tests.
- `test_deep_eval_status.py`: evaluator completeness status test.
- `test_executor_production_controls.py`: allowlist + audit execution controls.
- `test_config_profiles.py`: deployment profile merge behavior.

## Safety model

- `NON_HAZARDOUS`: may be auto-applied when enabled.
- `HAZARDOUS`: never auto-applied, reported with guidance/rollback context.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[dev,llm,training]
```

Set DB secret in environment:

```powershell
$env:PG_DSN="postgresql://postgres:your_password@localhost:5432/postgres"
```

Run one-shot analysis:

```powershell
pg-ai-agent --log-file data/logs/sample_postgres.log --config agent_config.yaml --output reports/analysis.md --json-output reports/analysis.json
```

## Continuous live DB runner

Run 30 cycles, analyze every 5 cycles:

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe -m pg_ai_agent.live_runner --config agent_config.yaml --cycles 30 --analysis-every 5 --requests-per-cycle 6 --sleep-sec 1 --inject-errors --inject-deadlock-every 5 --apply-safe-actions --no-dry-run
```

Live outputs:

- `reports/live/live_workload.log`
- `reports/live/analysis_cycle_XXXX.md`
- `reports/live/analysis_cycle_XXXX.json`
- `reports/live/analysis_trend.md`
- `reports/live/analysis_trend.json`

## Deep evaluation

Run synthetic/adversarial benchmark:

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe scripts/run_deep_eval.py
```

Run with real log ingestion labels:

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe scripts/run_deep_eval.py --real-logs-dir data/eval/real_logs --labels data/eval/real_labels.example.yaml
```

Run with DB-connected checks:

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe scripts/run_deep_eval.py --use-live-db
```

Evaluation reports:

- `reports/deep_eval.json`
- `reports/deep_eval.md`

`deep_eval` includes confusion breakdown (TP/FP/FN, precision, recall, F1) and `evaluation_status`.

## Deployment profiles

Profiles are defined in `config/profiles`:

- `dev.yaml`
- `stage.yaml`
- `prod.yaml`

Run one-shot analysis with a profile:

```powershell
pg-ai-agent --log-file data/logs/sample_postgres.log --config agent_config.yaml --profile stage
```

Run live runner with a profile:

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe -m pg_ai_agent.live_runner --config agent_config.yaml --profile prod --cycles 10
```

## Human-in-the-loop approval workflow

When critical thresholds are hit, safe action execution pauses and creates:

- `reports/approvals/pending_actions.json`

Inspect pending approval and token command:

```powershell
python scripts/approve_pending_actions.py --file reports/approvals/pending_actions.json
```

Approve by setting token from `approval_id`:

```powershell
$env:PG_AGENT_APPROVAL_TOKEN='<approval_id>'
```

Then rerun the same command to continue execution.

## CI pipeline

CI workflow:

- `.github/workflows/ci.yml`

Pipeline stages:

- Unit tests (`pytest -q`)
- Deep evaluation (`scripts/run_deep_eval.py`)
- Evaluation gate (`scripts/check_eval_gate.py`)
- Artifact upload (`reports/deep_eval.json`, `reports/deep_eval.md`)

## UI dashboard

Install UI dependency:

```powershell
pip install -e .[ui]
```

Run UI:

```powershell
pg-ai-ui
```

UI currently provides:

- Runtime sidebar:
  - profile selection,
  - DSN set for panel runtime,
  - DSN embed to `agent_config.yaml`.
- Control Panel:
  - `Run Deep Eval`,
  - `Run Single Analysis`,
  - `Run Live Runner (5 cycles)`,
  - background runner `Start/Stop/Status`.
- Reports tab:
  - latest analysis JSON,
  - findings/action plans tables,
  - deep eval summary,
  - trend table.
- Logs & Requests tab:
  - workload metrics,
  - parsed SQL request rows,
  - error lines,
  - raw tail view.
- Approvals & Audit tab:
  - pending approval JSON,
  - action audit log tail,
  - alerts log tail.

## Configuration example

```yaml
database:
  enabled: true
  dsn: ""
  dsn_env: "PG_DSN"

llm:
  enabled: true
  model_id: "TinyLlama/TinyLlama-1.1B-Chat-v1.0"
  max_new_tokens: 256
  temperature: 0.2

execution:
  apply_safe_actions: false
  dry_run: true

thresholds:
  slow_query_ms: 800
  deadlock_window_minutes: 30
  bloat_indicator_keywords:
    - "bloat"
    - "autovacuum"
    - "wraparound"
```

## Training and fine-tune

Generate synthetic training data with OpenAI:

```powershell
$env:OPENAI_API_KEY="<your_openai_api_key>"
pg-ai-synth-openai --output-jsonl data/training/synth_openai.jsonl --count 200 --model gpt-4o-mini --source-report reports/analysis.json
```

Then optionally merge with rule-based dataset and fine-tune:

```powershell
python -m pg_ai_agent.training.prepare_dataset --input-json reports/analysis.json --output-jsonl data/training/optimizer_dataset.jsonl
python -m pg_ai_agent.training.finetune_lora --dataset data/training/synth_openai.jsonl --base-model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --output-dir output/lora --epochs 1 --batch-size 1 --gradient-accumulation 16 --max-length 512
```

Continue training from an existing LoRA adapter:

```powershell
python -m pg_ai_agent.training.finetune_lora --dataset data/training/synth_openai_large.jsonl --base-model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --resume-adapter-path output/lora --output-dir output/lora_v2 --epochs 1 --batch-size 1 --gradient-accumulation 16 --max-length 512
```

If you want to combine datasets, append files first:

```powershell
Get-Content data/training/optimizer_dataset.jsonl, data/training/synth_openai.jsonl | Set-Content data/training/merged_dataset.jsonl
python -m pg_ai_agent.training.finetune_lora --dataset data/training/merged_dataset.jsonl --base-model TinyLlama/TinyLlama-1.1B-Chat-v1.0 --output-dir output/lora
```

Fine-tune output artifacts:

- `output/lora/adapter_model.safetensors` (LoRA adapter)
- `output/lora/adapter_config.json`
- `output/lora/tokenizer*`
- `output/lora/run_summary.json` (train/eval metrics and run config)

## Release readiness (current)

- Tests pass (`pytest -q`).
- GPU runtime validated (`torch` with CUDA available).
- OpenAI synthetic dataset generation working.
- LoRA resume-training flow implemented and validated (`--resume-adapter-path`).
- Base vs LoRA A/B comparison scripts available and generating report artifacts.

Current known behavior:

- Core detection/planning is still mainly rule-based.
- LLM is currently strongest in explanation/summary; if you need model-driven decision deltas, add LLM-assisted planning mode and evaluate that path explicitly.

## Publish to Hugging Face (model)

1. Install and login:

```powershell
pip install -U huggingface_hub
huggingface-cli login
```

1. Create model repo (example):

```powershell
huggingface-cli repo create pg-ai-agent-lora-v2 --type model
```

1. Upload LoRA adapter directory:

```powershell
huggingface-cli upload <your-hf-username>/pg-ai-agent-lora-v2 output/lora_v2 --repo-type model
```

Recommended files in model repo card:

- Base model used (`TinyLlama/TinyLlama-1.1B-Chat-v1.0`)
- Training dataset source (`data/training/synth_openai_2000.jsonl`)
- Run summary (`output/lora_v2/run_summary.json`)
- Intended use + safety limits

## Publish to GitHub (project)

1. Ensure secrets are not committed:

- Never commit API keys, DSN passwords, tokens.
- Keep `.env` and private artifacts out of git.

1. Optional cleanup before first public push:

- Keep code/config/tests/scripts.
- Exclude heavy/generated artifacts if not needed (`output/`, large logs, temporary datasets).

1. Commit and push:

```powershell
git add .
git commit -m "Production-ready PG AI Agent: UI, live runner, evaluation, LoRA training, A/B tooling"
git branch -M main
git remote add origin https://github.com/<your-user>/<your-repo>.git
git push -u origin main
```

1. Tag release (optional):

```powershell
git tag -a v0.1.0 -m "Initial production-ready release"
git push origin v0.1.0
```

## Notes

- Use sandbox/staging before production execution.
- Keep secrets in environment variables, not YAML plaintext.
- Hazardous actions stay blocked by design.

## Production controls implemented

- Action execution allowlist via `execution.safe_sql_prefixes`.
- Action retry/backoff controls via `execution.safe_action_max_retries` and `execution.safe_action_retry_backoff_sec`.
- Structured action audit trail in JSONL via `execution.audit_log_path`.
- Live runner heartbeat and alert logs:
  `--heartbeat-file`, `--alert-log`.
- Live runner agent retry controls:
  `--agent-retries`, `--agent-retry-backoff-sec`.
- Live runner optional fail-fast mode:
  `--stop-on-error`.

## Known limitations / Next steps

- Direct PostgreSQL server log tail is not implemented yet.
  - Current analysis source is runner-generated `reports/live/live_workload.log`.
- Add optional direct server-log mode in UI and CLI.
  - Example target: `postgresql.log` tail + same parser/analyzer pipeline.
- Add stronger secret handling for DSN persistence.
  - Optional encrypted local secret storage instead of plain YAML embedding.
- Add background runner health watchdog.
  - Auto-restart policy + explicit crash reason surface in UI.
- Expand production validation data.
  - Include real-log labeled dataset under `data/eval/real_logs` to move evaluation status from `incomplete` to `complete`.
- Add end-to-end approval-flow integration test.
  - Generate pending action -> approve token -> verify executed action + audit trail.
