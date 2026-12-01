"""Automated Playbook 2: Overly Permissive Security Group Remediation."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Set

import boto3

HIGH_RISK_PORTS: Set[int] = {22, 3389, 3306, 5432, 1433, 27017, 6379, 9200}
PUBLIC_CIDRS_V4 = {"0.0.0.0/0"}
PUBLIC_CIDRS_V6 = {"::/0"}


def _parse_allowed_ports(raw: str | None) -> Set[int]:
    if not raw:
        return {80, 443}
    return {int(tok.strip()) for tok in raw.split(",") if tok.strip()}


def _is_rule_overly_permissive(
    from_port: Optional[int],
    to_port: Optional[int],
    ip_protocol: str,
    allowed_public_ports: Set[int],
) -> bool:
    """Return True if a rule exposing 0.0.0.0/0 or ::/0 violates least privilege."""
    if ip_protocol in {"-1", "all"} or from_port is None or to_port is None:
        return True
    if from_port == to_port and from_port in allowed_public_ports:
        return False
    # Flag any range covering a high-risk port or any non-whitelisted public port
    return True


def lambda_handler(
    event: Dict[str, Any],
    context: Any = None,
    ec2_client: Optional[Any] = None,
    sns_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """Revoke 0.0.0.0/0 and ::/0 ingress rules on non-whitelisted or high-risk ports."""
    detail = event.get("detail", {})
    sg_id = detail.get("requestParameters", {}).get("groupId")
    if not sg_id:
        return {"status": "skipped", "reason": "No groupId found in event"}

    ec2 = ec2_client or boto3.client("ec2")
    sns = sns_client or boto3.client("sns")
    allowed_ports = _parse_allowed_ports(os.environ.get("ALLOWED_PUBLIC_PORTS", "80,443"))

    sg_resp = ec2.describe_security_groups(GroupIds=[sg_id])
    groups = sg_resp.get("SecurityGroups", [])
    if not groups:
        return {"status": "skipped", "reason": f"Security group {sg_id} not found"}

    sg = groups[0]
    tags = {t.get("Key"): t.get("Value") for t in sg.get("Tags", [])}
    if str(tags.get("AutoRemediateExempt", "")).lower() == "true":
        return {"status": "exempt", "security_group_id": sg_id}

    revoked_rules: List[Dict[str, Any]] = []
    for perm in list(sg.get("IpPermissions", [])):
        ip_proto = str(perm.get("IpProtocol", "-1"))
        from_port = perm.get("FromPort")
        to_port = perm.get("ToPort")

        bad_v4 = [r for r in perm.get("IpRanges", []) if r.get("CidrIp") in PUBLIC_CIDRS_V4]
        bad_v6 = [r for r in perm.get("Ipv6Ranges", []) if r.get("CidrIpv6") in PUBLIC_CIDRS_V6]

        if not (bad_v4 or bad_v6):
            continue

        if not _is_rule_overly_permissive(from_port, to_port, ip_proto, allowed_ports):
            continue

        revoke_spec: Dict[str, Any] = {"IpProtocol": ip_proto}
        if from_port is not None:
            revoke_spec["FromPort"] = from_port
        if to_port is not None:
            revoke_spec["ToPort"] = to_port
        if bad_v4:
            revoke_spec["IpRanges"] = bad_v4
        if bad_v6:
            revoke_spec["Ipv6Ranges"] = bad_v6

        ec2.revoke_security_group_ingress(GroupId=sg_id, IpPermissions=[revoke_spec])
        revoked_rules.append(revoke_spec)

    result = {
        "status": "remediated" if revoked_rules else "compliant",
        "security_group_id": sg_id,
        "actor_arn": detail.get("userIdentity", {}).get("arn", "Unknown"),
        "source_ip": detail.get("sourceIPAddress", "Unknown"),
        "revoked_rules": revoked_rules,
    }

    topic_arn = os.environ.get("SNS_TOPIC_ARN", "")
    if revoked_rules and topic_arn:
        sns.publish(
            TopicArn=topic_arn,
            Subject=f"[AUTO-REMEDIATED] Permissive Ingress Revoked on {sg_id}"[:100],
            Message=json.dumps(result, indent=2, default=str),
        )

    return result
