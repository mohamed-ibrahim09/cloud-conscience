# The AWS agents

AWS ships its own agents for the three jobs this project started with: ops, cost and architecture. They sit under one thing called AWS Ops Agent. This is what I did with them and what happened when I put them next to my scanner.

I set up two. The third, the Well-Architected one, needs a paid support plan (Business Support+ or higher) and this account does not have one, so I left it off. Paying for support to review a sandbox seemed like the wrong way to cut costs. My own Well-Architected checks cover some of the same ground for free.

## The DevOps agent

It has CloudFormation resources, so it is code. [`infra/ops-agent-space.yaml`](../infra/cloudformation/ops-agent-space.yaml) creates the agent space, two IAM roles and a link to this account. It also lets the agent read the scanner's `latest/` folder in S3, and nothing else.

```bash
aws cloudformation deploy --stack-name cloud-conscience-ops-agent \
  --template-file infra/cloudformation/ops-agent-space.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides ReportBucket=<your report bucket> --region us-east-1
```

[`infra/ops-agent-review.yaml`](../infra/cloudformation/ops-agent-review.yaml) adds a skill, a small custom agent and a weekly trigger. Every Monday at 07:00 UTC, an hour after the scan, the agent reads the scanner's report, checks the top ten findings against the live account, compares my dollar estimates to the real bill, and tells me which findings are confirmed, already gone, or something it could not check. I told it to only read, and its role has an explicit deny on opening support cases. Its AWS-managed policy is broader than read-only, see [PRODUCTION.md](PRODUCTION.md).

Its first run took 64 billed seconds, about $0.53 at list price. It checked ten findings: four confirmed, two it could not check because its role is not allowed to read them, and four it marked wrong. Three of those were the VPC endpoints again, which the lab uses. The fourth was a WAF ACL that is attached to a live API. The scanner lists both by existence, not by use, so it cannot tell. I first created the reviewer without its `use_aws` tool, which it needs to read the report. The template has it now. The DevOps agent bills per second of work and nothing while idle, and there is a free trial for new customers.

## The FinOps agent

No CloudFormation resource for this one yet, so I used the console wizard. Six steps, and I took the defaults: an auto-created agent role that reads cost data (its only writes are EventBridge rules it creates itself), an auto-created operator role, no Data Hub, no Jira, no Slack. It is free while in preview.

![name](../assets/02-finops-agent-name.png)
![review](../assets/03-finops-agent-review.png)
![created](../assets/04-finops-agent-created.png)

### Round one: the November bill

I asked it what the account spent in November and which of the top six things looked idle. It took about two minutes. The total was $382.00, same as Cost Explorer, and the top five matched mine.

![november](../assets/01-november-costs.png)

Then it went past totals and found things I had missed. The $86.91 VPC line was mostly one Client VPN endpoint, running 738 hours ($73.79) whether or not anyone connected. I had assumed NAT gateways. WorkSpaces billed $59.26 for 23 hours of actual use all month. WAF billed $29.16 and saw one request. QuickSight's biggest item was a $54.17 Amazon Q fee, not dashboards. My scanner had no Client VPN check, so I added one.

### Round two: giving it the scanner's report

The agent cannot read my S3 bucket, so I used its Context files feature. I uploaded a cost-only copy of the report, with the security findings taken out, because I did not want those sitting in a third place.

![context](../assets/05-finops-context-file.png)

Then I asked which of the findings were still costing money. It read the file and checked billing and the live account, and said all 11 were still billing. The resource findings came to about $37 a month where I had guessed $32. I had underpriced the endpoints and the WAF ACL. Interface endpoints cost about 20% more in eu-central-1 than my us-east-1 number.

It also explained the "EC2 is climbing" finding, which my scanner could only point at: three instances running right now, two of them Windows t3.mediums.

And it told me I was wrong about something. My advice for the three VPC endpoints was "delete the ones nobody calls". The agent noticed they were created the same day as the two Windows instances, so they are probably how Session Manager reaches machines with no public IP. Deleting them could lock me out. It also guessed that the whole lab (two domain controllers, the endpoints and their disks) is around $123 a month and showed up on one day in late November. I changed the advice and the finding now shows when the endpoint was created.

Things it could not check: which WAF ACL the bill belongs to and which Resilience Hub apps I am paying for (I never gave it permission to list either), and cost per resource, which needs a setting I have not turned on.

## Round three: making them better

After the first two rounds I had a list of what was missing, so I built it.

**Data.** I turned on Compute Optimizer and Cost Optimization Hub, both free, and gave the FinOps agent's role the reads it had complained about: WAF ACLs, Resilience Hub apps, Client VPN endpoints.

**Alarms.** [`ops-agent-alarms.yaml`](../infra/cloudformation/ops-agent-alarms.yaml) sends CloudWatch alarms to the DevOps agent. A small Lambda sits in between to enforce a monthly limit and skip repeats. The Lambda runtime's boto3 does not have a `devops-agent` client yet, so it signs the request by hand. I tested it by forcing one of my own alarms. The agent started within seconds, worked for about three minutes ($1.48 at list price), and said it was a manual test and nothing was broken, which was right.

**A map of the account.** Both agents now get `agents/environment.md`, the DevOps agent from S3 and the FinOps agent inside its uploaded file. It says what is a lab, who owns it, and what only looks idle. That is the file that would have stopped my bad endpoint advice.

**Fresh context, half solved.** The scanner rewrites `agents/finops-context.md` on every run with cost findings only. I gave the FinOps agent permission to read it, and it still said no: it reads bucket settings, never what is inside. I found no upload API either, so I took the permission back and I upload the file by hand when owners or labs change. Delete the old copy when you do. With two files of the same name it read the old one, bad advice included.

**Cost spikes.** In the agent's web app I created an automation in plain words: when Cost Anomaly Detection finds something over $20, find the cause and who did it, and write it down there. The trigger cannot filter by amount, so every anomaly starts a run and the small ones stop after one line. No anomaly has fired it yet.

**A report card.** The weekly review ends with one verdict per finding. The scanner reads it back and the next weekly email shows the score.

**A cost guard.** [`ops-agent-cost-guard.yaml`](../infra/cloudformation/ops-agent-cost-guard.yaml) has a monthly budget and a daily alarm on billed seconds. It only sends email, it does not stop anything.

## So who is better

Neither, they are good at different things. The agent explains why a month cost what it cost and reasons about things like "this probably belongs to that". The scanner knows what exists right now, runs on a schedule for a few cents, and is the same every week. The agent corrected my scanner twice (the missing check and the bad advice) and the scanner gave the agent something concrete to verify. That is the loop I want to keep.

## Cleaning up

```bash
aws cloudformation delete-stack --stack-name cloud-conscience-ops-review --region us-east-1
aws cloudformation delete-stack --stack-name cloud-conscience-ops-alarms --region us-east-1
aws cloudformation delete-stack --stack-name cloud-conscience-ops-cost-guard --region us-east-1
aws cloudformation delete-stack --stack-name cloud-conscience-ops-agent --region us-east-1
```

The FinOps agent is deleted from its page in the console, and its two roles go with it.

## Caveats

Both agents are generative AI and AWS says so on every page, so check before you act. The FinOps agent is a preview and may change. I asked the FinOps agent a handful of questions, and the DevOps agent has done one investigation and one review. This is a comparison, not a benchmark.
