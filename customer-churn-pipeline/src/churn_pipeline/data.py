"""Data loading, validation, and cleaning utilities for customer churn data."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Tuple

import pandas as pd

from churn_pipeline.config import DATA_RAW_PATH, ID_COLUMN, TARGET_COLUMN

logger = logging.getLogger(__name__)


def load_raw_data(filepath: Path | str = DATA_RAW_PATH) -> pd.DataFrame:
    """Load the raw Telco Customer Churn CSV dataset."""
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(
            f"Dataset not found at {path}. Please place 'telco_churn.csv' in {path.parent}."
        )
    df = pd.read_csv(path)
    logger.info("Loaded raw dataset from %s with shape %s", path, df.shape)
    return df


def clean_churn_data(df: pd.DataFrame, is_training: bool = True) -> pd.DataFrame:
    """Clean raw churn dataframe consistently for both training and inference.

    Steps:
    1. Strip leading/trailing whitespace from string/object columns.
    2. Drop duplicate customer rows (if customerID is present) and remove ID column.
    3. Coerce `TotalCharges` to numeric; impute missing values for zero-tenure
       customers as 0.0 and any remaining missing values with `MonthlyCharges * tenure`.
    4. Convert `SeniorCitizen` to integer (0/1) if needed.
    5. When `is_training=True`, encode target `Churn` ('Yes' -> 1, 'No' -> 0).
    """
    cleaned = df.copy()

    # Strip whitespace in all string columns
    object_cols = cleaned.select_dtypes(include=["object", "string"]).columns
    for col in object_cols:
        cleaned[col] = cleaned[col].astype(str).str.strip()
        cleaned.loc[cleaned[col].isin(["", "nan", "None", "NA"]), col] = pd.NA

    # Deduplicate by customerID if available, then drop identifier
    if ID_COLUMN in cleaned.columns:
        before = len(cleaned)
        cleaned = cleaned.drop_duplicates(subset=[ID_COLUMN]).reset_index(drop=True)
        dropped = before - len(cleaned)
        if dropped > 0:
            logger.info("Dropped %d duplicate customerID rows", dropped)
        cleaned = cleaned.drop(columns=[ID_COLUMN])

    # Coerce numerical columns
    cleaned["tenure"] = pd.to_numeric(cleaned["tenure"], errors="coerce").fillna(0).astype(int)
    cleaned["MonthlyCharges"] = pd.to_numeric(cleaned["MonthlyCharges"], errors="coerce")
    cleaned["TotalCharges"] = pd.to_numeric(cleaned["TotalCharges"], errors="coerce")
    cleaned["SeniorCitizen"] = pd.to_numeric(cleaned["SeniorCitizen"], errors="coerce").fillna(0).astype(int)

    # Handle missing MonthlyCharges if any appear in raw/inference data
    if cleaned["MonthlyCharges"].isna().any():
        median_monthly = cleaned["MonthlyCharges"].median()
        fallback = 0.0 if pd.isna(median_monthly) else float(median_monthly)
        cleaned["MonthlyCharges"] = cleaned["MonthlyCharges"].fillna(fallback)

    # Handle missing TotalCharges (11 blank rows in Telco dataset correspond to tenure == 0)
    missing_total = cleaned["TotalCharges"].isna()
    if missing_total.any():
        logger.info("Imputing %d missing TotalCharges values", int(missing_total.sum()))
        zero_tenure_mask = missing_total & (cleaned["tenure"] == 0)
        cleaned.loc[zero_tenure_mask, "TotalCharges"] = 0.0
        still_missing = cleaned["TotalCharges"].isna()
        if still_missing.any():
            cleaned.loc[still_missing, "TotalCharges"] = (
                cleaned.loc[still_missing, "MonthlyCharges"] * cleaned.loc[still_missing, "tenure"]
            )

    if is_training:
        if TARGET_COLUMN not in cleaned.columns:
            raise ValueError(f"Expected target column '{TARGET_COLUMN}' in training data.")
        cleaned = cleaned.dropna(subset=[TARGET_COLUMN]).copy()
        if cleaned[TARGET_COLUMN].dtype == object or str(cleaned[TARGET_COLUMN].dtype) == "string":
            cleaned[TARGET_COLUMN] = cleaned[TARGET_COLUMN].map({"Yes": 1, "No": 0})
        cleaned[TARGET_COLUMN] = cleaned[TARGET_COLUMN].astype(int)

    return cleaned


def split_features_target(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.Series]:
    """Separate cleaned dataframe into feature matrix X and binary target y."""
    if TARGET_COLUMN not in df.columns:
        raise ValueError(f"Target column '{TARGET_COLUMN}' not found in dataframe.")
    X = df.drop(columns=[TARGET_COLUMN]).copy()
    y = df[TARGET_COLUMN].copy()
    return X, y
