"""Model evaluation, business-impact optimization, and diagnostic plotting."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import matplotlib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns

from churn_pipeline.config import BusinessCostConfig, DEFAULT_BUSINESS_CONFIG


def compute_business_impact(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    cost_config: BusinessCostConfig = DEFAULT_BUSINESS_CONFIG,
) -> Dict[str, float]:
    """Compute expected net retention value and ROI compared to no-intervention baseline."""
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    total_customers = int(len(y_true))

    net_value = float(tp * cost_config.tp_net_value + fp * cost_config.fp_net_value)
    campaign_spend = float((tp + fp) * cost_config.intervention_cost)
    gross_saved = float(tp * cost_config.expected_gross_saved_ltv)
    roi_pct = (net_value / campaign_spend * 100.0) if campaign_spend > 0 else 0.0

    # Baseline: intervene on everyone
    total_positives = int(np.sum(y_true == 1))
    total_negatives = int(np.sum(y_true == 0))
    treat_all_value = float(
        total_positives * cost_config.tp_net_value
        + total_negatives * cost_config.fp_net_value
    )

    return {
        "tn": int(tn),
        "fp": int(fp),
        "fn": int(fn),
        "tp": int(tp),
        "flagged_customers": int(tp + fp),
        "flagged_rate": float((tp + fp) / total_customers) if total_customers else 0.0,
        "campaign_spend": round(campaign_spend, 2),
        "gross_saved_ltv": round(gross_saved, 2),
        "net_business_value": round(net_value, 2),
        "net_value_per_customer": round(net_value / total_customers, 2) if total_customers else 0.0,
        "treat_all_net_value": round(treat_all_value, 2),
        "roi_pct": round(roi_pct, 2),
    }


def find_optimal_threshold(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    cost_config: BusinessCostConfig = DEFAULT_BUSINESS_CONFIG,
) -> Tuple[float, float]:
    """Find probability threshold maximizing expected net business value on OOF predictions."""
    thresholds = np.linspace(0.10, 0.85, 151)
    best_threshold = 0.50
    best_value = float("-inf")

    for thresh in thresholds:
        y_pred = (y_prob >= thresh).astype(int)
        impact = compute_business_impact(y_true, y_pred, cost_config=cost_config)
        if impact["net_business_value"] > best_value:
            best_value = impact["net_business_value"]
            best_threshold = float(round(thresh, 4))

    return best_threshold, best_value


def evaluate_predictions(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float,
    cost_config: BusinessCostConfig = DEFAULT_BUSINESS_CONFIG,
) -> Dict[str, Any]:
    """Compute discrimination, calibration, classification, and business metrics."""
    y_pred = (y_prob >= threshold).astype(int)
    business = compute_business_impact(y_true, y_pred, cost_config=cost_config)

    metrics = {
        "threshold": round(float(threshold), 4),
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 4),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "brier_score": round(float(brier_score_loss(y_true, y_prob)), 4),
    }
    metrics.update(business)
    return metrics


def extract_feature_importance(pipeline: Any, top_n: int = 15) -> List[Tuple[str, float]]:
    """Extract top feature importances or absolute coefficients from a fitted pipeline."""
    preprocessor = pipeline.named_steps["preprocessor"]
    classifier = pipeline.named_steps["classifier"]
    feature_names = list(preprocessor.get_feature_names_out())

    if hasattr(classifier, "feature_importances_"):
        importances = np.asarray(classifier.feature_importances_, dtype=float)
    elif hasattr(classifier, "coef_"):
        importances = np.abs(np.asarray(classifier.coef_[0], dtype=float))
    else:
        return []

    pairs = sorted(zip(feature_names, importances), key=lambda x: x[1], reverse=True)
    return [(name, round(float(score), 6)) for name, score in pairs[:top_n]]


def save_evaluation_plots(
    y_test: np.ndarray,
    model_probabilities: Dict[str, np.ndarray],
    results_table: List[Dict[str, Any]],
    best_model_name: str,
    best_pipeline: Any,
    figures_dir: Path,
    cost_config: BusinessCostConfig = DEFAULT_BUSINESS_CONFIG,
) -> List[str]:
    """Generate and save ROC, PR, business impact, and diagnostic plots."""
    figures_dir.mkdir(parents=True, exist_ok=True)
    sns.set_theme(style="whitegrid")
    saved_paths: List[str] = []

    # 1. ROC & Precision-Recall Curves
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.5))
    for name, probs in model_probabilities.items():
        fpr, tpr, _ = roc_curve(y_test, probs)
        roc_val = roc_auc_score(y_test, probs)
        axes[0].plot(fpr, tpr, linewidth=2, label=f"{name} (AUC = {roc_val:.3f})")

        prec, rec, _ = precision_recall_curve(y_test, probs)
        pr_val = average_precision_score(y_test, probs)
        axes[1].plot(rec, prec, linewidth=2, label=f"{name} (AP = {pr_val:.3f})")

    axes[0].plot([0, 1], [0, 1], "k--", alpha=0.5, label="Random")
    axes[0].set_title("ROC Curves (Test Set)")
    axes[0].set_xlabel("False Positive Rate")
    axes[0].set_ylabel("True Positive Rate")
    axes[0].legend(loc="lower right")

    baseline_prevalence = float(np.mean(y_test))
    axes[1].axhline(baseline_prevalence, color="k", linestyle="--", alpha=0.5, label=f"Baseline ({baseline_prevalence:.2f})")
    axes[1].set_title("Precision-Recall Curves (Test Set)")
    axes[1].set_xlabel("Recall")
    axes[1].set_ylabel("Precision")
    axes[1].legend(loc="upper right")

    roc_pr_path = figures_dir / "roc_pr_curves.png"
    fig.tight_layout()
    fig.savefig(roc_pr_path, dpi=150)
    plt.close(fig)
    saved_paths.append(str(roc_pr_path))

    # 2. Business Impact Curve & Model Net Value Bar Chart
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.5))
    thresholds = np.linspace(0.10, 0.85, 76)
    for name, probs in model_probabilities.items():
        values = [
            compute_business_impact(y_test, (probs >= t).astype(int), cost_config)["net_business_value"]
            for t in thresholds
        ]
        axes[0].plot(thresholds, values, linewidth=2, label=name)

    axes[0].axhline(0, color="gray", linestyle="--", label="No Intervention ($0)")
    axes[0].axvline(
        cost_config.breakeven_probability,
        color="red",
        linestyle=":",
        label=f"Theoretical Breakeven ({cost_config.breakeven_probability:.2f})",
    )
    axes[0].set_title("Expected Net Retention Value vs. Threshold")
    axes[0].set_xlabel("Decision Threshold")
    axes[0].set_ylabel("Net Business Value ($)")
    axes[0].legend(loc="lower left", fontsize=8)

    df_res = pd.DataFrame(results_table).sort_values("net_business_value", ascending=True)
    colors = ["#2a9d8f" if m == best_model_name else "#8d99ae" for m in df_res["model_name"]]
    axes[1].barh(df_res["model_name"], df_res["net_business_value"], color=colors)
    axes[1].set_title("Test Net Business Value by Model ($)")
    axes[1].set_xlabel("Expected Net Retention Value ($)")

    biz_path = figures_dir / "business_impact.png"
    fig.tight_layout()
    fig.savefig(biz_path, dpi=150)
    plt.close(fig)
    saved_paths.append(str(biz_path))

    # 3. Best Model Confusion Matrix & Top Feature Importances
    best_row = next(r for r in results_table if r["model_name"] == best_model_name)
    cm = np.array([[best_row["tn"], best_row["fp"]], [best_row["fn"], best_row["tp"]]])
    importances = extract_feature_importance(best_pipeline, top_n=15)

    fig, axes = plt.subplots(1, 2, figsize=(14, 5.5))
    sns.heatmap(
        cm,
        annot=True,
        fmt="d",
        cmap="Blues",
        xticklabels=["Predicted No", "Predicted Yes"],
        yticklabels=["Actual No", "Actual Yes"],
        ax=axes[0],
    )
    axes[0].set_title(f"{best_model_name} Confusion Matrix (t={best_row['threshold']})")

    if importances:
        feat_names, feat_vals = zip(*reversed(importances))
        axes[1].barh(feat_names, feat_vals, color="#264653")
        axes[1].set_title(f"Top 15 Feature Drivers ({best_model_name})")
        axes[1].set_xlabel("Importance / |Coefficient|")

    diag_path = figures_dir / "best_model_diagnostics.png"
    fig.tight_layout()
    fig.savefig(diag_path, dpi=150)
    plt.close(fig)
    saved_paths.append(str(diag_path))

    return saved_paths


def save_reports(
    results_table: List[Dict[str, Any]],
    best_model_name: str,
    top_features: List[Tuple[str, float]],
    reports_dir: Path,
    cost_config: BusinessCostConfig = DEFAULT_BUSINESS_CONFIG,
) -> None:
    """Save JSON metrics summary and human-readable Markdown evaluation report."""
    reports_dir.mkdir(parents=True, exist_ok=True)

    json_path = reports_dir / "model_comparison.json"
    payload = {
        "best_model": best_model_name,
        "selection_criterion": "Maximum expected net business retention value on test set (with CV-tuned probability threshold)",
        "business_assumptions": {
            "expected_gross_saved_ltv": cost_config.expected_gross_saved_ltv,
            "intervention_cost": cost_config.intervention_cost,
            "tp_net_value": cost_config.tp_net_value,
            "fp_net_value": cost_config.fp_net_value,
            "breakeven_probability": round(cost_config.breakeven_probability, 4),
        },
        "models": results_table,
        "top_features": [{"feature": f, "importance": v} for f, v in top_features],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # Build Markdown report
    sorted_rows = sorted(results_table, key=lambda r: r["net_business_value"], reverse=True)
    header = (
        "| Model | CV ROC-AUC | Test ROC-AUC | Test PR-AUC | Threshold | Precision | Recall | F1 | Net Value ($) | Value/Cust ($) | ROI (%) |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    )
    rows_md = [
        f"| {r['model_name']} | {r['cv_roc_auc']:.4f} | {r['roc_auc']:.4f} | {r['pr_auc']:.4f} | "
        f"{r['threshold']:.2f} | {r['precision']:.4f} | {r['recall']:.4f} | {r['f1_score']:.4f} | "
        f"${r['net_business_value']:,.2f} | ${r['net_value_per_customer']:.2f} | {r['roi_pct']:.1f}% |"
        for r in sorted_rows
    ]
    features_md = "\n".join(
        f"{idx}. `{feat}` ({val:.4f})" for idx, (feat, val) in enumerate(top_features, start=1)
    )

    best_row = next(r for r in results_table if r["model_name"] == best_model_name)
    report_md = f"""# Customer Churn Model Evaluation Report

