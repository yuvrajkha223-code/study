"""Feature engineering and scikit-learn preprocessing pipeline."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from churn_pipeline.config import (
    ALL_CATEGORICAL_COLUMNS,
    ALL_NUMERIC_COLUMNS,
    SERVICE_COLUMNS,
)


class FeatureEngineer(BaseEstimator, TransformerMixin):
    """Create domain-specific customer churn features without target leakage.

    Engineered features:
    1. `tenure_group`: Categorical lifecycle bucket ('0-12m', '13-24m', '25-48m', '49-72m').
    2. `avg_monthly_spend`: Historical average monthly charge (`TotalCharges / tenure`),
       falling back to `MonthlyCharges` when `tenure == 0`.
    3. `spend_ratio`: Ratio of current `MonthlyCharges` to `avg_monthly_spend` to detect
       recent bill increases.
    4. `num_services`: Total count of active phone, internet, security, and streaming services.
    5. `has_protection_bundle`: Binary indicator for OnlineSecurity or TechSupport adoption.
    6. `is_month_to_month_echeck`: High-risk combination of month-to-month contract and
       electronic check payment method.
    """

    def fit(self, X: pd.DataFrame, y=None) -> "FeatureEngineer":
        return self

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        df = X.copy()

        tenure = pd.to_numeric(df["tenure"], errors="coerce").fillna(0.0)
        monthly = pd.to_numeric(df["MonthlyCharges"], errors="coerce").fillna(0.0)
        total = pd.to_numeric(df["TotalCharges"], errors="coerce").fillna(0.0)

        # 1. Tenure lifecycle group
        df["tenure_group"] = pd.cut(
            tenure,
            bins=[-1, 12, 24, 48, np.inf],
            labels=["0-12m", "13-24m", "25-48m", "49-72m"],
        ).astype(str)

        # 2. Average historical monthly spend
        avg_spend = np.where(tenure > 0, total / np.maximum(tenure, 1.0), monthly)
        df["avg_monthly_spend"] = np.round(avg_spend, 4)

        # 3. Current-to-historical spend ratio
        df["spend_ratio"] = np.where(
            df["avg_monthly_spend"] > 0,
            monthly / df["avg_monthly_spend"],
            1.0,
        )

        # 4. Total active subscribed services (add-ons + internet connectivity)
        service_count = np.zeros(len(df), dtype=int)
        for col in SERVICE_COLUMNS:
            if col in df.columns:
                service_count += (df[col].astype(str) == "Yes").astype(int).to_numpy()
        if "InternetService" in df.columns:
            service_count += (df["InternetService"].astype(str) != "No").astype(int).to_numpy()
        df["num_services"] = service_count

        # 5. Security / tech support protection bundle flag
        has_security = (
            (df["OnlineSecurity"].astype(str) == "Yes")
            if "OnlineSecurity" in df.columns
            else pd.Series(False, index=df.index)
        )
        has_support = (
            (df["TechSupport"].astype(str) == "Yes")
            if "TechSupport" in df.columns
            else pd.Series(False, index=df.index)
        )
        df["has_protection_bundle"] = (has_security | has_support).astype(int)

        # 6. High-risk payment + contract interaction
        is_mtm = (
            (df["Contract"].astype(str) == "Month-to-month")
            if "Contract" in df.columns
            else pd.Series(False, index=df.index)
        )
        is_echeck = (
            (df["PaymentMethod"].astype(str) == "Electronic check")
            if "PaymentMethod" in df.columns
            else pd.Series(False, index=df.index)
        )
        df["is_month_to_month_echeck"] = (is_mtm & is_echeck).astype(int)

        return df


def build_preprocessor() -> ColumnTransformer:
    """Build ColumnTransformer that scales numerical features and one-hot encodes categoricals."""
    numeric_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )

    categorical_pipeline = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            (
                "onehot",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
            ),
        ]
    )

    return ColumnTransformer(
        transformers=[
            ("num", numeric_pipeline, ALL_NUMERIC_COLUMNS),
            ("cat", categorical_pipeline, ALL_CATEGORICAL_COLUMNS),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )
