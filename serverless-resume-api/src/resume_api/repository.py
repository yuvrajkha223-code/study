"""Resume data repository supporting both JSON file storage and Amazon DynamoDB."""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

import boto3
from boto3.dynamodb.conditions import Key

DEFAULT_JSON_PATH = Path(__file__).resolve().parents[2] / "data" / "resume.json"
DEFAULT_PARTITION_KEY = "RESUME#default"


def _convert_decimals(obj: Any) -> Any:
    """Recursively convert DynamoDB Decimal values into standard Python int/float."""
    if isinstance(obj, list):
        return [_convert_decimals(v) for v in obj]
    if isinstance(obj, dict):
        return {k: _convert_decimals(v) for k, v in obj.items()}
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    return obj


def load_resume_from_json(json_path: Path | str | None = None) -> Dict[str, Any]:
    """Load complete resume document from the local JSON file."""
    path = Path(json_path or os.getenv("RESUME_JSON_PATH", str(DEFAULT_JSON_PATH)))
    if not path.exists():
        raise FileNotFoundError(f"Resume JSON file not found at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def build_dynamodb_items(resume_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Transform resume JSON into single-table DynamoDB items with pk and sk."""
    resume_id = resume_data.get("resume_id", "default")
    pk = f"RESUME#{resume_id}"
    items: List[Dict[str, Any]] = [
        {
            "pk": pk,
            "sk": "META#personal",
            "section": "personal",
            "data": resume_data["personal"],
        }
    ]

    for idx, exp in enumerate(resume_data.get("experience", []), start=1):
        items.append(
            {
                "pk": pk,
                "sk": f"EXP#{exp.get('id', f'{idx:02d}')}",
                "section": "experience",
                "data": exp,
            }
        )

    for idx, edu in enumerate(resume_data.get("education", []), start=1):
        items.append(
            {
                "pk": pk,
                "sk": f"EDU#{edu.get('id', f'{idx:02d}')}",
                "section": "education",
                "data": edu,
            }
        )

    items.append(
        {
            "pk": pk,
            "sk": "META#skills",
            "section": "skills",
            "data": resume_data.get("skills", {}),
        }
    )
    return items


class ResumeRepository:
    """Unified repository reading from DynamoDB (when configured) or JSON file."""

    def __init__(
        self,
        data_source: Optional[str] = None,
        table_name: Optional[str] = None,
        json_path: Optional[Path | str] = None,
        dynamodb_resource: Optional[Any] = None,
    ) -> None:
        self.data_source = (data_source or os.getenv("DATA_SOURCE", "json")).lower()
        self.table_name = table_name or os.getenv("RESUME_TABLE_NAME", "ResumeDataTable")
        self.json_path = json_path or os.getenv("RESUME_JSON_PATH", str(DEFAULT_JSON_PATH))
        self._dynamodb = dynamodb_resource

    def _get_table(self) -> Any:
        if self._dynamodb is None:
            self._dynamodb = boto3.resource("dynamodb")
        return self._dynamodb.Table(self.table_name)

    def _query_dynamodb_section(self, sk_prefix: str, pk: str = DEFAULT_PARTITION_KEY) -> List[Dict[str, Any]]:
        table = self._get_table()
        resp = table.query(
            KeyConditionExpression=Key("pk").eq(pk) & Key("sk").begins_with(sk_prefix)
        )
        items = _convert_decimals(resp.get("Items", []))
        return [item["data"] for item in items]

    def get_personal(self) -> Dict[str, Any]:
        if self.data_source == "dynamodb":
            table = self._get_table()
            resp = table.get_item(Key={"pk": DEFAULT_PARTITION_KEY, "sk": "META#personal"})
            item = resp.get("Item")
            if item:
                return _convert_decimals(item["data"])
            # Fallback to JSON if table has not been seeded yet
        return load_resume_from_json(self.json_path)["personal"]

    def get_experience(self, company: Optional[str] = None) -> List[Dict[str, Any]]:
        if self.data_source == "dynamodb":
            records = self._query_dynamodb_section("EXP#")
            if not records:
                records = load_resume_from_json(self.json_path)["experience"]
        else:
            records = load_resume_from_json(self.json_path)["experience"]

        if company:
            needle = company.strip().lower()
            records = [r for r in records if needle in r.get("company", "").lower()]
        return records

    def get_education(self) -> List[Dict[str, Any]]:
        if self.data_source == "dynamodb":
            records = self._query_dynamodb_section("EDU#")
            if records:
                return records
        return load_resume_from_json(self.json_path)["education"]

    def get_skills(self, category: Optional[str] = None) -> Dict[str, Any]:
        if self.data_source == "dynamodb":
            table = self._get_table()
            resp = table.get_item(Key={"pk": DEFAULT_PARTITION_KEY, "sk": "META#skills"})
            item = resp.get("Item")
            skills = _convert_decimals(item["data"]) if item else load_resume_from_json(self.json_path)["skills"]
        else:
            skills = load_resume_from_json(self.json_path)["skills"]

        if category:
            cat_key = category.strip().lower()
            if cat_key not in skills:
                return {}
            return {cat_key: skills[cat_key]}
        return skills

    def get_full_resume(self) -> Dict[str, Any]:
        return {
            "personal": self.get_personal(),
            "experience": self.get_experience(),
            "education": self.get_education(),
            "skills": self.get_skills(),
            "source": self.data_source,
        }