## Selected Model: **{best_model_name}**

- **Selection Basis:** Highest expected net retention value on the held-out test set (`${best_row['net_business_value']:,.2f}`, or `${best_row['net_value_per_customer']:.2f}` per customer, vs. `${best_row['treat_all_net_value']:,.2f}` for a naive treat-all campaign and `$0.00` for no intervention).
- **Test Discrimination:** ROC-AUC = `{best_row['roc_auc']:.4f}`, PR-AUC = `{best_row['pr_auc']:.4f}`
- **Operating Point:** Threshold = `{best_row['threshold']:.2f}` (Precision = `{best_row['precision']:.4f}`, Recall = `{best_row['recall']:.4f}`, F1 = `{best_row['f1_score']:.4f}`)

## Business Impact Assumptions

- Expected gross LTV saved per retained churner: `${cost_config.expected_gross_saved_ltv:.2f}`
- Retention offer & outreach cost per flagged customer: `${cost_config.intervention_cost:.2f}`
- Net gain per True Positive (TP): `+${cost_config.tp_net_value:.2f}`
- Net cost per False Positive (FP): `-${cost_config.intervention_cost:.2f}`
- Theoretical break-even probability: `{cost_config.breakeven_probability:.3f}`

## Model Comparison (Held-Out Test Set, N = {best_row['tn'] + best_row['fp'] + best_row['fn'] + best_row['tp']})

{header}
{chr(10).join(rows_md)}

## Top Feature Drivers ({best_model_name})

{features_md}
"""
    (reports_dir / "evaluation_report.md").write_text(report_md, encoding="utf-8")
