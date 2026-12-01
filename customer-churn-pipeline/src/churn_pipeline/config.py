"""Configuration constants and domain settings for the churn prediction pipeline."""

from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
SRC_DIR = PACKAGE_DIR.parent
PROJECT_ROOT = SRC_DIR.parent

DATA_RAW_PATH = PROJECT_ROOT / "data" / "raw" / "telco_churn.csv"
DATA_PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
MODEL_ARTIFACT_PATH = ARTIFACTS_DIR / "best_churn_model.joblib"
REPORTS_DIR = PROJECT_ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"

RANDOM_STATE = 42
TEST_SIZE = 0.20
CV_FOLDS = 5

ID_COLUMN = "customerID"
TARGET_COLUMN = "Churn"

RAW_NUMERIC_COLUMNS = [
    "SeniorCitizen",
    "tenure",
    "MonthlyCharges",
    "TotalCharges",
]

RAW_CATEGORICAL_COLUMNS = [
    "gender",
    "Partner",
    "Dependents",
    "PhoneService",
    "MultipleLines",
    "InternetService",
    "OnlineSecurity",
    "OnlineBackup",
    "DeviceProtection",
    "TechSupport",
    "StreamingTV",
    "StreamingMovies",
    "Contract",
    "PaperlessBilling",
    "PaymentMethod",
]

ENGINEERED_NUMERIC_COLUMNS = [
    "avg_monthly_spend",
    "spend_ratio",
    "num_services",
    "has_protection_bundle",
    "is_month_to_month_echeck",
]

ENGINEERED_CATEGORICAL_COLUMNS = [
    "tenure_group",
]

ALL_NUMERIC_COLUMNS = RAW_NUMERIC_COLUMNS + ENGINEERED_NUMERIC_COLUMNS
ALL_CATEGORICAL_COLUMNS = RAW_CATEGORICAL_COLUMNS + ENGINEERED_CATEGORICAL_COLUMNS

SERVICE_COLUMNS = [
    "PhoneService",
    "MultipleLines",
    "OnlineSecurity",
    "OnlineBackup",
    "DeviceProtection",
    "TechSupport",
    "StreamingTV",
    "StreamingMovies",
]


@dataclass(frozen=True)
class BusinessCostConfig:
    """Unit economics used to evaluate retention campaign business impact.

    Assumptions:
    - Expected gross LTV saved by successfully retaining a true churner: $200
      (e.g., $500 customer LTV * 40% campaign save rate).
    - Cost of retention incentive + outreach per flagged customer: $55.
    - Net value of a True Positive (TP): $200 - $55 = +$145.
    - Net value of a False Positive (FP): -$55 (wasted incentive).
    - Baseline (no intervention): $0 net value.
    """

    expected_gross_saved_ltv: float = 200.0
    intervention_cost: float = 55.0

    @property
    def tp_net_value(self) -> float:
        return self.expected_gross_saved_ltv - self.intervention_cost

    @property
    def fp_net_value(self) -> float:
        return -self.intervention_cost

    @property
    def breakeven_probability(self) -> float:
        return self.intervention_cost / self.expected_gross_saved_ltv


DEFAULT_BUSINESS_CONFIG = BusinessCostConfig()
