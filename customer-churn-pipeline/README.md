# Customer Churn Prediction Pipeline & FastAPI Service

An end-to-end supervised machine learning pipeline that predicts customer churn for a subscription-based telecom business, optimizes model selection around retention business impact, and exposes the selected model as a production-ready **FastAPI** REST service.

## Project Structure

```text
customer-churn-pipeline/
├── artifacts/
│   └── best_churn_model.joblib       # Serialized best pipeline + threshold + metadata
├── data/
│   └── raw/
│       └── telco_churn.csv           # IBM Telco Customer Churn dataset (7,043 rows)
├── reports/
│   ├── evaluation_report.md          # Human-readable model comparison & business report
│   ├── model_comparison.json         # Full evaluation metrics & tuned hyperparameters
│   └── figures/
│       ├── roc_pr_curves.png         # ROC & Precision-Recall curves across models
│       ├── business_impact.png       # Net retention value vs. threshold & model comparison
│       └── best_model_diagnostics.png # Confusion matrix & top feature drivers
├── src/
│   └── churn_pipeline/
│       ├── config.py                 # Feature schemas, paths, business cost assumptions
│       ├── data.py                   # Data loading, cleaning, imputation, deduplication
│       ├── features.py               # Custom FeatureEngineer + ColumnTransformer
│       ├── evaluation.py             # ROC/PR/business metrics, threshold tuning, charts
│       ├── train.py                  # 5-fold Stratified CV tuning & model selection
│       ├── schemas.py                # Pydantic v2 request/response schemas
│       └── api.py                    # FastAPI REST API (/predict, /predict/batch, /health)
├── tests/
│   ├── test_pipeline.py              # Unit tests for cleaning, feature engineering, economics
│   └── test_api.py                   # FastAPI TestClient integration tests
├── Dockerfile
├── pyproject.toml
└── requirements.txt
```

## Pipeline Highlights

1. **Data Cleaning (`src/churn_pipeline/data.py`)**:
   - Deduplicates by `customerID`, strips whitespace, coerces `TotalCharges` to numeric, and imputes the 11 blank `TotalCharges` entries (for zero-tenure accounts as `$0.00` and any remaining via `MonthlyCharges * tenure`).
   - Encodes `Churn` (`Yes` -> `1`, `No` -> `0`) during training while sharing the exact same cleaning function at inference time.

2. **Feature Engineering & Preprocessing (`src/churn_pipeline/features.py`)**:
   - `tenure_group`: Lifecycle stage (`0-12m`, `13-24m`, `25-48m`, `49-72m`)
   - `avg_monthly_spend`: Historical spend (`TotalCharges / tenure`, falling back to `MonthlyCharges` when `tenure == 0`)
   - `spend_ratio`: Ratio of current `MonthlyCharges` to `avg_monthly_spend`
   - `num_services`: Total active phone, internet, security, and streaming subscriptions
   - `has_protection_bundle`: Flag for `OnlineSecurity` or `TechSupport` adoption
   - `is_month_to_month_echeck`: High-risk contract + payment combination
   - Numerical features are imputed and scaled with `StandardScaler`; categorical features are imputed and encoded with `OneHotEncoder(handle_unknown="ignore")`.

3. **Cross-Validated Training & Business-Impact Selection (`src/churn_pipeline/train.py`)**:
   - 80/20 stratified train/test split (`N_train = 5,634`, `N_test = 1,409`, 26.54% churn rate).
   - 5-fold `StratifiedKFold` hyperparameter tuning across 4 classifiers: `LogisticRegression`, `RandomForest`, `GradientBoosting`, and `XGBoost`.
   - Probability threshold is optimized on out-of-fold CV predictions (avoiding test leakage) using unit retention economics (`+$145` net value per retained churner, `-$55` cost per false alarm).

## Model Evaluation Results (Held-Out Test Set, N = 1,409)

| Model | CV ROC-AUC | Test ROC-AUC | Test PR-AUC | Threshold | Precision | Recall | F1 | Net Value | ROI |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **XGBoost** (Selected) | 0.8489 | **0.8481** | **0.6672** | 0.545 | 0.5331 | 0.7754 | 0.6318 | **$28,080.00** | **93.85%** |
| RandomForest | 0.8474 | 0.8415 | 0.6475 | 0.50 | 0.5212 | 0.7888 | 0.6277 | $27,870.00 | 89.53% |
| GradientBoosting | 0.8490 | 0.8453 | 0.6602 | 0.28 | 0.5205 | 0.7807 | 0.6246 | $27,545.00 | 89.27% |
| LogisticRegression | 0.8458 | 0.8428 | 0.6383 | 0.27 | 0.5069 | 0.7807 | 0.6147 | $26,720.00 | 84.34% |

- Naive **treat-all** baseline on the test set: `-$2,695.00` (net loss).
- **No-intervention** baseline: `$0.00`.

## Quickstart

### 1. Train & Evaluate the Pipeline

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m churn_pipeline.train
```

### 2. Run Automated Tests

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m pytest -v tests
```

### 3. Start the FastAPI Service

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m uvicorn churn_pipeline.api:app --host 0.0.0.0 --port 8000
```

Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs`.

### 4. Example Prediction Request

```bash
curl -X POST "http://127.0.0.1:8000/predict" \
  -H "Content-Type: application/json" \
  -d '{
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
    "TotalCharges": 159.70
  }'
```

### API Endpoints

- `GET /` — Service metadata and endpoint links
- `GET /health` — Health check and model readiness
- `GET /model/info` — Deployed model metrics, engineered features, and business assumptions
- `POST /predict` — Single customer churn probability, binary prediction, risk tier, and recommended retention action
- `POST /predict/batch` — Batch prediction for up to 500 customers
