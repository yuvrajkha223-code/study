"""Suspicious CloudTrail API call alerting Lambda."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

import boto3

SEVERITY_RULES: Dict[str, str] = {
    "StopLogging": "CRITICAL",
    "DeleteTrail": "CRITICAL",
    "DeleteBucketPublicAccessBlock": "CRITICAL",
    "PutBucketPolicy": "HIGH",
    "PutBucketAcl": "HIGH",
    "PutBucketPublicAccessBlock": "HIGH",
    "AuthorizeSecurityGroupIngress": "HIGH",
    "CreateAccessKey": "MEDIUM",
    "AttachUserPolicy": "HIGH",
}


def classify_event(event: Dict[str, Any]) -> Dict[str, Any]:
    """Parse an EventBridge CloudTrail event and classify severity and context."""
    detail = event.get("detail", {})
    event_name = detail.get("eventName", "UnknownEvent")
    severity = SEVERITY_RULES.get(event_name, "MEDIUM")

    user_identity = detail.get("userIdentity", {})
    actor_arn = user_identity.get("arn") or user_identity.get("principalId") or "Unknown"
    request_params = detail.get("requestParameters") or {}

    target_resource = (
        request_params.get("bucketName")
        or request_params.get("groupId")
        or request_params.get("name")
        or request_params.get("userName")
        or "Unspecified"
    )

    return {
        "severity": severity,
        "event_name": event_name,
        "event_source": detail.get("eventSource", "Unknown"),
        "event_time": detail.get("eventTime", event.get("time", "Unknown")),
        "aws_region": detail.get("awsRegion", event.get("region", "Unknown")),
        "actor_arn": actor_arn,
        "actor_type": user_identity.get("type", "Unknown"),
        "source_ip": detail.get("sourceIPAddress", "Unknown"),
        "user_agent": detail.get("userAgent", "Unknown"),
        "target_resource": target_resource,
        "error_code": detail.get("errorCode"),
        "request_parameters": request_params,
    }


def lambda_handler(
    event: Dict[str, Any],
    context: Any = None,
    sns_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """Alert security operations via SNS when suspicious AWS API calls occur."""
    alert_payload = classify_event(event)
    topic_arn = os.environ.get("SNS_TOPIC_ARN", "")

    subject = (
        f"[{alert_payload['severity']}] Suspicious API Call: "
        f"{alert_payload['event_name']} on {alert_payload['target_resource']}"
    )[:100]

    sns = sns_client or boto3.client("sns")
    if topic_arn:
        sns.publish(
            TopicArn=topic_arn,
            Subject=subject,
            Message=json.dumps(alert_payload, indent=2, default=str),
        )

    return {
        "status": "alert_sent",
        "subject": subject,
        "alert": alert_payload,
    }
