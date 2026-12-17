# can you see, recover and patch what you run?
from __future__ import annotations

from ..models import Finding
from ..registry import check

PILLAR = "operational-excellence"

# runtimes aws no longer patches. kept short on purpose, better to miss one
# than to flag a runtime that is still fine.
DEPRECATED_RUNTIMES = {
    "python2.7", "python3.6", "python3.7", "python3.8",
    "nodejs10.x", "nodejs12.x", "nodejs14.x", "nodejs16.x",
    "dotnetcore2.1", "dotnetcore3.1", "ruby2.5", "ruby2.7", "java8", "go1.x",
}


def _f(check_id, sev, title, resource, region, detail, fix, pillar=PILLAR):
    return Finding(check_id, "ops", pillar, sev, title, resource, region, 0.0, detail, fix)


@check("OPS-001", "ops", PILLAR, scope="global")
def no_alarms(ctx, region):
    cw = ctx.client("cloudwatch")
    resp = cw.describe_alarms(MaxRecords=1, AlarmTypes=["MetricAlarm", "CompositeAlarm"])
    if resp["MetricAlarms"] or resp["CompositeAlarms"]:
        return []
    return [_f("OPS-001", "medium", "No CloudWatch alarms in the home region", ctx.home_region, ctx.home_region,
               "Nothing pages anyone when something breaks or spend spikes.",
               "Add at least an error-rate alarm per critical service and a billing alarm.")]


@check("OPS-002", "ops", PILLAR, scope="global")
def cloudtrail(ctx, region):
    ct = ctx.client("cloudtrail")
    for t in ct.describe_trails(includeShadowTrails=False)["trailList"]:
        if t.get("IsMultiRegionTrail") and ct.get_trail_status(Name=t["TrailARN"]).get("IsLogging"):
            return []
    return [_f("OPS-002", "high", "No active multi-region CloudTrail trail", "cloudtrail", "global",
               "You cannot answer 'who changed this?' after an incident.",
               "Create a multi-region trail logging to a private S3 bucket.", "security")]


@check("OPS-003", "ops", PILLAR)
def deprecated_lambda_runtimes(ctx, region):
    lam = ctx.client("lambda", region)
    out = []
    for page in ctx.pages(lam, "list_functions"):
        for fn in page["Functions"]:
            if fn.get("Runtime") in DEPRECATED_RUNTIMES:
                out.append(_f("OPS-003", "medium", f"Lambda on retired runtime {fn['Runtime']}",
                              fn["FunctionName"], region, "No security patches; AWS may block updates.",
                              "Move to a currently supported runtime."))
    return out


@check("OPS-004", "ops", PILLAR)
def rds_without_backups(ctx, region):
    rds = ctx.client("rds", region)
    out = []
    for page in ctx.pages(rds, "describe_db_instances"):
        for db in page["DBInstances"]:
            if db.get("BackupRetentionPeriod", 0) == 0:
                out.append(_f("OPS-004", "high", "RDS instance has automated backups disabled",
                              db["DBInstanceIdentifier"], region, "No point-in-time recovery.",
                              "Set backup retention to at least 7 days.", "reliability"))
    return out


@check("OPS-005", "ops", PILLAR)
def instances_outside_ssm(ctx, region):
    ec2, ssm = ctx.client("ec2", region), ctx.client("ssm", region)
    running = {}
    for page in ctx.pages(ec2, "describe_instances",
                          Filters=[{"Name": "instance-state-name", "Values": ["running"]}]):
        for r in page["Reservations"]:
            for i in r["Instances"]:
                running[i["InstanceId"]] = i
    if not running:
        return []
    managed = {i["InstanceId"] for p in ctx.pages(ssm, "describe_instance_information")
               for i in p["InstanceInformationList"]}
    return [_f("OPS-005", "low", "Running instance not managed by Systems Manager", iid, region,
               "No patching, inventory or session access without SSH keys.",
               "Attach the AmazonSSMManagedInstanceCore role and install the SSM agent.")
            for iid in running if iid not in managed]
