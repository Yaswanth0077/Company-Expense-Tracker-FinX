# FinX Phase 01 · Synthetic corporate datasets

These files model Veyran Circuit Systems, a fictional IT company with 250 employees across eight departments. They cover December 2024 through November 2026 and are isolated from application and Supabase data. Generation uses Python 3.12's standard library. All amounts are INR with two decimal places.

## Reproduce and validate

From the repository root:

```powershell
python -B machine_learning/scripts/generate_datasets.py --seed 42
python -B -m unittest discover -s machine_learning/tests -v
```

The default output location is `machine_learning/datasets`. The generator replaces the five generated outputs in the selected directory. To keep the default sample intact while exploring another seed, pass `--seed 123 --output-dir path/to/dataset`. The validation command reads the default location and uses the seed recorded there to check byte-for-byte reproducibility, including metadata. Metadata records SHA-256 hashes for the four CSVs.

## Output files

| File | Granularity and fields |
| --- | --- |
| `corporate_transactions.csv` | One row per transaction. Includes ID, ISO date, department, type, description, fictional vendor or customer, amount, payment method, category and status. Income has a separate category set. |
| `department_budgets.csv` | One row per department and month. Includes allocated budget, actual spend, remaining budget, utilization percentage and budget status. Actuals sum posted expense rows, including injected anomalies. Pending and voided entries and income are excluded. |
| `anomaly_ground_truth.csv` | One label per expense ID, including normal expenses. Positive labels cover duplicate payments, large expenses, unusual vendors, unexpected department/category pairings and spending bursts. Join for evaluation or supervised targets only. |
| `financial_intents.csv` | One question per row, with an intent label, paraphrase family and split. Use the question as input and the intent as the target. |
| `dataset_metadata.json` | Seed, version, coverage, headcount, baseline budgets, observed counts and distributions, split definitions, checksums and limitations. |

## Evaluation splits

| Split | Chronological range |
| --- | --- |
| Train | Dec 2024–Mar 2026 |
| Validation | Apr–Jul 2026 |
| Test | Aug–Nov 2026 |

- Use chronological splits for anomaly detection, forecasting and overspend prediction. Build historical features as of the prediction time. Month-end actuals, final utilization, remaining budget and overspending status are outcomes for mid-month prediction.
- For expense classification, use the separate transaction NLP split. Look up each vendor in `splits.transaction_nlp` in the metadata. Every vendor group has its own description style group and category phrase variants. Use these groups for partitioning, exclude transaction and voucher IDs, and reserve vendor identity for split assignment when benchmarking description-only classification.
- For intent classification, keep entire paraphrase families in their assigned split. The four training families and one family each for validation and test are assigned separately for every intent. Exclude `paraphrase_family` and `split` from model inputs.

The generator simulates recurring payroll, occupancy and subscriptions, metered cloud bills, seasonal campaigns, quarter-end spending, price drift and revenue growth. Expense amounts are calibrated against department spending plans, so budget outcomes and trends retain generator assumptions. Purchase descriptions combine curated language with vendors, projects and references. Two annual cycles, a single fictional company and controlled anomalies limit what benchmark results can establish about real companies.

## Phase 02 · EDA and expense classification

Run with the versions listed in `requirements.txt`. From the repository root:

```powershell
python -B machine_learning/scripts/run_eda.py
python -B machine_learning/scripts/train_expense_classifier.py
python -B -m unittest discover -s machine_learning/tests -v
```

The [EDA notebook](notebooks/01_corporate_financial_eda.ipynb) and [classification notebook](notebooks/02_expense_classification.ipynb) call the same implementations as the scripts. Running their analysis cells refreshes the reports or fitted artifact. The [evaluation report](reports/expense_classifier_report.md) records the benchmark and confidence limitations.

To load the trusted local artifact with the same Python and package versions, add `machine_learning/scripts` to the module search path so Joblib can resolve the text preprocessing function:

```python
import sys
from pathlib import Path
import joblib

sys.path.insert(0, str(Path("machine_learning/scripts").resolve()))
from expense_text import predict_expense

bundle = joblib.load("machine_learning/models/expense_classifier.joblib")
result = predict_expense(bundle, "Monthly AWS EC2 hosting charges.")
```

