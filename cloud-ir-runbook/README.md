# Cloud Security Incident Response Runbook & Automated Alerting

An operational AWS Cloud Security Incident Response (IR) package combining a **NIST SP 800-61 Runbook**, a **CloudFormation monitoring & remediation stack**, **three AWS Lambda security functions**, **manual fallback procedures**, and **local simulation & CloudFormation lint tests**.

## Project Structure

```text
cloud-ir-runbook/
├── cloudformation/
│   └── security-ir-stack.yaml             # Monitored S3 + SG + CloudTrail + SNS + 3 Lambdas
├── lambdas/
│   ├── alert_suspicious_api/handler.py    # Suspicious CloudTrail API alerting Lambda
│   ├── remediate_public_s3/handler.py     # Playbook 1: Public S3 exposure auto-remediation
│   └── remediate_permissive_sg/handler.py # Playbook 2: Permissive Security Group auto-remediation
├── runbook/
│   ├── CLOUD_IR_RUNBOOK.md                # Full NIST SP 800-61 S3 Data Leak & SG IR Runbook
│   └── MANUAL_INTERVENTION_PLAYBOOK.md    # Step-by-step manual intervention & recovery steps
├── scripts/
│   └── simulate_ir_workflow.py            # Local end-to-end simulation of alerting & remediation
├── tests/
│   └── test_ir_playbooks.py               # cfn-lint + unit + simulation tests
├── pyproject.toml
└── requirements.txt
```

## Components

1. **Incident Response Runbook (`runbook/CLOUD_IR_RUNBOOK.md`)**:
   - Covers **Preparation, Detection & Analysis, Containment, Eradication, Recovery, and Post-Incident Activity** for S3 bucket exposure/data exfiltration and permissive Security Group incidents.
   - Includes severity SLAs (`SEV-1`, `SEV-2`, `SEV-3`), CloudTrail Athena triage queries, and forensic preservation procedures.
2. **Manual Intervention Guidelines (`runbook/MANUAL_INTERVENTION_PLAYBOOK.md`)**:
   - Step-by-step AWS CLI fallback runbooks when automation fails (`AccessDenied`/SCPs), when IAM credentials are compromised (`GetObject` exfiltration), when CloudTrail logging is stopped, or when an automated revocation impacts legitimate partner traffic.
3. **CloudFormation Stack (`cloudformation/security-ir-stack.yaml`)**:
   - Provisions `MonitoredDataBucket`, `AppSecurityGroup` inside `LabVPC`, `SecurityAuditTrail` (`CloudTrail`), encrypted `SecurityAlertsTopic` (`SNS`), EventBridge rules, least-privilege IAM roles, and all three Lambda functions.
4. **Automated Lambda Playbooks (`lambdas/`)**:
   - `alert_suspicious_api`: Classifies high-risk CloudTrail API calls (`CRITICAL`/`HIGH`/`MEDIUM`) and dispatches structured SNS alerts.
   - `remediate_public_s3`: Enforces strict S3 Block Public Access, resets public ACLs to `private`, strips `Principal: "*"` policy statements (capturing a forensic snapshot), and honors `AutoRemediateExempt=true`.
   - `remediate_permissive_sg`: Revokes `0.0.0.0/0` and `::/0` ingress rules outside allowed web ports (`80,443`) while preserving approved rules.

## Verification

### 1. Run Local IR Simulation

```powershell
cd C:\Users\khadk\.gemini\antigravity\scratch\cloud-ir-runbook
$env:PYTHONPATH = "."
.\.venv\Scripts\python.exe scripts\simulate_ir_workflow.py
```

### 2. Validate CloudFormation & Run Automated Tests

```powershell
.\.venv\Scripts\cfn-lint.exe cloudformation\security-ir-stack.yaml
.\.venv\Scripts\python.exe -m pytest -v tests
```
