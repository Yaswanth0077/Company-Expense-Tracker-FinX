# FinX Phase 03 · Synthetic anomaly detection benchmark

**Isolation Forest detected 19 of 120 injected anomalies and generated 414 false positives on the untouched test period.** It detected more anomalies than the historical amount baseline at the selected thresholds. Both methods found eight anomalies in the top 101 scores. The results support offline benchmarking and do not justify automated action.

## Method and validation

Phase 01 dataset and Phase 02 classifier checks passed before training. Expense-only splits span Dec 2024–Mar 2026 for training (19,959 expenses), Apr–Jul 2026 for validation (4,944), and Aug–Nov 2026 for test (5,016). The three periods come from the dataset metadata. The training split alone fits the one-hot encoder, Isolation Forest and amount IQR reference. Anomaly ground truth is joined only for validation and test evaluation.

Historical features use strictly earlier dates. Rows on the same day are scored together before updating the ledger with that day. The test ledger includes validation and completed earlier test days, without labels or refitting. The model excludes transaction IDs, vendor identities, anomaly labels and injection metadata. Vendor behavior is represented by earlier activity, rarity and recency. Potential duplicates match vendor, department, category and amount within the preceding seven days. That signal can miss same-day duplicates or mark legitimate repeat charges.

Four configurations were compared. The winner used 150 trees, 512 samples per tree, all features per tree and seed 42. Its validation threshold maximized F2 within a 5% review cap. It flagged 242/4,944 validation expenses (4.89%). The amount baseline ranks absolute log-amount deviation from the training median in units of IQR, grouped by department and category, with a pooled fallback. Its threshold used the same validation rule. Ranked precision at the review limit uses the top 2% of each split, rounded up.

## Held-out synthetic results

| Metric | Isolation Forest | Historical amount IQR |
| --- | ---: | ---: |
| Precision | 4.39% | 4.84% |
| Recall | 15.83% | 10.00% |
| F1 | 0.0687 | 0.0652 |
| F2 | 0.1041 | 0.0824 |
| ROC-AUC | 0.5008 | 0.5484 |
| Average precision | 0.0323 | 0.0385 |
| Precision at 101 reviews | 7.92% | 7.92% |
| True positives / false positives | 19 / 414 | 12 / 236 |
| False negatives / true negatives | 101 / 4,482 | 108 / 4,660 |
| Review workload | 433 (8.63%) | 248 (4.94%) |

Isolation Forest detected 11/24 unusual-vendor transactions, 4/24 unusually large expenses, 3/24 duplicate payments, 1/24 unexpected department/category combinations and 0/24 spending-frequency anomalies. The baseline detected 10/24 unusually large expenses and 2/24 duplicates. The forest's ROC-AUC was near chance, and its test review rate exceeded the validation cap. Month, cumulative activity and vendor novelty shift over time, while strictly earlier-day history cannot measure within-day spending bursts. These limitations reduce the usefulness of one static threshold.

## Risk and sample decisions

| Risk | Validation-derived score interval |
| --- | --- |
| Low | Below 0.483687 |
| Medium | 0.483687 to below 0.494939 |
| High | 0.494939 to below 0.526987 |
| Critical | 0.526987 or more |

Medium and Critical start at the validation 90th and 99.5th percentiles, subject to their ordering around the High threshold. High and Critical set the anomaly flag. The interval values are rounded here; the Joblib artifact and JSON preserve full precision. Scores reflect how unusual a transaction looks to the model; they carry no fraud-probability interpretation. Observed indicators can still prompt checks before the flag threshold is reached.

| Synthetic scenario | Score | Risk | Model flag |
| --- | ---: | --- | --- |
| Routine INR 9,500 cloud bill | 0.4494 | Low | No |
| Unusually large INR 850,000 cloud bill | 0.4926 | Medium | No |
| Potential repeat payment | 0.4322 | Low | No |
| First payment to a new vendor | 0.5410 | Critical | Yes |
| Cloud bill with empty history | 0.5727 | Critical | Yes |

The repeat payment triggered a supporting observation and an invoice comparison recommendation despite its low model score. The large bill's amount deviation was visible even though its score fell below the alert threshold. Empty history can score as unusual, so the recommendation asks reviewers to establish history before relying on the score.

[Full metrics and timings](anomaly_detector_metrics.json) · [Score and amount distributions](figures/anomaly_amount_and_score_distributions.png) · [Confusion matrix, PR and ROC curves](figures/anomaly_confusion_and_curves.png) · [Departments and anomaly types](figures/anomaly_department_and_type.png) · [Monthly workload and baseline comparison](figures/anomaly_monthly_and_baseline.png)
