# things that quietly cost money
from __future__ import annotations

from datetime import date, timedelta

from .. import pricing as P
from ..models import Finding, severity_for_cost
from ..registry import check

PILLAR = "cost-optimization"


def _f(check_id, title, resource, region, usd, detail, fix, severity=None):
    return Finding(check_id, "finops", PILLAR, severity or severity_for_cost(usd),
                   title, resource, region, round(usd, 2), detail, fix)


@check("FIN-001", "finops", PILLAR)
def unattached_volumes(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_volumes", Filters=[{"Name": "status", "Values": ["available"]}]):
        for v in page["Volumes"]:
            usd = v["Size"] * P.EBS_GB_MONTH.get(v["VolumeType"], 0.10)
            out.append(_f("FIN-001", f"Unattached EBS volume ({v['Size']} GiB {v['VolumeType']})",
                          v["VolumeId"], region, usd,
                          "Not attached to any instance but still billed per GiB-month.",
                          "Snapshot it if you may need it, then delete the volume."))
    return out


@check("FIN-002", "finops", PILLAR)
def idle_elastic_ips(ctx, region):
    ec2 = ctx.client("ec2", region)
    return [_f("FIN-002", "Elastic IP not associated with anything", a.get("PublicIp", "?"), region,
               P.EIP_IDLE_MONTH, "Public IPv4 addresses are billed hourly, used or not.",
               "Release the address.", "low")
            for a in ec2.describe_addresses()["Addresses"] if "AssociationId" not in a]


@check("FIN-003", "finops", PILLAR)
def nat_gateways(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_nat_gateways", Filter=[{"Name": "state", "Values": ["available"]}]):
        for n in page["NatGateways"]:
            out.append(_f("FIN-003", "NAT gateway running", n["NatGatewayId"], region, P.NAT_MONTH * P.NAT_REGION_FACTOR.get(region, 1.0),
                          f"In {n['VpcId']}. Billed hourly plus $0.045/GB processed.",
                          "Delete if idle, use VPC gateway endpoints for S3/DynamoDB, "
                          "or share one NAT per VPC in non-prod."))
    return out


@check("FIN-004", "finops", PILLAR)
def interface_endpoints(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_vpc_endpoints",
                          Filters=[{"Name": "vpc-endpoint-type", "Values": ["Interface"]}]):
        for e in page["VpcEndpoints"]:
            azs = max(len(e.get("SubnetIds", [])), 1)
            made = str(e.get("CreationTimestamp", ""))[:10] or "unknown date"
            out.append(_f("FIN-004", f"Interface VPC endpoint ({e['ServiceName'].split('.')[-1]})",
                          e["VpcEndpointId"], region,
                          azs * P.VPCE_ENI_MONTH * P.VPCE_REGION_FACTOR.get(region, 1.0),
                          f"{azs} AZ(s), created {made}, billed hourly per AZ plus data processed.",
                          "Check what uses it before deleting. SSM endpoints are often how Session Manager "
                          "reaches instances with no public IP."))
    return out


@check("FIN-005", "finops", PILLAR)
def stopped_instances(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_instances",
                          Filters=[{"Name": "instance-state-name", "Values": ["stopped"]}]):
        for r in page["Reservations"]:
            for i in r["Instances"]:
                ids = [b["Ebs"]["VolumeId"] for b in i.get("BlockDeviceMappings", []) if "Ebs" in b]
                usd = 0.0
                if ids:
                    vols = ec2.describe_volumes(VolumeIds=ids)["Volumes"]
                    usd = sum(v["Size"] * P.EBS_GB_MONTH.get(v["VolumeType"], 0.10) for v in vols)
                out.append(_f("FIN-005", "Stopped instance still paying for its disks", i["InstanceId"],
                              region, usd, "Compute is free while stopped, attached EBS volumes are not.",
                              "Terminate it (after an AMI/snapshot) if it will not be restarted.", "low"))
    return out


@check("FIN-006", "finops", PILLAR)
def gp2_volumes(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_volumes", Filters=[{"Name": "volume-type", "Values": ["gp2"]}]):
        for v in page["Volumes"]:
            out.append(_f("FIN-006", f"gp2 volume ({v['Size']} GiB) could be gp3", v["VolumeId"], region,
                          v["Size"] * (P.EBS_GB_MONTH["gp2"] - P.EBS_GB_MONTH["gp3"]),
                          "gp3 is about 20% cheaper per GiB with the same baseline performance. "
                          "Dollar figure is the saving, not the cost.",
                          "Modify the volume type to gp3 (online, no downtime).", "low"))
    return out


@check("FIN-007", "finops", PILLAR)
def log_groups_without_retention(ctx, region):
    logs = ctx.client("logs", region)
    out = []
    for page in ctx.pages(logs, "describe_log_groups"):
        for g in page["logGroups"]:
            gb = g.get("storedBytes", 0) / 1e9
            if "retentionInDays" not in g and gb >= 1:
                out.append(_f("FIN-007", f"Log group keeps {gb:.1f} GB forever", g["logGroupName"], region,
                              gb * P.LOG_GB_MONTH, "No retention policy: logs are stored and billed indefinitely.",
                              "Set a retention period (e.g. 30 or 90 days).", "low"))
    return out


@check("FIN-008", "finops", PILLAR)
def waf_web_acls(ctx, region):
    waf = ctx.client("wafv2", region)
    scopes = ["REGIONAL"] + (["CLOUDFRONT"] if region == "us-east-1" else [])
    out = []
    for scope in scopes:
        for acl in waf.list_web_acls(Scope=scope, Limit=100)["WebACLs"]:
            out.append(_f("FIN-008", f"WAF web ACL ({scope.lower()})", acl["Name"], region, P.WAF_ACL_MONTH,
                          "Billed monthly per ACL and rule, plus per million requests.",
                          "Confirm the ACL protects something live; delete it if not."))
    return out


@check("FIN-009", "finops", PILLAR, scope="global")
def quicksight_subscription(ctx, region):
    qs = ctx.client("quicksight", "us-east-1")
    acct = ctx.account_id
    try:
        sub = qs.describe_account_subscription(AwsAccountId=acct)["AccountInfo"]
    except Exception as e:  # not subscribed -> nothing to report
        if getattr(e, "response", {}).get("Error", {}).get("Code") == "ResourceNotFoundException":
            return []
        raise
    if sub.get("AccountSubscriptionStatus") != "ACCOUNT_CREATED":
        return []
    usd, detail = P.QUICKSIGHT_AUTHOR_MONTH, "Could not list users; assuming one author seat."
    try:
        users = [u for p in ctx.pages(qs, "list_users", AwsAccountId=acct, Namespace="default")
                 for u in p["UserList"]]
        usd = sum(P.QUICKSIGHT_READER_MONTH if u["Role"] == "READER" else P.QUICKSIGHT_AUTHOR_MONTH
                  for u in users)
        detail = f"{len(users)} user seat(s). Seats bill monthly even if nobody opens a dashboard."
    except Exception:
        pass
    return [_f("FIN-009", f"QuickSight subscription active ({sub.get('Edition', '?')})", "quicksight",
               "global", usd, detail, "Delete unused users, or unsubscribe the account if you do not use it.")]


@check("FIN-010", "finops", PILLAR)
def resilience_hub_apps(ctx, region):
    rh = ctx.client("resiliencehub", region)
    out = []
    for page in ctx.pages(rh, "list_apps"):
        for a in page["appSummaries"]:
            out.append(_f("FIN-010", "Resilience Hub application", a["name"], region,
                          P.RESILIENCE_HUB_APP_MONTH,
                          "Each application is billed monthly plus per assessment run.",
                          "Delete applications you are not actively assessing."))
    return out


@check("FIN-011", "finops", PILLAR)
def workspaces(ctx, region):
    ws = ctx.client("workspaces", region)
    out = []
    for page in ctx.pages(ws, "describe_workspaces"):
        for w in page["Workspaces"]:
            mode = w.get("WorkspaceProperties", {}).get("RunningMode", "AUTO_STOP")
            usd = P.WORKSPACE_ALWAYS_ON_MONTH if mode == "ALWAYS_ON" else P.WORKSPACE_AUTO_STOP_MONTH
            out.append(_f("FIN-011", f"WorkSpace ({mode})", w["WorkspaceId"], region, usd,
                          f"State {w.get('State')}. Monthly fee applies in either mode.",
                          "Terminate unused WorkSpaces; prefer AUTO_STOP."))
    return out


@check("FIN-012", "finops", PILLAR)
def appstream_fleets(ctx, region):
    app = ctx.client("appstream", region)
    out = []
    for page in ctx.pages(app, "describe_fleets"):
        for f in page["Fleets"]:
            cap = f.get("ComputeCapacityStatus", {})
            running, in_use = cap.get("Running", 0), cap.get("InUse", 0)
            if running > 0 and in_use == 0:
                out.append(_f("FIN-012", f"AppStream fleet running {running} instance(s) with no sessions",
                              f["Name"], region, running * P.APPSTREAM_INSTANCE_MONTH,
                              "Instances are billed while running even when nobody streams.",
                              "Scale minimum capacity to 0 or stop the fleet."))
    return out


def budget_findings(budgets: list[dict]) -> list[Finding]:
    if not budgets:
        return [Finding("FIN-013", "finops", PILLAR, "high", "No AWS Budget configured", "budgets", "global",
                        0.0, "Nothing will warn you before a surprise bill.",
                        "Create a monthly cost budget with 50/80/100% alerts.")]
    out = []
    for b in budgets:
        limit = float(b["BudgetLimit"]["Amount"])
        actual = float(b.get("CalculatedSpend", {}).get("ActualSpend", {}).get("Amount", 0))
        forecast = float(b.get("CalculatedSpend", {}).get("ForecastedSpend", {}).get("Amount", 0))
        if limit and actual / limit >= 0.8:
            out.append(Finding("FIN-013", "finops", PILLAR, "high",
                               f"Budget {b['BudgetName']} is {actual / limit:.0%} used", b["BudgetName"],
                               "global", 0.0, f"${actual:.2f} of ${limit:.2f}.",
                               "Find the top movers in this report and act before month end."))
        elif limit and forecast > limit:
            out.append(Finding("FIN-013", "finops", PILLAR, "medium",
                               f"Budget {b['BudgetName']} forecast to overspend", b["BudgetName"],
                               "global", 0.0, f"Forecast ${forecast:.2f} vs limit ${limit:.2f}.",
                               "Review the cost movers and trim before the forecast materialises."))
    return out


@check("FIN-013", "finops", PILLAR, scope="global")
def budgets(ctx, region):
    client = ctx.client("budgets", "us-east-1")
    items = [b for p in ctx.pages(client, "describe_budgets", AccountId=ctx.account_id)
             for b in p.get("Budgets", [])]
    return budget_findings(items)


def top_movers(prev: dict[str, float], cur: dict[str, float], prev_days: int, cur_days: int,
               min_usd: float = 20.0, min_pct: float = 0.3, top: int = 3) -> list[tuple[str, float, float]]:
    # compares the daily run-rate per service, returns (service, prev_monthly, cur_monthly)
    rows = []
    for svc, cur_total in cur.items():
        prev_monthly = prev.get(svc, 0.0) / prev_days * 30
        cur_monthly = cur_total / max(cur_days, 1) * 30
        delta = cur_monthly - prev_monthly
        if delta >= min_usd and (prev_monthly == 0 or delta / prev_monthly >= min_pct):
            rows.append((svc, prev_monthly, cur_monthly))
    rows.sort(key=lambda r: r[2] - r[1], reverse=True)
    return rows[:top]


# usage-type prefixes Cost Explorer puts in front of a usage type, so we can name the region
USAGE_REGION = {"USE1": "us-east-1", "USE2": "us-east-2", "USW1": "us-west-1", "USW2": "us-west-2",
                "EU": "eu-west-1", "EUC1": "eu-central-1", "EUW2": "eu-west-2", "EUW3": "eu-west-3",
                "EUN1": "eu-north-1", "APS1": "ap-southeast-1", "APN1": "ap-northeast-1"}


def describe_usage_type(usage_type: str) -> str:
    # "EUC1-BoxUsage:t3.medium" -> "BoxUsage:t3.medium (eu-central-1)"; no prefix means us-east-1
    head, sep, rest = usage_type.partition("-")
    if sep and head in USAGE_REGION:
        return f"{rest} ({USAGE_REGION[head]})"
    return f"{usage_type} (us-east-1)"


def usage_drilldown(ctx, svc: str, start, end, top: int = 3, min_usd: float = 0.5) -> list[tuple[str, float]]:
    # read-only: Cost Explorer, one service, grouped by usage type. names what the money was spent on.
    ce = ctx.client("ce", "us-east-1")
    resp = ce.get_cost_and_usage(TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
                                 Granularity="MONTHLY", Metrics=["UnblendedCost"],
                                 Filter={"Dimensions": {"Key": "SERVICE", "Values": [svc]}},
                                 GroupBy=[{"Type": "DIMENSION", "Key": "USAGE_TYPE"}])
    totals: dict[str, float] = {}
    for t in resp["ResultsByTime"]:
        for g in t["Groups"]:
            totals[g["Keys"][0]] = totals.get(g["Keys"][0], 0.0) + float(g["Metrics"]["UnblendedCost"]["Amount"])
    rows = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    return [(k, v) for k, v in rows[:top] if v >= min_usd]


def running_instances(ctx) -> list[dict]:
    # read-only: every running instance in the scanned regions, with the tags that say whose it is
    out = []
    for region in ctx.regions:
        ec2 = ctx.client("ec2", region)
        for page in ctx.pages(ec2, "describe_instances",
                              Filters=[{"Name": "instance-state-name", "Values": ["running"]}]):
            for r in page["Reservations"]:
                for i in r["Instances"]:
                    tags = {t["Key"]: t["Value"] for t in i.get("Tags", [])}
                    out.append({"id": i["InstanceId"], "type": i["InstanceType"], "region": region,
                                "since": str(i.get("LaunchTime", ""))[:10],
                                "name": tags.get("Name", "-"),
                                "owner": tags.get("Owner") or tags.get("CreatedBy") or tags.get("Creator") or "-",
                                "os": "Windows" if "windows" in str(i.get("PlatformDetails", "")).lower() else "Linux"})
    return out


EC2_COMPUTE = "Amazon Elastic Compute Cloud - Compute"


def drilldown_text(ctx, svc: str, start, end) -> str:
    # best effort. the report must still go out if any part of the drill-down is not permitted
    parts = []
    try:
        rows = usage_drilldown(ctx, svc, start, end)
        if rows:
            parts.append("Top usage this month: " + "; ".join(f"{describe_usage_type(k)} ${v:,.2f}" for k, v in rows) + ".")
    except Exception:  # noqa: BLE001
        pass
    if svc == EC2_COMPUTE:
        try:
            inst = running_instances(ctx)
            if inst:
                parts.append("Running now: " + "; ".join(
                    f"{i['name']} ({i['id']}, {i['type']} {i['os']}, {i['region']}, since {i['since']}, owner {i['owner']})"
                    for i in inst[:8]) + ".")
        except Exception:  # noqa: BLE001
            pass
    return " ".join(parts)


@check("FIN-014", "finops", PILLAR, scope="global")
def cost_movers(ctx, region):
    ce = ctx.client("ce", "us-east-1")
    today = date.today()
    this_start = today.replace(day=1)
    prev_end = this_start
    prev_start = (prev_end - timedelta(days=1)).replace(day=1)
    if today == this_start:  # nothing accrued yet this month
        return []

    def by_service(start, end):
        resp = ce.get_cost_and_usage(TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
                                     Granularity="MONTHLY", Metrics=["UnblendedCost"],
                                     GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}])
        totals: dict[str, float] = {}
        for t in resp["ResultsByTime"]:
            for g in t["Groups"]:
                totals[g["Keys"][0]] = totals.get(g["Keys"][0], 0.0) + float(g["Metrics"]["UnblendedCost"]["Amount"])
        return totals

    prev = by_service(prev_start, prev_end)
    cur = by_service(this_start, today)
    movers = top_movers(prev, cur, (prev_end - prev_start).days, (today - this_start).days)
    out = []
    for svc, p, c in movers:
        why = drilldown_text(ctx, svc, this_start, today + timedelta(days=1))
        out.append(_f("FIN-014", f"Cost climbing: {svc}", svc, "global", c - p,
                      f"Run-rate ${p:.0f}/mo last month -> ${c:.0f}/mo this month (Cost Explorer). "
                      f"The dollar figure is the month-over-month increase, not a resource price. {why}".strip(),
                      "If this is intended (labs, new workload), no action. Otherwise stop or right-size the "
                      "resources named above." if why else
                      "Open Cost Explorer for this service and trace it to a resource."))
    return out


@check("FIN-015", "finops", PILLAR)
def untagged_instances(ctx, region):
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_instances",
                          Filters=[{"Name": "instance-state-name", "Values": ["running"]}]):
        for r in page["Reservations"]:
            for i in r["Instances"]:
                keys = {t["Key"] for t in i.get("Tags", [])}
                missing = [t for t in ctx.required_tags if t not in keys]
                if missing:
                    out.append(_f("FIN-015", "Running instance missing cost-allocation tags", i["InstanceId"],
                                  region, 0.0, f"Missing tags: {', '.join(missing)}. "
                                  "Without them nobody can be asked who owns the spend.",
                                  "Tag it, and enforce tags with an SCP or tag policy.", "low"))
    return out


