"""Seed Amazon DynamoDB table with structured items parsed from data/resume.json."""

from __future__ import annotations

import argparse
from pathlib import Path

import boto3

from resume_api.repository import DEFAULT_JSON_PATH, build_dynamodb_items, load_resume_from_json


def seed_table(
    table_name: str,
    json_path: Path | str = DEFAULT_JSON_PATH,
    region: str | None = None,
) -> int:
    """Load resume JSON and batch-write pk/sk items into DynamoDB."""
    resume_data = load_resume_from_json(json_path)
    items = build_dynamodb_items(resume_data)

    dynamodb = boto3.resource("dynamodb", region_name=region) if region else boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    with table.batch_writer() as batch:
        for item in items:
            batch.put_item(Item=item)

    return len(items)


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed DynamoDB resume table from data/resume.json")
    parser.add_argument("--table-name", default="ResumeDataTable-prod", help="Target DynamoDB table name")
    parser.add_argument("--json-path", default=str(DEFAULT_JSON_PATH), help="Path to resume.json")
    parser.add_argument("--region", default=None, help="AWS region override")
    args = parser.parse_args()

    count = seed_table(table_name=args.table_name, json_path=args.json_path, region=args.region)
    print(f"Successfully seeded {count} items into DynamoDB table '{args.table_name}'.")


if __name__ == "__main__":
    main()
