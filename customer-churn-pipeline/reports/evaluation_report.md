# Customer Churn Model Evaluation Report

## Selected Model: **XGBoost**

- **Selection Basis:** Highest expected net retention value on the held-out test set (`$28,080.00`, or `$19.93` per customer, vs. `$-2,695.00` for a naive treat-all campaign and `$0.00` for no intervention).
- **Test Discrimination:** ROC-AUC = `0.8481`, PR-AUC = `0.6672`
- **Operating Point:** Threshold = `0.55` (Precision = `0.5331`, Recall = `0.7754`, F1 = `0.6318`)

## Business Impact Assumptions

- Expected gross LTV saved per retained churner: `$200.00`
- Retention offer & outreach cost per flagged customer: `$55.00`
- Net gain per True Positive (TP): `+$145.00`
- Net cost per False Positive (FP): `-$55.00`
- Theoretical break-even probability: `0.275`

## Model Comparison (Held-Out Test Set, N = 1409)

| Model | CV ROC-AUC | Test ROC-AUC | Test PR-AUC | Threshold | Precision | Recall | F1 | Net Value ($) | Value/Cust ($) | ROI (%) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| XGBoost | 0.8489 | 0.8481 | 0.6672 | 0.55 | 0.5331 | 0.7754 | 0.6318 | $28,080.00 | $19.93 | 93.8% |
| RandomForest | 0.8474 | 0.8415 | 0.6475 | 0.50 | 0.5212 | 0.7888 | 0.6277 | $27,870.00 | $19.78 | 89.5% |
| GradientBoosting | 0.8490 | 0.8453 | 0.6602 | 0.28 | 0.5205 | 0.7807 | 0.6246 | $27,545.00 | $19.55 | 89.3% |
| LogisticRegression | 0.8458 | 0.8428 | 0.6383 | 0.27 | 0.5069 | 0.7807 | 0.6147 | $26,720.00 | $18.96 | 84.3% |

## Top Feature Drivers (XGBoost)

1. `Contract_Month-to-month` (0.2270)
2. `OnlineSecurity_No` (0.0971)
3. `is_month_to_month_echeck` (0.0798)
4. `TechSupport_No` (0.0614)
5. `Contract_Two year` (0.0551)
6. `InternetService_Fiber optic` (0.0459)
7. `Contract_One year` (0.0404)
8. `tenure_group_0-12m` (0.0324)
9. `InternetService_DSL` (0.0269)
10. `InternetService_No` (0.0243)
11. `OnlineSecurity_No internet service` (0.0196)
12. `StreamingMovies_Yes` (0.0190)
13. `tenure_group_49-72m` (0.0175)
14. `tenure` (0.0164)
15. `TotalCharges` (0.0134)
