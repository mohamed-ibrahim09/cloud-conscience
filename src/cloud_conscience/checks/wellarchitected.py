# security, reliability, performance, sustainability.
# cost and ops live in the other two files.
from __future__ import annotations

import csv
import io
import re
import time
from datetime import datetime, timezone

from ..models import Finding
from ..registry import check


def _f(check_id, pillar, sev, title, resource, region, detail, fix):
    return Finding(check_id, "well-architected", pillar, sev, title, resource, region, 0.0, detail, fix)


# ---------- Security ----------

@check("SEC-001", "well-architected", "security", scope="global")
def root_account(ctx, region):
    s = ctx.client("iam").get_account_summary()["SummaryMap"]
    out = []
    if not s.get("AccountMFAEnabled"):
        out.append(_f("SEC-001", "security", "critical", "Root account has no MFA", "root", "global",
                      "The most powerful identity is protected by a password only.",
                      "Enable a hardware or passkey MFA on the root user."))
    if s.get("AccountAccessKeysPresent"):
        out.append(_f("SEC-002", "security", "critical", "Root account has access keys", "root", "global",
                      "Long-lived root keys are an account-takeover waiting to happen.",
                      "Delete the root access keys and use roles."))
    return out


def parse_credential_report(text: str, now: datetime | None = None, max_key_age_days: int = 90):
    now = now or datetime.now(timezone.utc)
    issues = []
    for row in csv.DictReader(io.StringIO(text)):
        user = row["user"]
        if user == "<root_account>":
            continue
        if row["password_enabled"] == "true" and row["mfa_active"] != "true":
            issues.append((user, "console-no-mfa"))
        for n in ("1", "2"):
            if row.get(f"access_key_{n}_active") == "true":
                rotated = row.get(f"access_key_{n}_last_rotated", "N/A")
                if rotated not in ("N/A", "not_supported"):
                    age = (now - datetime.fromisoformat(rotated.replace("Z", "+00:00"))).days
                    if age > max_key_age_days:
                        issues.append((user, f"old-key-{age}d"))
    return issues


@check("SEC-003", "well-architected", "security", scope="global")
def iam_users(ctx, region):
    iam = ctx.client("iam")
    for _ in range(10):
        if iam.generate_credential_report()["State"] == "COMPLETE":
            break
        time.sleep(1)
    text = iam.get_credential_report()["Content"].decode()
    out = []
    for user, issue in parse_credential_report(text):
        if issue == "console-no-mfa":
            out.append(_f("SEC-003", "security", "high", "IAM user can sign in without MFA", user, "global",
                          "Console password with no second factor.", "Require MFA or move to SSO."))
        else:
            out.append(_f("SEC-004", "security", "medium", f"IAM access key not rotated ({issue[8:]})", user,
                          "global", "Long-lived keys increase the blast radius of a leak.",
                          "Rotate or delete the key; prefer roles / SSO."))
    return out


