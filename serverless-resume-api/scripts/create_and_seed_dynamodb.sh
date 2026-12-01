#!/usr/bin/env bash
set -euo pipefail

TABLE_NAME="${1:-ResumeDataTable-prod}"
REGION="${2:-us-east-1}"

echo "Creating DynamoDB table '${TABLE_NAME}' in ${REGION}..."
aws dynamodb create-table \
  --table-name "${TABLE_NAME}" \
  --attribute-definitions AttributeName=pk,AttributeType=S AttributeName=sk,AttributeType=S \
  --key-schema AttributeName=pk,KeyType=HASH AttributeName=sk,KeyType=RANGE \
  --billing-mode PAY_PER_REQUEST \
  --region "${REGION}"

echo "Waiting for table '${TABLE_NAME}' to become ACTIVE..."
aws dynamodb wait table-exists --table-name "${TABLE_NAME}" --region "${REGION}"

echo "Seeding table from data/resume.json..."
PYTHONPATH=src python3 scripts/seed_dynamodb.py --table-name "${TABLE_NAME}" --region "${REGION}"
