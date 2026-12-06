"""Generate corporate financial EDA figures and the factual summary."""

import json

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.ticker import EngFormatter

from phase2_data import ROOT, load_verified_datasets


def save(fig, folder, name):
    fig.tight_layout()
    fig.savefig(folder / name, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def run_eda():
    frames, metadata = load_verified_datasets()
    transactions, budgets, anomalies, intents = (frames[key] for key in
                                                 ("transactions", "budgets", "anomalies", "intents"))
    output = ROOT / "reports"
    figures = output / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    sns.set_theme(style="whitegrid", palette="colorblind")
    posted = transactions.loc[transactions["transaction_status"].eq("posted")].copy()
    posted["month"] = posted["date"].dt.to_period("M").astype(str)
    expenses = posted.loc[posted["transaction_type"].eq("expense")]
    monthly = posted.pivot_table(index="month", columns="transaction_type", values="amount_inr",
                                 aggfunc="sum", fill_value=0)
    monthly["Operating surplus"] = monthly["income"] - monthly["expense"]
    category_counts = transactions.loc[transactions["transaction_type"].eq("expense"), "category"].value_counts()
    department_spend = expenses.groupby("department")["amount_inr"].sum().sort_values(ascending=False)
    budget_by_month = budgets.groupby("month")["overspending_status"].apply(lambda values: values.eq("over_budget").sum())
    utilization = budgets.pivot(index="department", columns="month", values="utilization_pct")
    labels = anomalies.loc[anomalies["is_anomaly"].eq(1), "anomaly_type"].value_counts()
    anomaly_join = transactions.merge(anomalies, on="transaction_id", validate="one_to_one")
    anomaly_join["month"] = anomaly_join["date"].dt.to_period("M").astype(str)
    anomaly_rate = 100 * anomaly_join.groupby("month")["is_anomaly"].mean()
    intent_counts = intents["intent"].value_counts()
    season = monthly[["income", "expense"]].assign(calendar_month=pd.to_datetime(monthly.index).month)
    season = season.groupby("calendar_month").mean()
    numeric = budgets[["allocated_budget_inr", "actual_expenses_inr", "utilization_pct"]].copy()
    numeric["posted_expense_count"] = budgets.merge(
        expenses.groupby(["month", "department"]).size().rename("posted_expense_count"),
        on=["month", "department"], how="left", validate="one_to_one",
    )["posted_expense_count"].fillna(0)
    correlation = numeric.corr(method="spearman")
    names = []

    def export(fig, name):
        save(fig, figures, name)
        names.append(name)

    fig, axes = plt.subplots(1, 2, figsize=(13, 6))
    category_counts.sort_values().plot.barh(ax=axes[0], color="#267780", title="Expense transactions by category")
    axes[0].set_xlabel("Expense records")
    department_spend.sort_values().plot.barh(ax=axes[1], color="#34618b", title="Posted expenses by department")
    axes[1].set_xlabel("Total expenditure (INR)")
    axes[1].xaxis.set_major_formatter(EngFormatter())
    export(fig, "eda_expense_profile.png")

    fig, axes = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    monthly[["income", "expense"]].rename(columns={"income": "Revenue", "expense": "Expenses"}).plot(ax=axes[0], marker="o")
    monthly["Operating surplus"].plot(ax=axes[1], marker="o", color="#267780")
    axes[0].set_title("Monthly posted revenue and expenses")
    axes[1].set_title("Monthly operating surplus")
    axes[1].axhline(0, color="black", linewidth=1)
    for ax in axes:
        ax.set_ylabel("INR")
        ax.yaxis.set_major_formatter(EngFormatter())
    positions = np.arange(0, len(monthly), 2)
    axes[1].set_xticks(positions, monthly.index[positions], rotation=45, ha="right")
    export(fig, "eda_monthly_financials.png")

    fig, axes = plt.subplots(1, 2, figsize=(12, 4), sharex=True)
    for ax, kind in zip(axes, ("expense", "income")):
        values = transactions.loc[transactions["transaction_type"].eq(kind), "amount_inr"]
        sns.histplot(x=values, log_scale=True, bins=32, ax=ax, color="#34618b")
        ax.set(xlabel="Transaction amount (INR, log scale)", title=f"{kind.title()} amounts")
    export(fig, "eda_transaction_amounts.png")

    fig, axes = plt.subplots(2, 1, figsize=(14, 7), height_ratios=(2, 1))
    sns.heatmap(utilization, center=100, cmap="RdBu_r", ax=axes[0],
                cbar_kws={"label": "Budget utilization (%)"})
    axes[0].set(title="Department budget utilization", xlabel="", ylabel="")
    budget_by_month.plot.bar(ax=axes[1], color="#34618b", title="Departments over budget by month")
    axes[1].set(ylabel="Departments", xlabel="", ylim=(0, 8))
    axes[1].tick_params(axis="x", labelrotation=60)
    export(fig, "eda_budget_utilization.png")

    fig, axes = plt.subplots(2, 1, figsize=(12, 7))
    labels.sort_values().rename(index=lambda label: label.replace("_", " ")).plot.barh(
        ax=axes[0], color="#34618b", title="Injected anomaly types")
    axes[0].set_xlabel("Flagged transactions")
    anomaly_rate.plot(ax=axes[1], marker="o", color="#267780", title="Monthly share of flagged expenses")
    axes[1].set_xticks(positions, anomaly_rate.index[positions], rotation=45, ha="right")
    axes[1].set(ylabel="Share of expenses (%)", xlabel="")
    export(fig, "eda_anomalies.png")

    fig, ax = plt.subplots(figsize=(9, 6))
    intent_counts.sort_index(ascending=False).rename(index=lambda label: label.replace("_", " ")).plot.barh(
        ax=ax, color="#267780", title="Financial assistant intent distribution")
    ax.set_xlabel("Questions")
    export(fig, "eda_intents.png")

    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    season["expense"].plot.bar(ax=axes[0], color="#34618b", title="Average posted spend by calendar month")
    axes[0].set(xlabel="Calendar month", ylabel="Mean expenditure (INR)")
    axes[0].yaxis.set_major_formatter(EngFormatter())
    axes[0].tick_params(axis="x", labelrotation=0)
    labels_short = ["Allocated budget", "Actual expenses", "Utilization", "Expense count"]
    sns.heatmap(correlation, annot=True, fmt=".2f", vmin=-1, vmax=1, cmap="vlag", ax=axes[1],
                xticklabels=labels_short, yticklabels=labels_short, square=True)
    axes[1].set_title("Department-month Spearman correlation")
    axes[1].tick_params(axis="x", labelrotation=30)
    export(fig, "eda_seasonality_correlation.png")

    profile = {}
    for key, frame in frames.items():
        profile[key] = {
            "shape": list(frame.shape), "dtypes": frame.dtypes.astype(str).to_dict(),
            "missing_values": frame.isna().sum().to_dict(), "exact_duplicates": int(frame.duplicated().sum()),
        }
    profile["transactions"]["extra_rows_with_same_business_fields"] = int(
        transactions.drop(columns="transaction_id").duplicated().sum()
    )
    summary = {
        "dataset_version": metadata["dataset_version"], "dataset_profiles": profile, "figures": names,
        "expense_category_counts": {str(k): int(v) for k, v in category_counts.items()},
        "posted_expenses_by_department_inr": department_spend.round(2).to_dict(),
        "monthly_financials_inr": monthly.round(2).to_dict(orient="index"),
        "monthly_overspending_departments": budget_by_month.to_dict(),
        "anomaly_rate_pct": round(100 * anomalies["is_anomaly"].mean(), 4),
        "anomalies_by_type": {str(k): int(v) for k, v in labels.items()},
        "intent_counts": {str(k): int(v) for k, v in intent_counts.items()},
        "seasonal_mean_expenses_inr": season["expense"].round(2).to_dict(),
        "budget_spearman": correlation.round(4).to_dict(),
        "amount_quantiles_inr": {
            key: np.quantile(group["amount_inr"], [0.10, 0.50, 0.90]).round(2).tolist()
            for key, group in transactions.groupby("transaction_type")
        },
    }
    (output / "eda_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_eda(), indent=2))