@check("SEC-005", "well-architected", "security", scope="global")
def s3_account_public_block(ctx, region):
    s3c = ctx.client("s3control")
    try:
        cfg = s3c.get_public_access_block(AccountId=ctx.account_id)["PublicAccessBlockConfiguration"]
    except Exception as e:
        if getattr(e, "response", {}).get("Error", {}).get("Code") != "NoSuchPublicAccessBlockConfiguration":
            raise
        cfg = {}
    if all(cfg.get(k) for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")):
        return []
    return [_f("SEC-005", "security", "high", "S3 account-level Block Public Access is not fully on",
               "s3", "global", "One bad bucket policy could expose data to the internet.",
               "Enable all four Block Public Access settings at the account level.")]


def open_ingress(sg: dict) -> list[str]:
    risky = []
    for p in sg.get("IpPermissions", []):
        world = any(r.get("CidrIp") == "0.0.0.0/0" for r in p.get("IpRanges", [])) or \
            any(r.get("CidrIpv6") == "::/0" for r in p.get("Ipv6Ranges", []))
        if not world:
            continue
        if p.get("IpProtocol") == "-1":
            risky.append("all traffic")
            continue
        lo, hi = p.get("FromPort", 0), p.get("ToPort", 65535)
        for port, name in ((22, "SSH"), (3389, "RDP")):
            if lo <= port <= hi:
                risky.append(name)
    return risky


@check("SEC-006", "well-architected", "security")
def open_security_groups(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_security_groups"):
        for sg in page["SecurityGroups"]:
            risky = open_ingress(sg)
            if risky:
                out.append(_f("SEC-006", "security", "high", f"Security group open to the internet ({', '.join(risky)})",
                              sg["GroupId"], region, f"{sg.get('GroupName')} allows 0.0.0.0/0 inbound.",
                              "Restrict to known CIDRs, use SSM Session Manager instead of SSH/RDP."))
    return out


@check("SEC-007", "well-architected", "security")
def ebs_default_encryption(ctx, region):
    if ctx.client("ec2", region).get_ebs_encryption_by_default()["EbsEncryptionByDefault"]:
        return []
    return [_f("SEC-007", "security", "low", "EBS encryption by default is off", region, region,
               "New volumes in this region are created unencrypted unless asked.",
               "Enable EBS encryption by default (free, per region).")]


def region_has_workloads(ctx, region) -> bool:
    # read-only and best effort: any running instance, EKS cluster or RDS instance counts as a real workload
    probes = (
        lambda: ctx.client("ec2", region).describe_instances(
            Filters=[{"Name": "instance-state-name", "Values": ["running"]}], MaxResults=5)["Reservations"],
        lambda: ctx.client("eks", region).list_clusters(maxResults=1)["clusters"],
        lambda: ctx.client("rds", region).describe_db_instances(MaxRecords=20)["DBInstances"],
    )
    for probe in probes:
        try:
            if probe():
                return True
        except Exception:  # noqa: BLE001 - a probe we may not be allowed to run is just "unknown"
            continue
    return False


@check("SEC-008", "well-architected", "security")
def guardduty(ctx, region):
    if ctx.client("guardduty", region).list_detectors()["DetectorIds"]:
        return []
    busy = region_has_workloads(ctx, region)
    return [_f("SEC-008", "security", "low" if busy else "info", "GuardDuty is not enabled", region, region,
               "No managed threat detection. Tradeoff: GuardDuty has a 30-day free trial, then usage-based cost. "
               + ("This region runs workloads." if busy else "This region looks empty (no EC2, EKS or RDS)."),
               "Enable it in regions that run real workloads; skip empty sandboxes to save money.")]


# ---------- Reliability ----------

@check("REL-001", "well-architected", "reliability")
def rds_single_az(ctx, region):
    rds = ctx.client("rds", region)
    out = []
    for page in ctx.pages(rds, "describe_db_instances"):
        for db in page["DBInstances"]:
            if not db.get("MultiAZ"):
                out.append(_f("REL-001", "reliability", "low", "RDS instance is single-AZ",
                              db["DBInstanceIdentifier"], region,
                              "An AZ failure means downtime. Multi-AZ doubles the instance price.",
                              "Enable Multi-AZ for production databases only."))
    return out


@check("REL-002", "well-architected", "reliability", scope="global")
def s3_versioning(ctx, region):
    s3 = ctx.client("s3")
    out = []
    for b in s3.list_buckets().get("Buckets", [])[:50]:
        try:
            if s3.get_bucket_versioning(Bucket=b["Name"]).get("Status") != "Enabled":
                out.append(_f("REL-002", "reliability", "info", "S3 bucket without versioning", b["Name"],
                              "global", "Accidental deletes and overwrites are not recoverable.",
                              "Enable versioning plus a lifecycle rule for non-current versions."))
        except Exception:
            continue
    return out


# ---------- Performance & sustainability ----------

PREVIOUS_GEN = re.compile(r"^(t1|t2|m1|m2|m3|m4|c1|c3|c4|r3|r4|i2|d2)\.")


def is_previous_gen(instance_type: str) -> bool:
    return bool(PREVIOUS_GEN.match(instance_type))


def is_x86_only_family(instance_type: str) -> bool:
    fam = instance_type.split(".")[0]
    return bool(re.match(r"^(t3|t3a|m5|m5a|m6i|m6a|m7i|c5|c5a|c6i|c6a|c7i|r5|r5a|r6i|r6a|r7i)$", fam))


@check("PERF-001", "well-architected", "performance-efficiency")
def previous_generation(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_instances",
                          Filters=[{"Name": "instance-state-name", "Values": ["running"]}]):
        for r in page["Reservations"]:
            for i in r["Instances"]:
                if is_previous_gen(i["InstanceType"]):
                    out.append(_f("PERF-001", "performance-efficiency", "low",
                                  f"Previous-generation instance type {i['InstanceType']}", i["InstanceId"],
                                  region, "Newer generations are faster and usually cheaper.",
                                  "Move to the current generation (e.g. t3/t4g, m6i/m7g)."))
    return out


@check("SUS-001", "well-architected", "sustainability")
def non_graviton(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_instances",
                          Filters=[{"Name": "instance-state-name", "Values": ["running"]}]):
        for r in page["Reservations"]:
            for i in r["Instances"]:
                if is_x86_only_family(i["InstanceType"]):
                    out.append(_f("SUS-001", "sustainability", "info",
                                  f"x86 instance ({i['InstanceType']}) could run on Graviton", i["InstanceId"],
                                  region, "Graviton typically gives better price-performance and lower energy use.",
                                  "Test the workload on an arm64 (g-suffix) instance type."))
    return out