def client_vpn_monthly(associations: int) -> float:
    return max(associations, 0) * P.CLIENT_VPN_ASSOC_MONTH


@check("FIN-016", "finops", PILLAR)
def client_vpn_endpoints(ctx, region):
    # the AWS FinOps agent pointed me at this one. most of an $87 "VPC" line was a client vpn
    # endpoint and i had blamed NAT gateways.
    ec2 = ctx.client("ec2", region)
    out = []
    for page in ctx.pages(ec2, "describe_client_vpn_endpoints"):
        for e in page["ClientVpnEndpoints"]:
            eid = e["ClientVpnEndpointId"]
            nets = ec2.describe_client_vpn_target_networks(ClientVpnEndpointId=eid)["ClientVpnTargetNetworks"]
            usd = client_vpn_monthly(len(nets))
            if usd:
                out.append(_f("FIN-016", "Client VPN endpoint with subnet associations", eid, region, usd,
                              f"{len(nets)} association(s), billed hourly whether or not anyone connects.",
                              "Delete the endpoint, or disassociate subnets when nobody needs the VPN."))
    return out


@check("FIN-017", "finops", PILLAR)
def public_ipv4_in_use(ctx, region):
    # since 2024 AWS bills every public IPv4 address, attached or not. idle ones are FIN-002, this is the in-use half.
    ec2 = ctx.client("ec2", region)
    ids = []
    for page in ctx.pages(ec2, "describe_instances",
                          Filters=[{"Name": "instance-state-name", "Values": ["running"]}]):
        for r in page["Reservations"]:
            for i in r["Instances"]:
                if i.get("PublicIpAddress"):
                    ids.append(i["InstanceId"])
    if not ids:
        return []
    return [_f("FIN-017", f"Public IPv4 on {len(ids)} running instance(s)", f"public-ipv4:{region}", region,
               len(ids) * P.EIP_IDLE_MONTH,
               f"In-use public IPv4 addresses are billed too: {', '.join(ids[:5])}{' ...' if len(ids) > 5 else ''}.",
               "Only worth acting on for instances that do not need to be internet-facing "
               "(private subnet + SSM Session Manager, or a load balancer).", "info")]
