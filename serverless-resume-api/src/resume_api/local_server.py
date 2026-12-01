"""Local API Gateway emulator for testing Lambda handlers, x-api-key auth, and throttling."""

from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from resume_api import __version__
from resume_api.handlers import (
    get_education_handler,
    get_experience_handler,
    get_full_resume_handler,
    get_personal_handler,
    get_skills_handler,
)


class TokenBucketLimiter:
    """In-memory token bucket mimicking API Gateway Usage Plan rate/burst limits."""

    def __init__(self, rate_limit: float = 10.0, burst_limit: float = 20.0) -> None:
        self.rate_limit = rate_limit
        self.burst_limit = burst_limit
        self._buckets: Dict[str, tuple[float, float]] = {}

    def allow(self, api_key: str) -> bool:
        now = time.monotonic()
        tokens, last = self._buckets.get(api_key, (self.burst_limit, now))
        elapsed = max(0.0, now - last)
        tokens = min(self.burst_limit, tokens + elapsed * self.rate_limit)
        if tokens < 1.0:
            self._buckets[api_key] = (tokens, now)
            return False
        self._buckets[api_key] = (tokens - 1.0, now)
        return True


def create_app(
    expected_api_key: Optional[str] = None,
    rate_limit: float = 10.0,
    burst_limit: float = 20.0,
) -> FastAPI:
    """Create FastAPI local emulator enforcing API key auth and rate throttling."""
    configured_key = expected_api_key or os.getenv("RESUME_API_KEY", "dev-resume-api-key-12345")
    limiter = TokenBucketLimiter(rate_limit=rate_limit, burst_limit=burst_limit)

    api = FastAPI(
        title="Serverless Resume API (Local API Gateway Simulator)",
        version=__version__,
        description="Simulates Amazon API Gateway x-api-key authentication and Usage Plan throttling over the Lambda handlers.",
    )

    def _invoke_lambda(
        handler: Callable[[Dict[str, Any], Any], Dict[str, Any]],
        request: Request,
        x_api_key: Optional[str],
    ) -> JSONResponse:
        if not x_api_key or x_api_key != configured_key:
            raise HTTPException(status_code=403, detail="Forbidden: invalid or missing x-api-key.")
        if not limiter.allow(x_api_key):
            raise HTTPException(
                status_code=429,
                detail="Too Many Requests: Usage Plan rate limit exceeded.",
                headers={"Retry-After": "1"},
            )

        event = {
            "httpMethod": request.method,
            "path": request.url.path,
            "queryStringParameters": dict(request.query_params) or None,
            "headers": dict(request.headers),
        }
        lambda_resp = handler(event, None)
        return JSONResponse(
            status_code=int(lambda_resp["statusCode"]),
            content=json.loads(lambda_resp["body"]),
        )

    @api.get("/health", tags=["Operations"])
    def health() -> Dict[str, str]:
        return {"status": "healthy", "version": __version__}

    @api.get("/resume", tags=["Resume"])
    def get_resume(request: Request, x_api_key: Optional[str] = Header(default=None)):
        return _invoke_lambda(get_full_resume_handler, request, x_api_key)

    @api.get("/resume/personal", tags=["Resume"])
    def get_personal(request: Request, x_api_key: Optional[str] = Header(default=None)):
        return _invoke_lambda(get_personal_handler, request, x_api_key)

    @api.get("/resume/experience", tags=["Resume"])
    def get_experience(
        request: Request,
        company: Optional[str] = None,
        x_api_key: Optional[str] = Header(default=None),
    ):
        return _invoke_lambda(get_experience_handler, request, x_api_key)

    @api.get("/resume/education", tags=["Resume"])
    def get_education(request: Request, x_api_key: Optional[str] = Header(default=None)):
        return _invoke_lambda(get_education_handler, request, x_api_key)

    @api.get("/resume/skills", tags=["Resume"])
    def get_skills(
        request: Request,
        category: Optional[str] = None,
        x_api_key: Optional[str] = Header(default=None),
    ):
        return _invoke_lambda(get_skills_handler, request, x_api_key)

    return api


app = create_app()
