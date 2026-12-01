"""Pydantic schemas for FastAPI churn prediction request and response payloads."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CustomerFeatures(BaseModel):
    """Input customer attributes for churn risk prediction."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "customerID": "7590-VHVEG",
                "gender": "Female",
                "SeniorCitizen": 0,
                "Partner": "Yes",
                "Dependents": "No",
                "tenure": 2,
                "PhoneService": "Yes",
                "MultipleLines": "No",
                "InternetService": "Fiber optic",
                "OnlineSecurity": "No",
                "OnlineBackup": "No",
                "DeviceProtection": "No",
                "TechSupport": "No",
                "StreamingTV": "Yes",
                "StreamingMovies": "No",
                "Contract": "Month-to-month",
                "PaperlessBilling": "Yes",
                "PaymentMethod": "Electronic check",
                "MonthlyCharges": 79.85,
                "TotalCharges": 159.70,
            }
        }
    )

    customerID: Optional[str] = Field(
        default=None,
        description="Optional unique customer identifier for request tracing.",
    )
    gender: Literal["Female", "Male"] = Field(description="Customer gender.")
    SeniorCitizen: Literal[0, 1] = Field(description="Whether customer is a senior citizen (1) or not (0).")
    Partner: Literal["Yes", "No"] = Field(description="Whether customer has a partner.")
    Dependents: Literal["Yes", "No"] = Field(description="Whether customer has dependents.")
    tenure: int = Field(ge=0, le=120, description="Months the customer has stayed with the company.")
    PhoneService: Literal["Yes", "No"] = Field(description="Whether customer has phone service.")
    MultipleLines: Literal["Yes", "No", "No phone service"] = Field(
        description="Whether customer has multiple phone lines."
    )
    InternetService: Literal["DSL", "Fiber optic", "No"] = Field(
        description="Customer internet service provider type."
    )
    OnlineSecurity: Literal["Yes", "No", "No internet service"] = Field(
        description="Whether customer has online security add-on."
    )
    OnlineBackup: Literal["Yes", "No", "No internet service"] = Field(
        description="Whether customer has online backup add-on."
    )
    DeviceProtection: Literal["Yes", "No", "No internet service"] = Field(
        description="Whether customer has device protection add-on."
    )
    TechSupport: Literal["Yes", "No", "No internet service"] = Field(
        description="Whether customer has tech support add-on."
    )
    StreamingTV: Literal["Yes", "No", "No internet service"] = Field(
        description="Whether customer has streaming TV add-on."
    )
    StreamingMovies: Literal["Yes", "No", "No internet service"] = Field(
        description="Whether customer has streaming movies add-on."
    )
    Contract: Literal["Month-to-month", "One year", "Two year"] = Field(
        description="Customer contract term."
    )
    PaperlessBilling: Literal["Yes", "No"] = Field(description="Whether customer uses paperless billing.")
    PaymentMethod: Literal[
        "Electronic check",
        "Mailed check",
        "Bank transfer (automatic)",
        "Credit card (automatic)",
    ] = Field(description="Customer payment method.")
    MonthlyCharges: float = Field(ge=0.0, le=1000.0, description="Current monthly charge in USD.")
    TotalCharges: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Cumulative charges in USD. If omitted, estimated from tenure * MonthlyCharges.",
    )

    @model_validator(mode="after")
    def fill_total_charges_if_missing(self) -> "CustomerFeatures":
        if self.TotalCharges is None:
            self.TotalCharges = round(float(self.tenure) * float(self.MonthlyCharges), 2)
        return self


class PredictionResponse(BaseModel):
    """Single customer churn prediction output."""

    customerID: Optional[str] = None
    churn_probability: float = Field(ge=0.0, le=1.0, description="Predicted probability of churn.")
    churn_prediction: Literal[0, 1] = Field(description="Binary churn prediction (1 = Churn, 0 = Retain).")
    churn_label: Literal["Yes", "No"] = Field(description="Human-readable churn label.")
    risk_tier: Literal["Low", "Medium", "High"] = Field(description="Actionable risk segmentation.")
    threshold_used: float = Field(description="Decision threshold optimized for net retention value.")
    recommended_action: str = Field(description="Targeted retention recommendation.")
    model_name: str = Field(description="Name of the deployed model.")


class BatchPredictionRequest(BaseModel):
    """Batch prediction payload containing up to 500 customer records."""

    customers: List[CustomerFeatures] = Field(min_length=1, max_length=500)


class BatchPredictionResponse(BaseModel):
    """Batch prediction output with aggregate summary statistics."""

    total_customers: int
    predicted_churners: int
    predicted_churn_rate: float
    predictions: List[PredictionResponse]


class HealthResponse(BaseModel):
    """Service health and model readiness response."""

    status: Literal["healthy", "degraded"]
    model_loaded: bool
    model_name: Optional[str] = None
    threshold: Optional[float] = None


class ModelInfoResponse(BaseModel):
    """Deployed model metadata, metrics, and business assumptions."""

    model_name: str
    trained_at_utc: str
    dataset_rows: int
    threshold: float
    engineered_features: List[str]
    metrics: Dict[str, Any]
    business_config: Dict[str, float]
    top_features: List[Dict[str, Any]]
