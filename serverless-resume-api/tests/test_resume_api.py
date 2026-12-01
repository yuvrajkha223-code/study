"""Unit, integration, and SAM template lint tests for the Serverless Resume API."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient

from resume_api.handlers import (
    get_education_handler,
    get_experience_handler,
    get_full_resume_handler,
    get_personal_handler,
    get_skills_handler,
)
from resume_api.local_server import create_app
from resume_api.repository import (
    DEFAULT_PARTITION_KEY,
    ResumeRepository,
    build_dynamodb_items,
    load_resume_from_json,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAM_TEMPLATE = PROJECT_ROOT / "template.yaml"


class FakeDynamoTable:
    """Minimal in-memory DynamoDB Table supporting get_item and query."""

    def __init__(self, items: List[Dict[str, Any]]) -> None:
        self.items = {(item["pk"], item["sk"]): item for item in items}

    def get_item(self, Key: Dict[str, str]) -> Dict[str, Any]:
        item = self.items.get((Key["pk"], Key["sk"]))
        return {"Item": item} if item else {}

    def query(self, KeyConditionExpression: Any) -> Dict[str, Any]:
        # Support Key("pk").eq(...) & Key("sk").begins_with(...)
        # Extract condition values cleanly from boto3 ConditionBase
        expr = KeyConditionExpression
        pk_val = DEFAULT_PARTITION_KEY
        sk_prefix = ""
        if hasattr(expr, "_values") and len(expr._values) == 2:
            left, right = expr._values
            pk_val = left._values[1]
            sk_prefix = right._values[1]
        matched = [
            v
            for (pk, sk), v in sorted(self.items.items())
            if pk == pk_val and sk.startswith(sk_prefix)
        ]
        return {"Items": matched}


class FakeDynamoResource:
    def __init__(self, table: FakeDynamoTable) -> None:
        self._table = table

    def Table(self, name: str) -> FakeDynamoTable:
        return self._table


def test_sam_template_passes_cfn_lint():
    cfn_lint_exe = Path(sys.executable).parent / ("cfn-lint.exe" if sys.platform == "win32" else "cfn-lint")
    proc = subprocess.run(
        [str(cfn_lint_exe), str(SAM_TEMPLATE)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"cfn-lint failed:\n{proc.stdout}\n{proc.stderr}"


def test_dynamodb_item_mapping_and_repository_modes():
    raw = load_resume_from_json()
    items = build_dynamodb_items(raw)
    keys = {(item["pk"], item["sk"]) for item in items}

    assert (DEFAULT_PARTITION_KEY, "META#personal") in keys
    assert (DEFAULT_PARTITION_KEY, "META#skills") in keys
    assert (DEFAULT_PARTITION_KEY, "EXP#01") in keys
    assert (DEFAULT_PARTITION_KEY, "EDU#01") in keys

    json_repo = ResumeRepository(data_source="json")
    dynamo_repo = ResumeRepository(
        data_source="dynamodb",
        dynamodb_resource=FakeDynamoResource(FakeDynamoTable(items)),
    )

    assert json_repo.get_personal() == dynamo_repo.get_personal()
    assert json_repo.get_experience() == dynamo_repo.get_experience()
    assert json_repo.get_education() == dynamo_repo.get_education()
    assert json_repo.get_skills() == dynamo_repo.get_skills()


def test_lambda_handlers_direct_invocation():
    repo = ResumeRepository(data_source="json")

    full_resp = get_full_resume_handler({}, repository=repo)
    assert full_resp["statusCode"] == 200
    assert "personal" in json.loads(full_resp["body"])

    personal_resp = get_personal_handler({}, repository=repo)
    assert personal_resp["statusCode"] == 200
    assert json.loads(personal_resp["body"])["full_name"] == "Alex Rivera"

    exp_filtered = get_experience_handler(
        {"queryStringParameters": {"company": "Nimbus"}},
        repository=repo,
    )
    assert exp_filtered["statusCode"] == 200
    assert len(json.loads(exp_filtered["body"])["experience"]) == 1

    edu_resp = get_education_handler({}, repository=repo)
    assert edu_resp["statusCode"] == 200
    assert len(json.loads(edu_resp["body"])["education"]) >= 1

    skills_filtered = get_skills_handler(
        {"queryStringParameters": {"category": "languages"}},
        repository=repo,
    )
    assert skills_filtered["statusCode"] == 200
    assert "Python" in json.loads(skills_filtered["body"])["languages"]

    skills_missing = get_skills_handler(
        {"queryStringParameters": {"category": "nonexistent"}},
        repository=repo,
    )
    assert skills_missing["statusCode"] == 404


def test_api_gateway_auth_and_throttling():
    local_app = create_app(expected_api_key="test-key-999", rate_limit=1.0, burst_limit=3.0)
    with TestClient(local_app) as client:
        # Missing or wrong API key -> 403
        assert client.get("/resume/personal").status_code == 403
        assert client.get("/resume/personal", headers={"x-api-key": "wrong"}).status_code == 403

        # Burst of 3 requests succeeds, 4th exceeds burst limit -> 429
        headers = {"x-api-key": "test-key-999"}
        assert client.get("/resume/personal", headers=headers).status_code == 200
        assert client.get("/resume/experience", headers=headers).status_code == 200
        assert client.get("/resume/education", headers=headers).status_code == 200
        throttled = client.get("/resume/skills", headers=headers)
        assert throttled.status_code == 429
        assert throttled.headers.get("Retry-After") == "1"
