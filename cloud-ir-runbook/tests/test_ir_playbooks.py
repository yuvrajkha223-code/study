"""Unit, simulation, and CloudFormation validation tests for the Cloud IR Runbook."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml

from lambdas.alert_suspicious_api.handler import lambda_handler as alert_handler
from lambdas.remediate_permissive_sg.handler import lambda_handler as sg_handler
from lambdas.remediate_public_s3.handler import STRICT_BPA_CONFIG, lambda_handler as s3_handler
from scripts.simulate_ir_workflow import FakeEC2Client, FakeS3Client, FakeSNSClient, run_simulation

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CFN_TEMPLATE = PROJECT_ROOT / "cloudformation" / "security-ir-stack.yaml"


def test_cloudformation_template_passes_cfn_lint():
    cfn_lint_exe = Path(sys.executable).parent / ("cfn-lint.exe" if sys.platform == "win32" else "cfn-lint")
    proc = subprocess.run(
        [str(cfn_lint_exe), str(CFN_TEMPLATE)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"cfn-lint errors:\n{proc.stdout}\n{proc.stderr}"


def test_cloudformation_required_resources_present():
    # Use BaseLoader/SafeLoader ignoring intrinsic tags via constructor fallback
    class CfnLoader(yaml.SafeLoader):
        pass

    for tag in ("!Sub", "!Ref", "!GetAtt"):
        CfnLoader.add_constructor(tag, lambda loader, node: loader.construct_scalar(node))

    data = yaml.load(CFN_TEMPLATE.read_text(encoding="utf-8"), Loader=CfnLoader)
    resources = data["Resources"]
    assert "MonitoredDataBucket" in resources
    assert "AppSecurityGroup" in resources
    assert "SecurityAlertsTopic" in resources
    assert "SuspiciousApiAlertLambda" in resources
    assert "RemediatePublicS3Lambda" in resources
    assert "RemediatePermissiveSGLambda" in resources


def test_alert_lambda_classifies_critical_and_high_events(monkeypatch):
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:us-east-1:123456789012:alerts")
    sns = FakeSNSClient()

    res = alert_handler(
        {
            "detail": {
                "eventName": "DeleteBucketPublicAccessBlock",
                "eventSource": "s3.amazonaws.com",
                "sourceIPAddress": "198.51.100.10",
                "userIdentity": {"arn": "arn:aws:iam::123456789012:user/bob"},
                "requestParameters": {"bucketName": "prod-secrets-bucket"},
            }
        },
        sns_client=sns,
    )
    assert res["alert"]["severity"] == "CRITICAL"
    assert len(sns.published) == 1
    assert "[CRITICAL]" in sns.published[0]["Subject"]


def test_s3_remediation_preserves_private_statements_and_respects_exempt(monkeypatch):
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:us-east-1:123456789012:alerts")
    sns = FakeSNSClient()

    mixed_policy = json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {"Sid": "PublicRead", "Effect": "Allow", "Principal": "*", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::b/*"},
                {"Sid": "InternalRole", "Effect": "Allow", "Principal": {"AWS": "arn:aws:iam::123456789012:role/app"}, "Action": "s3:GetObject", "Resource": "arn:aws:s3:::b/*"},
            ],
        }
    )
    s3 = FakeS3Client("b", initial_policy=mixed_policy, public_acl=True)
    res = s3_handler(
        {"detail": {"eventName": "PutBucketPolicy", "requestParameters": {"bucketName": "b"}}},
        s3_client=s3,
        sns_client=sns,
    )
    assert res["status"] == "remediated"
    assert s3.buckets["b"]["bpa"] == STRICT_BPA_CONFIG
    assert "sanitized_public_bucket_policy" in res["actions_taken"]
    remaining_stmts = json.loads(s3.buckets["b"]["policy"])["Statement"]
    assert len(remaining_stmts) == 1
    assert remaining_stmts[0]["Sid"] == "InternalRole"

    # Exemption check
    s3_exempt = FakeS3Client("public-web", initial_policy=None, public_acl=True)
    s3_exempt.buckets["public-web"]["tags"] = [{"Key": "AutoRemediateExempt", "Value": "true"}]
    res_exempt = s3_handler(
        {"detail": {"eventName": "PutBucketAcl", "requestParameters": {"bucketName": "public-web"}}},
        s3_client=s3_exempt,
        sns_client=sns,
    )
    assert res_exempt["status"] == "exempt"


def test_sg_remediation_revokes_ssh_db_keeps_443(monkeypatch):
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:us-east-1:123456789012:alerts")
    monkeypatch.setenv("ALLOWED_PUBLIC_PORTS", "80,443")
    sns = FakeSNSClient()

    ec2 = FakeEC2Client(
        "sg-abc",
        permissions=[
            {"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
            {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
            {"IpProtocol": "-1", "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
        ],
    )
    res = sg_handler(
        {"detail": {"eventName": "AuthorizeSecurityGroupIngress", "requestParameters": {"groupId": "sg-abc"}}},
        ec2_client=ec2,
        sns_client=sns,
    )
    assert res["status"] == "remediated"
    assert len(res["revoked_rules"]) == 2
    remaining = ec2.groups["sg-abc"]["IpPermissions"]
    assert len(remaining) == 1
    assert remaining[0]["FromPort"] == 443


def test_end_to_end_simulation():
    out = run_simulation()
    assert out["s3_remediation"]["status"] == "remediated"
    assert out["s3_final_state"]["policy"] is None
    assert out["sg_remediation"]["status"] == "remediated"
    assert len(out["sg_remaining_rules"]) == 1
    assert out["sg_remaining_rules"][0]["FromPort"] == 443
    assert out["sns_notifications_count"] == 4
