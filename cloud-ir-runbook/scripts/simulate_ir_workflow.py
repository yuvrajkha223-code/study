"""Local end-to-end simulation of the AWS Cloud Security IR alerting and remediation playbooks."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from botocore.exceptions import ClientError

from lambdas.alert_suspicious_api.handler import lambda_handler as alert_handler
from lambdas.remediate_permissive_sg.handler import lambda_handler as sg_handler
from lambdas.remediate_public_s3.handler import lambda_handler as s3_handler


class FakeSNSClient:
    """In-memory SNS recorder."""

    def __init__(self) -> None:
        self.published: List[Dict[str, str]] = []

    def publish(self, TopicArn: str, Subject: str, Message: str) -> Dict[str, str]:
        self.published.append({"TopicArn": TopicArn, "Subject": Subject, "Message": Message})
        return {"MessageId": f"sim-msg-{len(self.published)}"}


class FakeS3Client:
    """Stateful in-memory S3 client for simulating public bucket exposure and remediation."""

    def __init__(self, bucket_name: str, initial_policy: str | None = None, public_acl: bool = True) -> None:
        self.buckets: Dict[str, Dict[str, Any]] = {
            bucket_name: {
                "bpa": None,
                "acl_grants": (
                    [{"Grantee": {"URI": "http://acs.amazonaws.com/groups/global/AllUsers"}, "Permission": "READ"}]
                    if public_acl
                    else [{"Grantee": {"Type": "CanonicalUser"}, "Permission": "FULL_CONTROL"}]
                ),
                "policy": initial_policy,
                "tags": [],
            }
        }

    def get_bucket_tagging(self, Bucket: str) -> Dict[str, Any]:
        tags = self.buckets[Bucket]["tags"]
        if not tags:
            raise ClientError({"Error": {"Code": "NoSuchTagSet"}}, "GetBucketTagging")
        return {"TagSet": tags}

    def put_public_access_block(self, Bucket: str, PublicAccessBlockConfiguration: Dict[str, bool]) -> None:
        self.buckets[Bucket]["bpa"] = PublicAccessBlockConfiguration

    def get_bucket_acl(self, Bucket: str) -> Dict[str, Any]:
        return {"Grants": self.buckets[Bucket]["acl_grants"]}

    def put_bucket_acl(self, Bucket: str, ACL: str) -> None:
        if ACL == "private":
            self.buckets[Bucket]["acl_grants"] = [
                {"Grantee": {"Type": "CanonicalUser"}, "Permission": "FULL_CONTROL"}
            ]

    def get_bucket_policy(self, Bucket: str) -> Dict[str, str]:
        pol = self.buckets[Bucket]["policy"]
        if pol is None:
            raise ClientError({"Error": {"Code": "NoSuchBucketPolicy"}}, "GetBucketPolicy")
        return {"Policy": pol}

    def put_bucket_policy(self, Bucket: str, Policy: str) -> None:
        self.buckets[Bucket]["policy"] = Policy

    def delete_bucket_policy(self, Bucket: str) -> None:
        self.buckets[Bucket]["policy"] = None


class FakeEC2Client:
    """Stateful in-memory EC2 Security Group client."""

    def __init__(self, sg_id: str, permissions: List[Dict[str, Any]]) -> None:
        self.groups: Dict[str, Dict[str, Any]] = {
            sg_id: {
                "GroupId": sg_id,
                "Tags": [{"Key": "Environment", "Value": "lab"}],
                "IpPermissions": permissions,
            }
        }

    def describe_security_groups(self, GroupIds: List[str]) -> Dict[str, Any]:
        return {
            "SecurityGroups": [
                {**self.groups[gid], "IpPermissions": list(self.groups[gid]["IpPermissions"])}
                for gid in GroupIds
                if gid in self.groups
            ]
        }

    def revoke_security_group_ingress(self, GroupId: str, IpPermissions: List[Dict[str, Any]]) -> None:
        current = self.groups[GroupId]["IpPermissions"]
        for bad in IpPermissions:
            current[:] = [
                p
                for p in current
                if not (
                    p.get("IpProtocol") == bad.get("IpProtocol")
                    and p.get("FromPort") == bad.get("FromPort")
                    and p.get("ToPort") == bad.get("ToPort")
                )
            ]


def run_simulation() -> Dict[str, Any]:
    """Simulate S3 exposure + SG misconfiguration incidents end-to-end."""
    os.environ["SNS_TOPIC_ARN"] = "arn:aws:sns:us-east-1:123456789012:security-ir-alerts-lab"
    os.environ["ALLOWED_PUBLIC_PORTS"] = "80,443"
    sns = FakeSNSClient()

    # Incident 1: Public S3 Exposure
    bucket = "ir-monitored-data-123456789012-us-east-1-lab"
    public_policy = json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "PublicReadLeak",
                    "Effect": "Allow",
                    "Principal": "*",
                    "Action": "s3:GetObject",
                    "Resource": f"arn:aws:s3:::{bucket}/*",
                }
            ],
        }
    )
    s3_event = {
        "detail": {
            "eventName": "PutBucketPolicy",
            "eventSource": "s3.amazonaws.com",
            "awsRegion": "us-east-1",
            "sourceIPAddress": "198.51.100.77",
            "userIdentity": {"type": "IAMUser", "arn": "arn:aws:iam::123456789012:user/dev-temp"},
            "requestParameters": {"bucketName": bucket},
        }
    }
    s3 = FakeS3Client(bucket, initial_policy=public_policy, public_acl=True)
    s3_alert = alert_handler(s3_event, sns_client=sns)
    s3_rem = s3_handler(s3_event, s3_client=s3, sns_client=sns)

    # Incident 2: Overly Permissive Security Group Ingress
    sg_id = "sg-0123456789abcdef0"
    sg_event = {
        "detail": {
            "eventName": "AuthorizeSecurityGroupIngress",
            "eventSource": "ec2.amazonaws.com",
            "awsRegion": "us-east-1",
            "sourceIPAddress": "203.0.113.45",
            "userIdentity": {"type": "AssumedRole", "arn": "arn:aws:sts::123456789012:assumed-role/ops/session"},
            "requestParameters": {"groupId": sg_id},
        }
    }
    ec2 = FakeEC2Client(
        sg_id,
        permissions=[
            {"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
            {"IpProtocol": "tcp", "FromPort": 22, "ToPort": 22, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]},
            {"IpProtocol": "tcp", "FromPort": 5432, "ToPort": 5432, "Ipv6Ranges": [{"CidrIpv6": "::/0"}]},
        ],
    )
    sg_alert = alert_handler(sg_event, sns_client=sns)
    sg_rem = sg_handler(sg_event, ec2_client=ec2, sns_client=sns)

    return {
        "s3_alert": s3_alert,
        "s3_remediation": s3_rem,
        "s3_final_state": s3.buckets[bucket],
        "sg_alert": sg_alert,
        "sg_remediation": sg_rem,
        "sg_remaining_rules": ec2.groups[sg_id]["IpPermissions"],
        "sns_notifications_count": len(sns.published),
        "sns_subjects": [m["Subject"] for m in sns.published],
    }


if __name__ == "__main__":
    print(json.dumps(run_simulation(), indent=2, default=str))
