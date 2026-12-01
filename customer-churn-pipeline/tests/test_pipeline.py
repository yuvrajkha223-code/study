"""Unit tests for data cleaning, feature engineering, preprocessing, and evaluation."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from churn_pipeline.config import BusinessCostConfig
from churn_pipeline.data import clean_churn_data
from churn_pipeline.evaluation import compute_business_impact, find_optimal_threshold
from churn_pipeline.features import FeatureEngineer, build_preprocessor


def _sample_raw_df(include_target: bool = True) -> pd.DataFrame:
    rows = [
        {
            "customerID": "0001-A",
            "gender": "Female ",
            "SeniorCitizen": 0,
            "Partner": "Yes",
            "Dependents": "No",
            "tenure": 0,
            "PhoneService": "Yes",
            "MultipleLines": "No",
            "InternetService": "DSL",
            "OnlineSecurity": "Yes",
            "OnlineBackup": "No",
            "DeviceProtection": "No",
            "TechSupport": "No",
            "StreamingTV": "No",
            "StreamingMovies": "No",
            "Contract": "Two year",
            "PaperlessBilling": "No",
            "PaymentMethod": "Credit card (automatic)",
            "MonthlyCharges": 55.0,
            "TotalCharges": " ",
        },
        {
            "customerID": "0002-B",
            "gender": "Male",
            "SeniorCitizen": 1,
            "Partner": "No",
            "Dependents": "No",
            "tenure": 10,
            "PhoneService": "Yes",
            "MultipleLines": "Yes",
            "InternetService": "Fiber optic",
            "OnlineSecurity": "No",
            "OnlineBackup": "No",
            "DeviceProtection": "No",
            "TechSupport": "No",
            "StreamingTV": "Yes",
            "StreamingMovies": "Yes",
            "Contract": "Month-to-month",
            "PaperlessBilling": "Yes",
            "PaymentMethod": "Electronic check",
            "MonthlyCharges": 95.0,
            "TotalCharges": "900.0",
        },
        # Duplicate customerID to verify deduplication
        {
            "customerID": "0002-B",
            "gender": "Male",
            "SeniorCitizen": 1,
            "Partner": "No",
            "Dependents": "No",
            "tenure": 10,
            "PhoneService": "Yes",
            "MultipleLines": "Yes",
            "InternetService": "Fiber optic",
            "OnlineSecurity": "No",
            "OnlineBackup": "No",
            "DeviceProtection": "No",
            "TechSupport": "No",
            "StreamingTV": "Yes",
            "StreamingMovies": "Yes",
            "Contract": "Month-to-month",
            "PaperlessBilling": "Yes",
            "PaymentMethod": "Electronic check",
            "MonthlyCharges": 95.0,
            "TotalCharges": "900.0",
        },
    ]
    if include_target:
        rows[0]["Churn"] = "No"
        rows[1]["Churn"] = "Yes"
        rows[2]["Churn"] = "Yes"
    return pd.DataFrame(rows)


def test_clean_churn_data_handles_missing_and_duplicates():
    df = _sample_raw_df(include_target=True)
    cleaned = clean_churn_data(df, is_training=True)

    assert len(cleaned) == 2
    assert "customerID" not in cleaned.columns
    assert cleaned.loc[0, "TotalCharges"] == 0.0
    assert cleaned.loc[0, "gender"] == "Female"
    assert list(cleaned["Churn"]) == [0, 1]


def test_clean_churn_data_inference_mode():
    df = _sample_raw_df(include_target=False).iloc[:2]
    cleaned = clean_churn_data(df, is_training=False)
    assert "Churn" not in cleaned.columns
    assert len(cleaned) == 2


def test_feature_engineer_creates_expected_features():
    df = clean_churn_data(_sample_raw_df(include_target=False), is_training=False)
    engineered = FeatureEngineer().transform(df)

    expected_cols = {
        "tenure_group",
        "avg_monthly_spend",
        "spend_ratio",
        "num_services",
        "has_protection_bundle",
        "is_month_to_month_echeck",
    }
    assert expected_cols.issubset(set(engineered.columns))

    # Row 0: tenure=0 -> avg_monthly_spend falls back to MonthlyCharges=55.0
    assert engineered.loc[0, "tenure_group"] == "0-12m"
    assert engineered.loc[0, "avg_monthly_spend"] == 55.0
    assert engineered.loc[0, "spend_ratio"] == pytest.approx(1.0)
    assert engineered.loc[0, "has_protection_bundle"] == 1
    assert engineered.loc[0, "is_month_to_month_echeck"] == 0

    # Row 1: tenure=10, TotalCharges=900 -> avg_monthly_spend=90.0, spend_ratio=95/90
    assert engineered.loc[1, "avg_monthly_spend"] == pytest.approx(90.0)
    assert engineered.loc[1, "spend_ratio"] == pytest.approx(95.0 / 90.0)
    assert engineered.loc[1, "has_protection_bundle"] == 0
    assert engineered.loc[1, "is_month_to_month_echeck"] == 1
    assert engineered.loc[1, "num_services"] == 5  # Phone, MultipleLines, StreamingTV, StreamingMovies, Fiber


def test_preprocessor_outputs_dense_finite_matrix():
    df = clean_churn_data(_sample_raw_df(include_target=False), is_training=False)
    engineered = FeatureEngineer().transform(df)
    preprocessor = build_preprocessor()
    transformed = preprocessor.fit_transform(engineered)

    assert transformed.shape[0] == 2
    assert np.isfinite(transformed).all()


def test_business_impact_and_threshold_optimization():
    cost_cfg = BusinessCostConfig(expected_gross_saved_ltv=200.0, intervention_cost=55.0)
    y_true = np.array([1, 1, 0, 0, 0])
    y_prob = np.array([0.85, 0.60, 0.40, 0.20, 0.10])

    best_t, best_val = find_optimal_threshold(y_true, y_prob, cost_config=cost_cfg)
    assert 0.40 < best_t <= 0.60
    assert best_val == pytest.approx(2 * 145.0)

    impact = compute_business_impact(y_true, (y_prob >= best_t).astype(int), cost_config=cost_cfg)
    assert impact["tp"] == 2
    assert impact["fp"] == 0
    assert impact["net_business_value"] == pytest.approx(290.0)
