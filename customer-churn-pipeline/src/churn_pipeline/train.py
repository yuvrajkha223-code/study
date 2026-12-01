"""End-to-end training, hyperparameter tuning, evaluation, and artifact export."""

from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import joblib
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import (
    GridSearchCV,
    RandomizedSearchCV,
    StratifiedKFold,
    cross_val_predict,
    train_test_split,
)
from sklearn.pipeline import Pipeline
from xgboost import XGBClassifier

from churn_pipeline.config import (
    ARTIFACTS_DIR,
    CV_FOLDS,
    DATA_RAW_PATH,
    DEFAULT_BUSINESS_CONFIG,
    FIGURES_DIR,
    MODEL_ARTIFACT_PATH,
    RANDOM_STATE,
    REPORTS_DIR,
    TEST_SIZE,
)
from churn_pipeline.data import clean_churn_data, load_raw_data, split_features_target
from churn_pipeline.evaluation import (
    evaluate_predictions,
    extract_feature_importance,
    find_optimal_threshold,
    save_evaluation_plots,
    save_reports,
)
from churn_pipeline.features import FeatureEngineer, build_preprocessor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


def build_pipeline(classifier: Any) -> Pipeline:
    """Create a full preprocessing + classification scikit-learn pipeline."""
    return Pipeline(
        steps=[
            ("feature_engineer", FeatureEngineer()),
            ("preprocessor", build_preprocessor()),
            ("classifier", classifier),
        ]
    )


def get_candidate_models(pos_weight: float) -> Dict[str, Dict[str, Any]]:
    """Define candidate classification models and cross-validation search spaces."""
    return {
        "LogisticRegression": {
            "search_type": "grid",
            "estimator": LogisticRegression(max_iter=2000, random_state=RANDOM_STATE),
            "params": {
                "classifier__C": [0.05, 0.1, 0.5, 1.0, 5.0, 10.0],
                "classifier__class_weight": [None, "balanced"],
            },
        },
        "RandomForest": {
            "search_type": "random",
            "n_iter": 16,
            "estimator": RandomForestClassifier(random_state=RANDOM_STATE),
            "params": {
                "classifier__n_estimators": [150, 250, 400],
                "classifier__max_depth": [6, 10, 14, None],
                "classifier__min_samples_split": [2, 5, 10],
                "classifier__min_samples_leaf": [1, 3, 5],
                "classifier__class_weight": [None, "balanced", "balanced_subsample"],
            },
        },
        "GradientBoosting": {
            "search_type": "random",
            "n_iter": 14,
            "estimator": GradientBoostingClassifier(random_state=RANDOM_STATE),
            "params": {
                "classifier__n_estimators": [100, 150, 250],
                "classifier__learning_rate": [0.03, 0.05, 0.1],
                "classifier__max_depth": [2, 3, 4],
                "classifier__subsample": [0.8, 0.9, 1.0],
            },
        },
        "XGBoost": {
            "search_type": "random",
            "n_iter": 16,
            "estimator": XGBClassifier(
                random_state=RANDOM_STATE,
                eval_metric="logloss",
                n_jobs=1,
            ),
            "params": {
                "classifier__n_estimators": [120, 200, 300],
                "classifier__learning_rate": [0.03, 0.05, 0.1],
                "classifier__max_depth": [3, 4, 5],
                "classifier__subsample": [0.8, 0.9, 1.0],
                "classifier__colsample_bytree": [0.7, 0.85, 1.0],
                "classifier__scale_pos_weight": [1.0, round(pos_weight, 2)],
            },
        },
    }


