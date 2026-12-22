# rough us-east-1 list prices. only used to rank things, not to bill anyone.
# if one is wrong, fix it here and every check follows.
# note: the AWS FinOps agent showed interface endpoints cost ~20% more in eu-central-1 ($0.012/h)
# than the us-east-1 number below, so non-us-east-1 regions are underpriced a bit.
HOURS = 730

NAT_MONTH = 0.045 * HOURS  # per NAT gateway, before data processing
EIP_IDLE_MONTH = 0.005 * HOURS  # public IPv4 address
VPCE_ENI_MONTH = 0.01 * HOURS  # per interface endpoint, per AZ
CLIENT_VPN_ASSOC_MONTH = 0.10 * HOURS  # per Client VPN subnet association, before connection hours
WAF_ACL_MONTH = 6.0  # web ACL ($5) plus a rule or two
RESILIENCE_HUB_APP_MONTH = 15.0
QUICKSIGHT_AUTHOR_MONTH = 24.0
QUICKSIGHT_READER_MONTH = 3.0
WORKSPACE_ALWAYS_ON_MONTH = 35.0
WORKSPACE_AUTO_STOP_MONTH = 12.0
APPSTREAM_INSTANCE_MONTH = 0.10 * HOURS  # rough per running streaming instance
LOG_GB_MONTH = 0.03

EBS_GB_MONTH = {"gp2": 0.10, "gp3": 0.08, "io1": 0.125, "io2": 0.125,
                "st1": 0.045, "sc1": 0.015, "standard": 0.05}

# approximate regional multipliers on the us-east-1 numbers above (rounded; only used to rank things)
VPCE_REGION_FACTOR = {"eu-central-1": 1.2, "eu-west-1": 1.1}  # $0.012/h and $0.011/h vs $0.010/h
NAT_REGION_FACTOR = {"eu-central-1": 1.16, "eu-west-1": 1.07}  # $0.052/h and $0.048/h vs $0.045/h
