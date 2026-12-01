"""AWS Lambda handlers for the Serverless Resume REST API."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, Optional

from resume_api.repository import ResumeRepository

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _response(status_code: int, body: Any) -> Dict[str, Any]:
    """Build an Amazon API Gateway Lambda Proxy Integration response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Content-Type,x-api-key",
            "Access-Control-Allow-Methods": "GET,OPTIONS",
        },
        "body": json.dumps(body, indent=2),
    }


def _handle_request(
    event: Dict[str, Any],
    fetcher: Callable[[ResumeRepository, Dict[str, str]], Any],
    repository: Optional[ResumeRepository] = None,
) -> Dict[str, Any]:
    """Shared execution wrapper providing consistent error handling and logging."""
    repo = repository or ResumeRepository()
    query_params = (event or {}).get("queryStringParameters") or {}
    try:
        payload = fetcher(repo, query_params)
        if payload == {} or payload == []:
            return _response(404, {"error": "No matching resume records found."})
        return _response(200, payload)
    except FileNotFoundError as exc:
        logger.error("Resume JSON missing: %s", exc)
        return _response(500, {"error": "Resume data source unavailable."})
    except Exception as exc:
        logger.exception("Unhandled error processing resume request: %s", exc)
        return _response(500, {"error": "Internal server error."})


def get_full_resume_handler(
    event: Dict[str, Any],
    context: Any = None,
    repository: Optional[ResumeRepository] = None,
) -> Dict[str, Any]:
    """GET /resume — Retrieve complete resume document."""
    return _handle_request(event, lambda r, _: r.get_full_resume(), repository=repository)


def get_personal_handler(
    event: Dict[str, Any],
    context: Any = None,
    repository: Optional[ResumeRepository] = None,
) -> Dict[str, Any]:
    """GET /resume/personal — Retrieve personal profile & summary."""
    return _handle_request(event, lambda r, _: r.get_personal(), repository=repository)


def get_experience_handler(
    event: Dict[str, Any],
    context: Any = None,
    repository: Optional[ResumeRepository] = None,
) -> Dict[str, Any]:
    """GET /resume/experience — Retrieve work experience (optional ?company= filter)."""
    return _handle_request(
        event,
        lambda r, q: {"experience": r.get_experience(company=q.get("company"))},
        repository=repository,
    )


def get_education_handler(
    event: Dict[str, Any],
    context: Any = None,
    repository: Optional[ResumeRepository] = None,
) -> Dict[str, Any]:
    """GET /resume/education — Retrieve education history."""
    return _handle_request(
        event,
        lambda r, _: {"education": r.get_education()},
        repository=repository,
    )


def get_skills_handler(
    event: Dict[str, Any],
    context: Any = None,
    repository: Optional[ResumeRepository] = None,
) -> Dict[str, Any]:
    """GET /resume/skills — Retrieve categorized skills (optional ?category= filter)."""
    return _handle_request(
        event,
        lambda r, q: r.get_skills(category=q.get("category")),
        repository=repository,
    )
