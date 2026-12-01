# Manual Intervention Guidelines (When Automation Fails or Is Insufficient)

Automated Lambda playbooks provide sub-minute containment for single-resource configuration drift, **but manual intervention is mandatory** when:
1. Automation fails (IAM permission boundary, SCP block, Lambda throttling, or tampered CloudTrail/EventBridge).
2. Active credential compromise or data exfiltration is underway (`GetObject` burst, lateral movement).
3. Destructive actions occur (mass `DeleteObject`, ransomware re-encryption, or production outage caused by an automated revocation).

---

## Scenario A — Automation Failed to Remediate Public S3 Bucket

**Symptoms:** SNS alert received from `SuspiciousApiAlertLambda`, but no `[AUTO-REMEDIATED]` confirmation arrives within 60 seconds, or Lambda logs report `AccessDenied` / `ThrottlingException`.

**Step-by-Step Manual Procedure:**
1. **Verify Current Bucket Exposure:**
   ```bash
   aws s3api get-public-access-block --bucket <BUCKET_NAME>
   aws s3api get-bucket-policy-status --bucket <BUCKET_NAME>
   aws s3api get-bucket-acl --bucket <BUCKET_NAME>
   ```
2. **Preserve Forensic Evidence BEFORE Modifying State:**
   ```bash
   aws s3api get-bucket-policy --bucket <BUCKET_NAME> > evidence_bucket_policy.json
   aws s3api get-bucket-acl --bucket <BUCKET_NAME> > evidence_bucket_acl.json
   ```
3. **Apply Emergency S3 Lockdown:**
   ```bash
   aws s3api put-public-access-block \
     --bucket <BUCKET_NAME> \
     --public-access-block-configuration \
       BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

   aws s3api put-bucket-acl --bucket <BUCKET_NAME> --acl private
   ```
4. **Quarantine Offending Policy:** If `evidence_bucket_policy.json` contains `Principal: "*"` or unauthorized cross-account principals, delete or replace with an explicit least-privilege policy:
   ```bash
   aws s3api delete-bucket-policy --bucket <BUCKET_NAME>
   ```
5. **Investigate Why Automation Failed:** Inspect `/aws/lambda/ir-remediate-public-s3-<env>` CloudWatch Logs and verify EventBridge rule `PublicS3EventRule` state is `ENABLED`.

---

## Scenario B — Compromised IAM Credentials & Active S3 Exfiltration

**Why Automation Isn't Enough:** Locking the bucket stops *anonymous* public downloads, but an attacker holding valid IAM credentials can still call `s3:GetObject` privately until the identity itself is quarantined.

**Step-by-Step Manual Procedure:**
1. **Quarantine Compromised IAM User or Role Immediately:**
   - Attach an explicit `DenyAll` policy (`*` on `*`) or `AWSCompromisedKeyQuarantineV2`:
     ```bash
     aws iam attach-user-policy \
       --user-name <COMPROMISED_USER> \
       --policy-arn arn:aws:iam::aws:policy/AWSCompromisedKeyQuarantineV2
     ```
   - For an IAM Role, inject an inline policy revoking all sessions issued prior to the current timestamp:
     ```bash
     aws iam put-role-policy \
       --role-name <COMPROMISED_ROLE> \
       --policy-name EmergencySessionRevocation \
       --policy-document '{
         "Version": "2012-10-17",
         "Statement": [{
           "Effect": "Deny",
           "Action": "*",
           "Resource": "*",
           "Condition": { "DateLessThan": { "aws:TokenIssueTime": "2026-12-01T23:59:59Z" } }
         }]
       }'
     ```
2. **Disable & Delete Compromised Access Keys:**
   ```bash
   aws iam list-access-keys --user-name <COMPROMISED_USER>
   aws iam update-access-key --user-name <COMPROMISED_USER> --access-key-id <ACCESS_KEY_ID> --status Inactive
   ```
3. **Scope Data Exfiltration Blast Radius:**
   - Query CloudTrail Data Events / S3 Server Access Logs for all `GetObject` / `ListObjectsV2` calls by `<ACTOR_ARN>` or `<SOURCE_IP>` to compile the exact list of accessed keys for breach notification assessment.

---

## Scenario C — CloudTrail Tampering (`StopLogging` / `DeleteTrail`)

**Why Automation Isn't Enough:** Once an attacker stops CloudTrail, EventBridge stops receiving subsequent management API events, blinding automated Lambdas.

**Step-by-Step Manual Procedure:**
1. **Re-enable CloudTrail Logging Immediately:**
   ```bash
   aws cloudtrail start-logging --name <TRAIL_NAME>
   aws cloudtrail get-trail-status --name <TRAIL_NAME>
   ```
2. **Validate Log File Integrity:**
   ```bash
   aws cloudtrail validate-logs \
     --trail-arn <TRAIL_ARN> \
     --start-time 2026-12-01T00:00:00Z
   ```
3. **Contain the Actor Identity** using Scenario B steps and audit AWS Config / VPC Flow Logs / GuardDuty to reconstruct actions taken during the logging gap.

---

## Scenario D — Legitimate Business Outage After Automated Remediation

**Symptoms:** `RemediatePermissiveSGLambda` revoked a `0.0.0.0/0` rule required temporarily by a partner integration, or `RemediatePublicS3Lambda` blocked a valid public static asset bucket.

**Step-by-Step Manual Procedure:**
1. **Never Disable Automation Globally.** Scope exceptions strictly to the specific resource.
2. **For Security Groups:** Replace `0.0.0.0/0` with the partner's exact `/32` or CIDR prefix via change control:
   ```bash
   aws ec2 authorize-security-group-ingress \
     --group-id <SG_ID> \
     --protocol tcp --port <PORT> --cidr <PARTNER_IP>/32
   ```
   *(If a non-standard port genuinely requires `0.0.0.0/0` behind an approved exception ticket, tag the Security Group `AutoRemediateExempt=true` with an expiration ticket reference.)*
3. **For Approved Public Static S3 Buckets:** Move public web assets to a dedicated **CloudFront + Origin Access Control (OAC)** distribution instead of public S3 ACLs/policies, or apply `AutoRemediateExempt=true` only after Security Architect sign-off.
