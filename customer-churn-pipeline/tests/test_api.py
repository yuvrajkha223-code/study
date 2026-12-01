"""Integration tests for the FastAPI churn prediction service."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from churn_pipeline.api import app
from churn_pipeline.config import MODEL_ARTIFACT_PATH

HIGH_RISK_CUSTOMER = {
    "customerID": "TEST-HIGH-01",
    "gender": "Female",
    "SeniorCitizen": 0,
    "Partner": "No",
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
    "StreamingMovies": "Yes",
    "Contract": "Month-to-month",
    "PaperlessBilling": "Yes",
    "PaymentMethod": "Electronic check",
    "MonthlyCharges": 94.50,
    "TotalCharges": 189.00,
}

LOW_RISK_CUSTOMER = {
    "customerID": "TEST-LOW-02",
    "gender": "Male",
    "SeniorCitizen": 0,
    "Partner": "Yes",
    "Dependents": "Yes",
    "tenure": 64,
    "PhoneService": "Yes",
    "MultipleLines": "Yes",
    "InternetService": "DSL",
    "OnlineSecurity": "Yes",
    "OnlineBackup": "Yes",
    "DeviceProtection": "Yes",
    "TechSupport": "Yes",
    "StreamingTV": "No",
    "StreamingMovies": "No",
    "Contract": "Two year",
    "PaperlessBilling": "No",
    "PaymentMethod": "Credit card (automatic)",
    "MonthlyCharges": 62.30,
}


@pytest.fixture(scope="module")
def client():
    if not MODEL_ARTIFACT_PATH.exists():
        pytest.skip("Trained model artifact not found; run training before API tests.")
    with TestClient(app) as test_client:
        yield test_client


def test_root_and_health_endpoints(client: TestClient):
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert root_resp.json()["service"] == "Customer Churn Prediction API"

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    health_data = health_resp.json()
    assert health_data["status"] == "healthy"
    assert health_data["model_loaded"] is True
    assert isinstance(health_data["model_name"], str)


def test_model_info_endpoint(client: TestClient):
    resp = client.get("/model/info")
    assert resp.status_code == 200
    data = resp.json()
    assert data["dataset_rows"] == 7043
    assert len(data["engineered_features"]) >= 3
    assert "roc_auc" in data["metrics"]
    assert "pr_auc" in data["metrics"]


def test_predict_single_high_and_low_risk(client: TestClient):
    high_resp = client.post("/predict", json=HIGH_RISK_CUSTOMER)
    assert high_resp.status_code == 200
    high_data = high_resp.json()
    assert high_data["customerID"] == "TEST-HIGH-01"
    assert 0.0 <= high_data["churn_probability"] <= 1.0
    assert high_data["churn_prediction"] in (0, 1)
    assert high_data["churn_label"] == ("Yes" if high_data["churn_prediction"] == 1 else "No")

    # LOW_RISK_CUSTOMER intentionally omits TotalCharges to test automatic estimation
    low_resp = client.post("/predict", json=LOW_RISK_CUSTOMER)
    assert low_resp.status_code == 200
    low_data = low_resp.json()
    assert 0.0 <= low_data["churn_probability"] <= 1.0
    assert high_data["churn_probability"] > low_data["churn_probability"]


def test_predict_validation_error(client: TestClient):
    invalid = dict(HIGH_RISK_CUSTOMER)
    invalid["tenure"] = -3
    resp = client.post("/predict", json=invalid)
    assert resp.status_code == 422


def test_predict_batch_endpoint(client: TestClient):
    resp = client.post(
        "/predict/batch",
        json={"customers": [HIGH_RISK_CUSTOMER, LOW_RISK_CUSTOMER]},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_customers"] == 2
    assert len(data["predictions"]) == 2
    assert 0.0 <= data["predicted_churn_rate"] <= 1.0
