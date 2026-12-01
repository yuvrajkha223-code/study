"""FastAPI REST service exposing the trained customer churn prediction pipeline."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List

import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException, Request

from churn_pipeline import __version__
from churn_pipeline.config import MODEL_ARTIFACT_PATH
from churn_pipeline.data import clean_churn_data
from churn_pipeline.schemas import (
    BatchPredictionRequest,
    BatchPredictionResponse,
    CustomerFeatures,
    HealthResponse,
    ModelInfoResponse,
    PredictionResponse,
)

logger = logging.getLogger(__name__)


def _classify_risk_tier(probability: float, threshold: float) -> str:
    """Segment churn probability into actionable risk tiers."""
    if probability >= max(0.65, threshold + 0.15):
        return "High"
    if probability >= threshold:
        return "Medium"
    return "Low"


def _build_recommended_action(customer: CustomerFeatures, risk_tier: str) -> str:
    """Generate tailored retention guidance based on risk tier and customer profile."""
    if risk_tier == "Low":
        return "No immediate intervention required; continue standard engagement."

    drivers: List[str] = []
    if customer.Contract == "Month-to-month":
        drivers.append("offer 1-year contract upgrade discount")
    if customer.PaymentMethod == "Electronic check":
        drivers.append("incentivize autopay enrollment")
    if customer.InternetService != "No" and (
        customer.OnlineSecurity == "No" or customer.TechSupport == "No"
    ):
        drivers.append("bundle OnlineSecurity/TechSupport trial")
    if customer.tenure <= 12:
        drivers.append("schedule proactive onboarding check-in")

    action_detail = "; ".join(drivers) if drivers else "offer targeted loyalty discount"
    if risk_tier == "High":
        return f"High priority outreach: {action_detail}."
    return f"Proactive retention campaign: {action_detail}."


def load_model_bundle(artifact_path: Path | str | None = None) -> Dict[str, Any]:
    """Load the serialized joblib model bundle from disk."""
    resolved_path = Path(
        artifact_path
        or os.getenv("CHURN_MODEL_PATH", str(MODEL_ARTIFACT_PATH))
    )
    if not resolved_path.exists():
        raise FileNotFoundError(
            f"Model artifact not found at {resolved_path}. Run 'python -m churn_pipeline.train' first."
        )
    bundle = joblib.load(resolved_path)
    logger.info("Loaded model bundle '%s' from %s", bundle.get("model_name"), resolved_path)
    return bundle


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load the model bundle once on startup and store in app state."""
    try:
        app.state.model_bundle = load_model_bundle()
    except FileNotFoundError as exc:
        logger.warning("Starting API without loaded model: %s", exc)
        app.state.model_bundle = None
    yield


app = FastAPI(
    title="Customer Churn Prediction API",
    description=(
        "Production REST API for predicting subscription customer churn probability, "
        "binary churn decision, risk tier, and retention actions."
    ),
    version=__version__,
    lifespan=lifespan,
)


def _get_bundle_or_503(request: Request) -> Dict[str, Any]:
    bundle = getattr(request.app.state, "model_bundle", None)
    if bundle is None:
        raise HTTPException(
            status_code=503,
            detail="Model artifact is not loaded. Train the model before calling prediction endpoints.",
        )
    return bundle


def _predict_customers(
    customers: List[CustomerFeatures],
    bundle: Dict[str, Any],
) -> List[PredictionResponse]:
    """Run cleaning, feature engineering, preprocessing, and inference for a list of customers."""
    raw_records = [c.model_dump() for c in customers]
    raw_df = pd.DataFrame(raw_records)
    cleaned_df = clean_churn_data(raw_df, is_training=False)

    pipeline = bundle["pipeline"]
    threshold = float(bundle["threshold"])
    model_name = str(bundle["model_name"])

    probabilities = pipeline.predict_proba(cleaned_df)[:, 1]
    responses: List[PredictionResponse] = []
    for customer, prob in zip(customers, probabilities):
        prob_val = round(float(prob), 4)
        pred_binary = 1 if prob_val >= threshold else 0
        risk_tier = _classify_risk_tier(prob_val, threshold)
        responses.append(
            PredictionResponse(
                customerID=customer.customerID,
                churn_probability=prob_val,
                churn_prediction=pred_binary,
                churn_label="Yes" if pred_binary == 1 else "No",
                risk_tier=risk_tier,
                threshold_used=round(threshold, 4),
                recommended_action=_build_recommended_action(customer, risk_tier),
                model_name=model_name,
            )
        )
    return responses


@app.get("/", tags=["General"])
def root() -> Dict[str, Any]:
    """Root endpoint with API navigation links."""
    return {
        "service": "Customer Churn Prediction API",
        "version": __version__,
        "docs_url": "/docs",
        "health_url": "/health",
        "predict_url": "/predict",
    }


@app.get("/health", response_model=HealthResponse, tags=["Operations"])
def health_check(request: Request) -> HealthResponse:
    """Check service liveness and whether the ML model artifact is loaded."""
    bundle = getattr(request.app.state, "model_bundle", None)
    if bundle is None:
        return HealthResponse(status="degraded", model_loaded=False)
    return HealthResponse(
        status="healthy",
        model_loaded=True,
        model_name=str(bundle.get("model_name")),
        threshold=float(bundle.get("threshold", 0.5)),
    )


@app.get("/model/info", response_model=ModelInfoResponse, tags=["Operations"])
def model_info(request: Request) -> ModelInfoResponse:
    """Return metadata, performance metrics, and top features for the deployed model."""
    bundle = _get_bundle_or_503(request)
    top_features = [
        {"feature": name, "importance": score}
        for name, score in bundle.get("top_features", [])
    ]
    return ModelInfoResponse(
        model_name=str(bundle["model_name"]),
        trained_at_utc=str(bundle["trained_at_utc"]),
        dataset_rows=int(bundle["dataset_rows"]),
        threshold=float(bundle["threshold"]),
        engineered_features=list(bundle.get("engineered_features", [])),
        metrics=dict(bundle["metrics"]),
        business_config=dict(bundle["business_config"]),
        top_features=top_features,
    )


@app.post("/predict", response_model=PredictionResponse, tags=["Prediction"])
def predict_churn(customer: CustomerFeatures, request: Request) -> PredictionResponse:
    """Predict churn probability and binary outcome for a single customer."""
    bundle = _get_bundle_or_503(request)
    return _predict_customers([customer], bundle)[0]


@app.post("/predict/batch", response_model=BatchPredictionResponse, tags=["Prediction"])
def predict_churn_batch(
    payload: BatchPredictionRequest,
    request: Request,
) -> BatchPredictionResponse:
    """Predict churn for a batch of customers (up to 500 per request)."""
    bundle = _get_bundle_or_503(request)
    predictions = _predict_customers(payload.customers, bundle)
    predicted_churners = sum(p.churn_prediction for p in predictions)
    total = len(predictions)
    return BatchPredictionResponse(
        total_customers=total,
        predicted_churners=predicted_churners,
        predicted_churn_rate=round(predicted_churners / total, 4) if total else 0.0,
        predictions=predictions,
    )