The prediction function returns a category, calibrated confidence when available, a manual-review flag and an optional reason. Use Joblib only with trusted artifacts. Test results show poor accepted-prediction accuracy under distribution shift. This artifact is an offline benchmark.

## Phase 03 · Financial anomaly detection

From the repository root, run:

```powershell
python -B machine_learning/scripts/train_anomaly_detector.py
python -B -m unittest discover -s machine_learning/tests -v
```

The [anomaly notebook](notebooks/03_anomaly_detection.ipynb) calls the same training code. The [anomaly evaluation report](reports/anomaly_detector_report.md) describes the synthetic benchmark, alert workload and limitations. With `machine_learning/scripts` on the module search path, use `joblib.load` on the trusted `models/anomaly_detector.joblib` artifact and call `anomaly_features.predict_anomaly(bundle, expense)`. An expense requires an ISO date and a positive INR amount; department, category and vendor improve the behavioral comparison.

The bundled reference history ends on the last training date. For prospective usage, maintain a separate `BehaviorHistory` copy. Score all expenses for a date against completed earlier days, then call `history.observe(records)` once with the full day and pass that history to the next day's predictions. The score, risk band and review recommendation are separate outputs. This is an offline benchmark.

## Phase 04 · Weekly expense forecasting and budget alerts

```powershell
python -B machine_learning/scripts/train_expense_forecaster.py
python -B -m unittest discover -s machine_learning/tests -v
```

The trainer selects the lowest validation MAE across the naive, Linear Regression and Random Forest candidates. Rolling origins update the available expense history without refitting or revealing future target weeks. [Metrics](reports/expense_forecaster_metrics.json) include held-out forecast errors and day-15 budget alert results.

With `machine_learning/scripts` on the module search path, load the trusted `models/expense_forecaster.joblib` artifact using Joblib. Call `expense_forecast.forecast_department_expenses(bundle, transactions, department, as_of)` or `expense_forecast.predict_budget(bundle, transactions, department, allocated_budget_inr, as_of)`. Supply the complete transaction ledger through the inclusive cutoff, with date, department, amount, type and status columns. Forecasts require at least eight complete weeks. The four-week result covers the next four full Monday–Sunday weeks. A midweek cutoff can require one extra recursive step because the open week is excluded from that result.

Budget projections add posted month-to-date expenses to forecast spend on remaining days only. The calculation prorates weekly predictions uniformly across calendar days and may miss payroll or invoice timing. The synthetic dataset links spending patterns to budget assumptions, contains only two annual cycles, and lacks posting timestamps. Benchmark metrics are specific to that dataset.

## FinX Analyst

```powershell
python -B machine_learning/scripts/train_intent_classifier.py
python -B -m unittest discover -s machine_learning/tests -v
```

[Intent metrics](reports/intent_classifier_metrics.json) report the held-out paraphrase-family splits, per-intent recall and validation-selected fallback coverage. The current validation run found no confidence threshold that reached 65% accuracy with at least 30 accepted questions. Classifier-only routing therefore requests clarification. Explicit commands such as `revenue in October 2026`, `budget status for Engineering` and `expense forecast for Engineering next four weeks` can be executed directly. An authorized caller can also pass `confirmed_intent` to execute a supported operation after confirming what the user meant.

Add `machine_learning/scripts` to the Python module path and load the trusted Joblib models to construct `finx_analyst.FinXAnalyst(intent_bundle, forecaster=..., anomaly_detector=...)`. Call `answer(question, ledger)` with an `AuthorizedLedger` built from the caller's already-authorized transaction and budget DataFrames. Supply the source (`demo` or `real`), covered date range, inclusive cutoff and department scope. Budget allocations must be known at the relevant decision date. Unfiltered totals cover all departments in that declared scope. No runtime data source is opened automatically, and anomaly history is calculated from the supplied ledger. The caller verifies access and provenance before constructing the ledger.

Responses are rendered from posted transactions, supplied allocations and optional local forecasts or anomaly scores. Values derived from the synthetic models remain tentative. Anomaly review flags entries for verification.
