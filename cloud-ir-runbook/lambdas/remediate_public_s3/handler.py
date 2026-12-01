"""Automated Playbook 1: Public S3 Bucket Exposure Remediation."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

import boto3
from botocore.exceptions import ClientError

STRICT_BPA_CONFIG = {
    "BlockPublicAcls": True,
    "IgnorePublicAcls": True,
    "BlockPublicPolicy": True,
    "RestrictPublicBuckets": True,
}


def _is_bucket_exempt(s3_client: Any, bucket_name: str) -> bool:
    """Check whether bucket carries `AutoRemediateExempt=true` tag."""
    try:
        tags = s3_client.get_bucket_tagging(Bucket=bucket_name).get("TagSet", [])
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in {"NoSuchTagSet", "NoSuchTagSetError"}:
            return False
        raise
    return any(t.get("Key") == "AutoRemediateExempt" and str(t.get("Value", "")).lower() == "true" for t in tags)


def _strip_public_policy_statements(policy_str: str) -> tuple[Optional[str], List[Dict[str, Any]]]:
    """Identify and remove statements granting Principal='*' without restrictive conditions."""
    doc = json.loads(policy_str)
    statements = doc.get("Statement", [])
    if isinstance(statements, dict):
        statements = [statements]

    kept: List[Dict[str, Any]] = []
    removed: List[Dict[str, Any]] = []
    for stmt in statements:
        principal = stmt.get("Principal")
        is_wildcard = principal == "*" or (
            isinstance(principal, dict) and principal.get("AWS") == "*"
        )
        if stmt.get("Effect") == "Allow" and is_wildcard:
            removed.append(stmt)
        else:
            kept.append(stmt)

    if not removed:
        return policy_str, []
    if not kept:
        return None, removed
    doc["Statement"] = kept
    return json.dumps(doc), removed


def lambda_handler(
    event: Dict[str, Any],
    context: Any = None,
    s3_client: Optional[Any] = None,
    sns_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """Enforce S3 Block Public Access, private ACL, and sanitize public bucket policies."""
    detail = event.get("detail", {})
    bucket_name = detail.get("requestParameters", {}).get("bucketName")
    if not bucket_name:
        return {"status": "skipped", "reason": "No bucketName found in event"}

    s3 = s3_client or boto3.client("s3")
    sns = sns_client or boto3.client("sns")

    if _is_bucket_exempt(s3, bucket_name):
        return {"status": "exempt", "bucket": bucket_name}

    actions_taken: List[str] = []
    forensic_snapshot: Dict[str, Any] = {
        "bucket": bucket_name,
        "trigger_event": detail.get("eventName"),
        "actor_arn": detail.get("userIdentity", {}).get("arn", "Unknown"),
        "source_ip": detail.get("sourceIPAddress", "Unknown"),
    }

    # 1. Enforce strict Block Public Access
    s3.put_public_access_block(
        Bucket=bucket_name,
        PublicAccessBlockConfiguration=STRICT_BPA_CONFIG,
    )
    actions_taken.append("applied_strict_public_access_block")

    # 2. Reset Bucket ACL to private if any AllUsers/AuthenticatedUsers grant exists
    acl_resp = s3.get_bucket_acl(Bucket=bucket_name)
    public_uris = {
        "http://acs.amazonaws.com/groups/global/AllUsers",
        "http://acs.amazonaws.com/groups/global/AuthenticatedUsers",
    }
    has_public_acl = any(
        grant.get("Grantee", {}).get("URI") in public_uris
        for grant in acl_resp.get("Grants", [])
    )
    if has_public_acl:
        forensic_snapshot["previous_public_acl_grants"] = acl_resp.get("Grants", [])
        s3.put_bucket_acl(Bucket=bucket_name, ACL="private")
        actions_taken.append("reset_bucket_acl_to_private")

    # 3. Inspect and sanitize public Allow Principal='*' bucket policy statements
    try:
        policy_raw = s3.get_bucket_policy(Bucket=bucket_name).get("Policy")
        if policy_raw:
            updated_policy, removed_stmts = _strip_public_policy_statements(policy_raw)
            if removed_stmts:
                forensic_snapshot["removed_policy_statements"] = removed_stmts
                if updated_policy is None:
                    s3.delete_bucket_policy(Bucket=bucket_name)
                    actions_taken.append("deleted_public_bucket_policy")
                else:
                    s3.put_bucket_policy(Bucket=bucket_name, Policy=updated_policy)
                    actions_taken.append("sanitized_public_bucket_policy")
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") != "NoSuchBucketPolicy":
            raise

    result = {
        "status": "remediated",
        "bucket": bucket_name,
        "actions_taken": actions_taken,
        "forensic_snapshot": forensic_snapshot,
    }

    topic_arn = os.environ.get("SNS_TOPIC_ARN", "")
    if topic_arn:
        sns.publish(
            TopicArn=topic_arn,
            Subject=f"[AUTO-REMEDIATED] Public S3 Exposure Blocked: {bucket_name}"[:100],
            Message=json.dumps(result, indent=2, default=str),
        )

    return result
