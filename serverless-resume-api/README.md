# Serverless Resume API on AWS

A production-ready serverless REST API serving professional resume data via **Amazon API Gateway**, **AWS Lambda (Python 3.11)**, **Amazon DynamoDB**, **API Key + Usage Plan throttling**, and **AWS SAM Infrastructure as Code**.

## Project Structure

```text
serverless-resume-api/
├── data/
│   └── resume.json                          # Structured resume JSON source
├── scripts/
│   ├── create_and_seed_dynamodb.ps1         # AWS CLI script (PowerShell) to create & seed DynamoDB
│   ├── create_and_seed_dynamodb.sh          # AWS CLI script (Bash) to create & seed DynamoDB
│   └── seed_dynamodb.py                     # Batch writer transforming resume.json -> pk/sk items
├── src/
│   └── resume_api/
│       ├── repository.py                    # Dual-mode repository (DynamoDB pk/sk + JSON fallback)
│       ├── handlers.py                      # AWS Lambda handlers for all REST endpoints
│       └── local_server.py                  # Local API Gateway emulator (x-api-key + throttling)
├── tests/
│   └── test_resume_api.py                   # cfn-lint + repository + Lambda + auth/throttle tests
├── template.yaml                            # AWS SAM IaC template (API Gateway, UsagePlan, Lambdas, DDB)
├── pyproject.toml
└── requirements.txt
```

## API Endpoints

All endpoints require an `x-api-key` header and are governed by an API Gateway Usage Plan (`RateLimit: 10 req/s`, `BurstLimit: 20`, `Quota: 1,000 req/day`):

- `GET /resume` — Full structured resume
- `GET /resume/personal` — Personal profile & summary
- `GET /resume/experience` — Chronological work experience (optional `?company=` filter)
- `GET /resume/education` — Academic degrees & coursework
- `GET /resume/skills` — Categorized skills & certifications (optional `?category=` filter)

## DynamoDB Single-Table Schema

- **Table Name:** `ResumeDataTable-<stage>` (`PAY_PER_REQUEST`, encrypted at rest, PITR enabled)
- **Partition Key (`pk`, String):** `RESUME#default`
- **Sort Key (`sk`, String):**
  - `META#personal`
  - `META#skills`
  - `EXP#01`, `EXP#02`, ...
  - `EDU#01`, ...

## Deployment (AWS SAM + AWS CLI)

### Option A — Deploy Full Stack via AWS SAM

```bash
sam build
sam deploy --guided
```

Retrieve the generated API key value after deployment:

```bash
aws apigateway get-api-key --api-key <ResumeApiKeyId> --include-value --query value --output text
```

Seed the created DynamoDB table from `data/resume.json`:

```bash
PYTHONPATH=src python scripts/seed_dynamodb.py --table-name ResumeDataTable-prod
```

### Option B — Create DynamoDB Table via AWS CLI First

```powershell
.\scripts\create_and_seed_dynamodb.ps1 -TableName ResumeDataTable-prod -Region us-east-1
```

## Local Testing & Preview

### 1. Validate SAM Template & Run Pytest

```powershell
cd C:\Users\khadk\.gemini\antigravity\scratch\serverless-resume-api
$env:PYTHONPATH = "src"
.\.venv\Scripts\cfn-lint.exe template.yaml
.\.venv\Scripts\python.exe -m pytest -v tests
```

### 2. Run Local API Gateway Simulator

```powershell
.\.venv\Scripts\python.exe -m uvicorn resume_api.local_server:app --host 127.0.0.1 --port 8000
```

Query with the default local API key:

```bash
curl -H "x-api-key: dev-resume-api-key-12345" http://127.0.0.1:8000/resume/personal
```
