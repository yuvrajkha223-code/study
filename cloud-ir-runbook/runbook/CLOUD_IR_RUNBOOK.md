# AWS Cloud Security Incident Response Runbook: S3 Data Leak & Misconfiguration Exposure

**Framework Alignment:** NIST SP 800-61 Rev. 2 (Preparation, Detection & Analysis, Containment, Eradication & Recovery, Post-Incident Activity)  
**Primary Incident Scenario:** Unauthorized Public S3 Bucket Exposure & Potential Data Exfiltration (`Confidential` Data Bucket)  
**Secondary Incident Scenario:** Overly Permissive EC2 Security Group Ingress (`0.0.0.0/0` / `::/0`)  
**Stack & Automation:** `cloudformation/security-ir-stack.yaml`, `lambdas/alert_suspicious_api/`, `lambdas/remediate_public_s3/`, `lambdas/remediate_permissive_sg/`

---

## 1. Severity Classification & SLAs

| Severity | Trigger Examples | Initial Triage SLA | Containment Target | Escalation |
|---|---|---|---|---|
| **SEV-1 (Critical)** | Confirmed `GetObject` exfiltration from exposed confidential S3 bucket; `StopLogging` / `DeleteTrail`; compromised admin IAM key | **5 min** | **15 min** | CISO, Security On-Call, Legal/Privacy |
| **SEV-2 (High)** | `DeleteBucketPublicAccessBlock`, `PutBucketPolicy` (`Principal: "*"`), `PutBucketAcl` (`AllUsers`), or `0.0.0.0/0` on port `22`/`3389`/DB | **15 min** (Auto-remediated in <10s) | **30 min** | Cloud Security Lead, Service Owner |
| **SEV-3 (Medium)** | `CreateAccessKey` by non-automated IAM user or failed unauthorized API attempts (`AccessDenied`) | **1 hour** | **4 hours** | Security Operations Queue |

---

## 2. Phase 1 — Preparation

1. **Deploy the Monitoring & Remediation Stack:**
   ```bash
   aws cloudformation deploy \
     --template-file cloudformation/security-ir-stack.yaml \
     --stack-name security-ir-lab \
     --parameter-overrides EnvironmentName=lab AlertEmail=security-ops@example-corp.com \
     --capabilities CAPABILITY_NAMED_IAM
   ```
2. **Verify Controls:**
   - Confirm CloudTrail (`SecurityAuditTrail`) has `EnableLogFileValidation=true` and delivers encrypted logs to `CloudTrailLogsBucket`.
   - Confirm SNS subscription confirmation email is accepted by the on-call alias.
   - Ensure critical data buckets have **S3 Versioning** and **Server Access Logging** enabled before any incident occurs.
   - Maintain an explicit exemption tag convention (`AutoRemediateExempt=true`) only for approved static public assets (never confidential buckets).

---

## 3. Phase 2 — Detection & Analysis

### 3.1 Automated Detection Signals
EventBridge rules in `security-ir-stack.yaml` trigger `SuspiciousApiAlertLambda` (`lambdas/alert_suspicious_api/handler.py`) on:
- **S3 Exposure APIs:** `PutBucketPolicy`, `PutBucketAcl`, `PutBucketPublicAccessBlock`, `DeleteBucketPublicAccessBlock`
- **Network Exposure APIs:** `AuthorizeSecurityGroupIngress`
- **Defense Evasion / Persistence APIs:** `StopLogging`, `DeleteTrail`, `CreateAccessKey`

### 3.2 Initial Triage Checklist (First 10 Minutes)
1. **Inspect SNS Alert Payload:** Record `severity`, `event_name`, `actor_arn`, `source_ip`, `user_agent`, `target_resource`, and `event_time`.
2. **Verify Actor Legitimacy:** Confirm with the IAM principal owner or CI/CD change log whether an approved change ticket exists.
3. **Assess Data Exposure Window:** Determine exact start (`PutBucketAcl`/`DeleteBucketPublicAccessBlock`) and end (auto-remediation timestamp) of the exposure window.
4. **Query CloudTrail / Athena for Exfiltration & Lateral Movement:**
   ```sql
   SELECT eventTime, userIdentity.arn, sourceIPAddress, userAgent, eventName,
          requestParameters, errorCode
   FROM cloudtrail_logs
   WHERE eventTime >= TIMESTAMP '2026-12-01 00:00:00'
     AND (
       json_extract_scalar(requestParameters, '$.bucketName') = '<MONITORED_BUCKET>'
       OR userIdentity.arn = '<SUSPECT_ACTOR_ARN>'
       OR sourceIPAddress = '<SUSPECT_SOURCE_IP>'
     )
   ORDER BY eventTime ASC;
   ```
