# FinX Phase 02 · Expense classifier evaluation

**Selected model** · Linear SVM, C = 0.05, word TF-IDF unigrams and bigrams, with sigmoid calibration. Model version 2.0.0 was trained offline on synthetic dataset 1.0.0 with seed 42. The prototype is suitable for evaluating the workflow. Its accepted predictions are too unreliable for automatic expense posting.

## Dataset checks and EDA

All six Phase 01 checks passed, including budget reconciliation and deterministic file regeneration. The four CSVs matched their documented hashes and row counts. They contained no missing cells or exact duplicate rows. Ignoring transaction IDs surfaced 144 repeated business records, consistent with the injected duplicate-payment count.

- Payroll was the most frequent expense category with 6,000 entries. Engineering had the highest posted expenditure at INR 36.85 million.
- Median recorded expense was INR 1,984.98. Median income transaction was INR 347,629.54. Monthly posted operating surplus was negative in April, May, and November 2025.
- Budgets exceeded allocation in 91 of 192 department-months. June had the highest two-year average monthly expense at INR 6.94 million. The Spearman correlation between budget allocation and actual expenses was 0.968, consistent with the generator scaling spend by department budget.
- The 720 anomalous expenses represented 2.41% of expense rows, with 144 per injection type. Each of the 13 assistant intents had 156 examples.

See [EDA summary](eda_summary.json) and [EDA notebook](../notebooks/01_corporate_financial_eda.ipynb).

## Selection and evaluation

Each partition intersects a date window with its assigned vendor and description family. Training uses Dec 2024–Mar 2026 (13,910 rows), validation Apr–Jul 2026 (741), and test Aug–Nov 2026 (750). None share identical normalized descriptions or vendors. Generated vendor attribution and reference IDs are removed from text. The only model input is the transaction description. TF-IDF was fit on 11,143 training rows. Another 2,767 rows from disjoint normalized description groups in the training partition were reserved for calibration.

| Model | Validation accuracy | Validation macro F1 |
| --- | ---: | ---: |
| Majority baseline | 18.62% | 0.0262 |
| Logistic Regression | 33.47% | 0.2705 |
| Multinomial Naive Bayes | 34.41% | 0.2738 |
| Linear SVM | 29.28% | **0.2832** |

The validation scores above precede calibration. Hyperparameters and model family were selected on validation macro F1. After selection and calibration, the final test produced **43.07% accuracy, 0.3978 macro precision, 0.3717 macro recall, 0.3483 macro F1 and 0.3910 weighted F1**, before applying manual review. Test majority-baseline macro F1 was 0.0288. Giving each unique normalized test description equal weight yielded macro F1 of 0.3469. Four classes had zero test recall: Cloud and Infrastructure, Miscellaneous, Office Supplies, and Travel and Transportation. The test contained 105 rows with no terms in the trained vocabulary.

The 0.9731 threshold was selected on validation with a minimum of 30 accepted predictions and an 80% accepted-accuracy target. Validation accepted 84/741 at 84.5% accuracy. The untouched test accepted 173/750 at 63.0% accuracy. Top-label calibration error rose from 0.166 on validation to 0.217 on test. The threshold was frozen before test evaluation.

| Unseen description | Result | Confidence |
| --- | --- | ---: |
| Monthly AWS EC2 hosting charges | Cloud and Infrastructure | 98.35% |
| Annual Adobe Creative Cloud renewal | Manual review | 87.50% |
| Employee flight tickets for a client meeting | Manual review | 59.59% |
| Office electricity bill for November | Rent and Utilities | 98.09% |
| Purchase of five developer laptops | Software and Licenses (**incorrect**) | 99.14% |
| Digital advertising campaign payment | Manual review | 97.24% |

Confidence comes from the fitted sigmoid calibrator. The laptop error shows that high confidence can still accompany the wrong category on unfamiliar wording. Reusing the fixed Phase 01 phrase catalog across one fictional company limits vocabulary coverage. Diverse independently labeled descriptions and stronger review performance are needed before using this model on company records.

[Full metrics, per-class results and timings](expense_classifier_metrics.json) · [Validation comparison](figures/classifier_validation_comparison.png) · [Test confusion matrix](figures/classifier_test_confusion_matrix.png)