def train_and_evaluate(
    data_path: Path | str = DATA_RAW_PATH,
    artifact_path: Path | str = MODEL_ARTIFACT_PATH,
    reports_dir: Path | str = REPORTS_DIR,
) -> Dict[str, Any]:
    """Run full training, CV hyperparameter tuning, evaluation, and artifact export."""
    raw_df = load_raw_data(data_path)
    cleaned_df = clean_churn_data(raw_df, is_training=True)
    X, y = split_features_target(cleaned_df)

    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=TEST_SIZE,
        stratify=y,
        random_state=RANDOM_STATE,
    )
    logger.info(
        "Train/test split complete: train=%d (churn=%.2f%%), test=%d (churn=%.2f%%)",
        len(X_train),
        y_train.mean() * 100,
        len(X_test),
        y_test.mean() * 100,
    )

    neg_count = int((y_train == 0).sum())
    pos_count = int((y_train == 1).sum())
    pos_weight = neg_count / max(pos_count, 1)

    cv = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE)
    candidates = get_candidate_models(pos_weight=pos_weight)

    results_table: List[Dict[str, Any]] = []
    fitted_pipelines: Dict[str, Pipeline] = {}
    test_probabilities: Dict[str, Any] = {}

    for model_name, spec in candidates.items():
        logger.info("Tuning %s with %d-fold Stratified CV...", model_name, CV_FOLDS)
        pipeline = build_pipeline(spec["estimator"])

        if spec["search_type"] == "grid":
            search = GridSearchCV(
                estimator=pipeline,
                param_grid=spec["params"],
                scoring="roc_auc",
                cv=cv,
                n_jobs=1,
                refit=True,
            )
        else:
            search = RandomizedSearchCV(
                estimator=pipeline,
                param_distributions=spec["params"],
                n_iter=spec["n_iter"],
                scoring="roc_auc",
                cv=cv,
                n_jobs=1,
                random_state=RANDOM_STATE,
                refit=True,
            )

        search.fit(X_train, y_train)
        best_pipe = search.best_estimator_
        cv_roc_auc = float(search.best_score_)

        # Out-of-fold CV probabilities to select business-optimal threshold without test leakage
        oof_probs = cross_val_predict(
            best_pipe,
            X_train,
            y_train,
            cv=cv,
            method="predict_proba",
            n_jobs=1,
        )[:, 1]
        optimal_threshold, oof_net_val = find_optimal_threshold(
            y_train.to_numpy(),
            oof_probs,
            cost_config=DEFAULT_BUSINESS_CONFIG,
        )

        # Evaluate on held-out test set
        y_test_prob = best_pipe.predict_proba(X_test)[:, 1]
        test_metrics = evaluate_predictions(
            y_test.to_numpy(),
            y_test_prob,
            threshold=optimal_threshold,
            cost_config=DEFAULT_BUSINESS_CONFIG,
        )
        test_metrics["model_name"] = model_name
        test_metrics["cv_roc_auc"] = round(cv_roc_auc, 4)
        test_metrics["oof_net_business_value"] = round(oof_net_val, 2)
        test_metrics["best_params"] = {
            k.replace("classifier__", ""): v for k, v in search.best_params_.items()
        }

        results_table.append(test_metrics)
        fitted_pipelines[model_name] = best_pipe
        test_probabilities[model_name] = y_test_prob

        logger.info(
            "%s | CV ROC-AUC=%.4f | Test ROC-AUC=%.4f | Test PR-AUC=%.4f | Threshold=%.2f | Net Value=$%.2f",
            model_name,
            cv_roc_auc,
            test_metrics["roc_auc"],
            test_metrics["pr_auc"],
            optimal_threshold,
            test_metrics["net_business_value"],
        )

    # Select best model primarily by business impact, breaking ties with ROC-AUC & PR-AUC
    best_row = max(
        results_table,
        key=lambda r: (r["net_business_value"], r["roc_auc"], r["pr_auc"]),
    )
    best_model_name = best_row["model_name"]
    best_pipeline = fitted_pipelines[best_model_name]
    top_features = extract_feature_importance(best_pipeline, top_n=15)

    logger.info(
        "Selected best model: %s (Net Business Value=$%.2f, ROC-AUC=%.4f, PR-AUC=%.4f)",
        best_model_name,
        best_row["net_business_value"],
        best_row["roc_auc"],
        best_row["pr_auc"],
    )

    # Export model artifact bundle
    artifact_out = Path(artifact_path)
    artifact_out.parent.mkdir(parents=True, exist_ok=True)
    artifact_bundle = {
        "pipeline": best_pipeline,
        "model_name": best_model_name,
        "threshold": best_row["threshold"],
        "metrics": best_row,
        "all_models_summary": results_table,
        "top_features": top_features,
        "business_config": asdict(DEFAULT_BUSINESS_CONFIG),
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_rows": int(len(cleaned_df)),
        "engineered_features": [
            "tenure_group",
            "avg_monthly_spend",
            "spend_ratio",
            "num_services",
            "has_protection_bundle",
            "is_month_to_month_echeck",
        ],
    }
    joblib.dump(artifact_bundle, artifact_out)
    logger.info("Saved model artifact to %s", artifact_out)

    # Generate reports and plots
    reports_out = Path(reports_dir)
    save_evaluation_plots(
        y_test=y_test.to_numpy(),
        model_probabilities=test_probabilities,
        results_table=results_table,
        best_model_name=best_model_name,
        best_pipeline=best_pipeline,
        figures_dir=reports_out / "figures",
        cost_config=DEFAULT_BUSINESS_CONFIG,
    )
    save_reports(
        results_table=results_table,
        best_model_name=best_model_name,
        top_features=top_features,
        reports_dir=reports_out,
        cost_config=DEFAULT_BUSINESS_CONFIG,
    )
    logger.info("Saved evaluation reports and charts to %s", reports_out)

    return artifact_bundle


if __name__ == "__main__":
    train_and_evaluate()