5. **Check S3 Server Access Logs / Data Events:** Identify any anonymous (`-` requester) or external `REST.GET.OBJECT` / `REST.LIST.BUCKET` requests during the exposure window.

---

## 4. Phase 3 — Containment

### 4.1 Automated Containment (Primary Path)
- **Playbook 1 (`RemediatePublicS3Lambda`):** Fires automatically via `PublicS3EventRule` within seconds of public S3 API changes:
  1. Applies strict `PublicAccessBlockConfiguration` (`BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, `RestrictPublicBuckets` all `True`).
  2. Resets public ACL grants (`AllUsers` / `AuthenticatedUsers`) to `private`.
  3. Strips `Effect: Allow` + `Principal: "*"` statements from the bucket policy while preserving the offending statements in the SNS `forensic_snapshot`.
- **Playbook 2 (`RemediatePermissiveSGLambda`):** Fires automatically via `PermissiveSGEventRule` on `AuthorizeSecurityGroupIngress`:
  1. Inspects `IpPermissions` on the target Security Group.
  2. Revokes any `0.0.0.0/0` or `::/0` ingress rules outside the explicitly allowed public ports (`80,443`).

### 4.2 Additional Containment (If Credential Compromise or Exfiltration Is Suspected)
If the actor ARN is unrecognized or `GetObject` bursts occurred, **immediately contain the identity** before proceeding to eradication (see [MANUAL_INTERVENTION_PLAYBOOK.md](./MANUAL_INTERVENTION_PLAYBOOK.md) for full step-by-step commands):
- Attach an inline explicit-deny quarantine policy to the compromised IAM user/role.
- Revoke active STS sessions (`aws iam put-role-policy` with `aws:TokenIssueTime` condition).
- Snapshot EC2 instances or isolate VPC security groups if an instance role was compromised.

---

## 5. Phase 4 — Eradication

1. **Eliminate Root Cause Access:**
   - Deactivate and delete compromised IAM access keys (`aws iam update-access-key --status Inactive`).
   - Rotate secrets, database credentials, and API tokens stored in or accessible by affected workloads.
2. **Audit for Persistence Mechanisms:**
   - Check CloudTrail for unauthorized `CreateUser`, `CreateAccessKey`, `AttachUserPolicy`, `CreateFunction`, `PutRule`, or `PutBucketReplication` calls made by the suspect actor.
3. **Confirm Resource Hardening:**
   ```bash
   aws s3api get-public-access-block --bucket <MONITORED_BUCKET>
   aws s3api get-bucket-policy-status --bucket <MONITORED_BUCKET>
   aws ec2 describe-security-groups --group-ids <APP_SG_ID>
   ```

---

## 6. Phase 5 — Recovery

1. **Validate Bucket & Object Integrity:**
   - Compare object versions (`aws s3api list-object-versions`) against known-good baselines to ensure no unauthorized overwrites or deletions occurred.
   - Restore any deleted or encrypted objects from prior S3 versions if needed.
2. **Verify Authorized Application Traffic:**
   - Confirm legitimate IAM service roles and internal `10.50.0.0/16` workloads operate normally after S3/SG remediation.
3. **Elevated Monitoring Window (48–72 Hours):**
   - Monitor CloudWatch Alarms, GuardDuty findings, and CloudTrail alerts for repeated unauthorized access attempts from related IP ranges or ASN blocks.

---

## 7. Phase 6 — Post-Incident Activity

1. **Preserve Evidence:** Archive CloudTrail logs, S3 access logs, SNS alert snapshots, and ticket timelines in a restricted WORM/Object-Lock forensics bucket.
2. **Prevent Recurrence:**
   - Enable **Account-level S3 Block Public Access** (`aws s3control put-public-access-block`) across all non-public AWS accounts.
   - Enforce AWS Organizations Service Control Policies (SCPs) denying `s3:DeleteBucketPublicAccessBlock` and `cloudtrail:StopLogging` outside break-glass roles.
3. **Conduct Blameless Post-Mortem & Update Runbook:** Record detection latency, containment gaps, and threshold/playbook improvements within 5 business days.
