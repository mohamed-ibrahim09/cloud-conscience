# 🧠 cloud-conscience: A Weekly Conscience for Your AWS Bill

[![CI](https://github.com/mohamed-ibrahim09/cloud-conscience/actions/workflows/ci.yml/badge.svg)](https://github.com/mohamed-ibrahim09/cloud-conscience/actions/workflows/ci.yml)
![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![Lambda](https://img.shields.io/badge/AWS-Lambda-FF9900?style=flat-square&logo=awslambda&logoColor=white)
![Bedrock](https://img.shields.io/badge/Amazon-Bedrock-232F3E?style=flat-square&logo=amazonaws)
![FinOps Agent](https://img.shields.io/badge/AWS-FinOps_Agent-FF9900?style=flat-square&logo=amazonaws)
![DevOps Agent](https://img.shields.io/badge/AWS-DevOps_Agent-FF4F8B?style=flat-square&logo=amazonaws)
![Terraform](https://img.shields.io/badge/IaC-Terraform-7B42BC?style=flat-square&logo=terraform&logoColor=white)
![CloudFormation](https://img.shields.io/badge/IaC-CloudFormation-FF4F8B?style=flat-square&logo=amazonaws)

> **💡 Key Takeaway:** A read-only Lambda sweeps four regions every Monday for waste, a small model explains the worst of it, and AWS's own FinOps and DevOps agents check the findings against the live account. The scanner knows what exists, the agents know why a month cost what it cost, and nothing here is wired to change your resources.

![Demo walkthrough](assets/demo.gif)

*A walkthrough built from real screenshots of the live run: the bill, the scanner, the context file given to the FinOps agent, and the weekly DevOps review.*

**Jump to:** [Overview](#-project-overview) · [How it works](#%EF%B8%8F-how-it-works) · [Key features](#-key-features) · [Deploy it](#%EF%B8%8F-deploy-it-yourself) · [Proof it works](#-proof-it-works) · [Lessons learned](#-challenges--lessons-learned) · [Cost](#-what-it-costs) · [Documentation](#-documentation) · [Limitations](#-limitations-and-next-steps)

---

## 📸 Project Overview

My sandbox account has a $400 monthly budget. November closed at **$382**, and I had no idea where it went.

The obvious suspect was EC2. It turned out to be about **4%** of the bill. The real culprits were a line-up I never expected: QuickSight ($118), VPC ($87), WorkSpaces ($59), Resilience Hub ($37) and WAF ($29), spread over four regions. Cost Explorer tells you *what* cost money, never *which resource*, and the console only shows one region at a time. So the case stayed open.

I wanted something that would nag me about this every week, the way a conscience does. That is **cloud-conscience**: a small serverless scanner that reads the account, ranks what it finds by dollars, says what changed since last week, and emails the result. Halfway through I found out AWS now ships its own agents for ops, cost and architecture, so I put them on the same case and compared notes.

![Architecture diagram: the AWS-managed agents on the left, the cloud-conscience scanner on the right](assets/architecture-lucid.png)

*Two sides of the same investigation. On the right, my scanner: EventBridge starts a read-only Lambda, a Bedrock model writes the summary, and the report lands in S3 and in my inbox. On the left, the AWS agents. The blue arrow is the part I care about: they check each other's work. The grey box is the Well-Architected agent, which needs a paid support plan, so I left it off.*

---

## 🏗️ How It Works

```text
EventBridge (Mondays) ──> Lambda (read-only role)
                           1. Check      32 plain Python checks across 4 regions (a failing check never stops the rest)
                           2. Rank       estimated dollars + severity, biggest first
                           3. Compare    read last week's latest/findings.json: what is new, what is gone
                           4. Summarise  Bedrock, Claude Haiku 5.5 (falls back to a template if the call fails)
                           5. Deliver    S3 reports/<date>/ and latest/, plus an HTML email (SES, or plain text through SNS)

CloudWatch alarm ──> EventBridge ──> Lambda (monthly limit) ──> AWS DevOps agent investigates
AWS DevOps agent ──every 7 days──> reads s3://<bucket>/latest/ ──> checks the top findings against the live account
AWS FinOps agent ──reads──> finops-context.md (cost findings only, written to S3 every run, uploaded by hand)
```

The part I like most is the loop between the two sides. The FinOps agent cannot read my S3 bucket, so I gave it a cost-only copy of the report as a context file and asked what was still costing money. It checked billing and the live account, confirmed all eleven findings, and then told me one of my recommendations was wrong. That is the whole point of having two independent opinions.

---

## 🔑 Key Features

### 🔎 32 plain checks, no magic
Idle NAT gateways, volumes nobody uses, Elastic IPs, interface VPC endpoints, Client VPN endpoints, log groups that never expire, WorkSpaces, QuickSight seats, open security groups, missing alarms, and more. Each finding carries a rough dollar amount, a severity and a Well-Architected pillar. The checks are ordinary Python functions that call read-only APIs, so the same account gives the same answer every time.

### 🧠 The model explains, it never finds
Claude Haiku 5.5 reads the top 25 findings and writes a short summary. It has no tools and finds nothing itself. If the call fails for any reason, the report falls back to a template and says so, which happened twice while I was building this.

### 🔁 What changed since last week
Every run reads the previous `latest/findings.json` and reports how many findings are new, how many are resolved, and roughly how many dollars stopped being flagged.

### 🤝 Checked by AWS's own agents
The FinOps agent reproduced my $382.00 total exactly and spotted that most of the VPC line was a **Client VPN endpoint billed for 738 hours** that I had blamed on NAT gateways. My scanner had no check for that, so now it does. The DevOps agent reads `latest/` every week and verifies the top findings.

### 🚨 Alarms start an investigation
When a CloudWatch alarm goes off, the DevOps agent gets asked to look into it. There is a hard limit on investigations per month, repeats within 12 hours are skipped, and autoscaling alarms are ignored, because every investigation costs money.

### 🧾 The agents get a report card
Every review ends with a verdict per finding: confirmed, gone, unverified or wrong. The weekly email shows the score, plus how many minutes the DevOps agent worked this month and what that costs.

### 🗺️ One file that explains the account
`agents/environment.md` says what each thing is for and who owns it. Both agents read it, so a lab does not get reported as waste. The real file stays in a private bucket. [`docs/environment.example.md`](docs/environment.example.md) shows the shape.

### 🛡️ Safe by design
| Control | How it works |
|---|---|
| **Read-only** | The role is `SecurityAudit` + `ViewOnlyAccess` plus a few reads. It cannot change anything and cannot read S3 object contents |
| **Bounded** | Concurrency of 1, a 300 second timeout, a token cap, one model, four regions |
| **AWS agents** | Their managed policies are broader than read-only. I added an explicit deny on `support:CreateCase` to the DevOps agent's role. Details in [`docs/PRODUCTION.md`](docs/PRODUCTION.md) |
| **Kill switches** | `schedule_enabled=false` in Terraform, or `ENABLED=false` on the function |
| **Graceful failure** | A check that fails is listed in the report, never silently dropped. A model that fails means a template summary |
| **Untrusted names** | The model sees resource names, so it gets no tools. The deterministic tables sit next to its summary and are the real answer |
| **Private findings** | Security findings are not published in this repo and were not uploaded to the FinOps agent |

---

## 🛠️ Deploy It Yourself

### Step 1: Run the tests
```bash
python -m unittest discover -s tests
```
No AWS needed. They cover the ranking, the diff, the redaction and the model fallback.

### Step 2: Deploy the scanner
```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # put your email in, it is git-ignored
terraform init
terraform apply
```
Click the confirmation link that SNS emails you. Built the stack another way first? The [runbook](docs/RUNBOOK.md) shows how Terraform can adopt it.

### Step 3: Run it once
```bash
aws lambda invoke --function-name cloud-conscience --payload '{}' \
  --cli-binary-format raw-in-base64-out out.json
```

### Step 4 (optional): Add the AWS agents
```bash
aws cloudformation deploy --stack-name cloud-conscience-ops-agent \
  --template-file infra/cloudformation/ops-agent-space.yaml \
  --capabilities CAPABILITY_NAMED_IAM --parameter-overrides ReportBucket=<your report bucket>

aws cloudformation deploy --stack-name cloud-conscience-ops-review \
  --template-file infra/cloudformation/ops-agent-review.yaml \
  --parameter-overrides AgentSpaceId=<from the first stack> ReportBucket=<your report bucket>
```
The FinOps agent has no CloudFormation resource yet, so it is a six-step console wizard. [`docs/AWS-AGENTS.md`](docs/AWS-AGENTS.md) walks through it.

### Step 5: Clean up
```bash
terraform destroy
aws cloudformation delete-stack --stack-name cloud-conscience-ops-review
aws cloudformation delete-stack --stack-name cloud-conscience-ops-agent
```

---

## 📷 Proof It Works

Everything below is from a real run in my own AWS account (us-east-1, eu-west-1, eu-central-1 and us-west-2). Account IDs are cropped out.

### The bill, solved twice
![The FinOps agent's November table: total 382.00 dollars, QuickSight, VPC, WorkSpaces, Resilience Hub, WAF](assets/01-november-costs.png)

I asked the FinOps agent what the account spent in November and which of the top six looked idle. It took about two minutes. The total was **$382.00**, identical to my Cost Explorer query, and the top five matched. Then it went further: the $86.91 VPC line was mostly a Client VPN endpoint running 738 hours ($73.79), WorkSpaces billed $59.26 for 23 hours of real use, and WAF billed $29.16 for one request all month.

### Setting up the FinOps agent
![Wizard step 1: naming the agent](assets/02-finops-agent-name.png)
![Review step: auto-created roles, no Data Hub, no integrations](assets/03-finops-agent-review.png)
![Agent created successfully](assets/04-finops-agent-created.png)

Six steps, and I took the safe defaults: an auto-created agent role that reads cost data (its only writes are EventBridge rules it creates itself), an auto-created operator role, no Data Hub, no Jira, no Slack. It is free while in preview.

### Giving it the scanner's report
![Context files page showing finops-context.md as Active](assets/05-finops-context-file.png)

The agent cannot read my S3 bucket, so I used its Context files feature and uploaded a copy of the report with the security findings removed. Then I asked which findings were still costing money. It read the file, checked billing and the live account, and answered that all eleven still were, at about **$37 a month** where I had guessed $32. It had also noticed my VPC endpoints were created on the same day as two Windows instances, so they probably carry Session Manager traffic. My advice to delete the unused ones could have locked me out. I rewrote it.

### The DevOps agent, wired in
![CloudFormation: the agent space stack and the weekly review stack, both complete](assets/06-cloudformation-stacks.png)

Two stacks: one creates the agent space and lets it read only the `latest/` folder, the other adds a skill, a small custom agent and a weekly trigger. The first review took 64 billed seconds, about $0.53. Of ten findings it confirmed four, could not check two, and marked four wrong, because my scanner had flagged VPC endpoints and a WAF ACL that are in use.

### The report itself
A sanitized copy of a real report is in [`docs/sample-report.md`](docs/sample-report.md), with account IDs, resource IDs and names redacted and the security findings left out.

---

## 🧩 Challenges & Lessons Learned

- **The first model was refused.** Bedrock answered an `AccessDeniedException` asking for AWS Marketplace permissions. I did not want to subscribe on someone else's behalf, so I ran Amazon Nova Lite for a while. Later I retried Haiku 5.5 and it worked from the Lambda role without any change from me. My guess is the first call starts a subscription that takes a while. I did not confirm that.
- **Then Haiku broke my parser.** It can return a reasoning block before the text, so `content[0]["text"]` raised a `KeyError`. The report fell back to the template and kept working, which is the reason the fallback exists. Now the parser skips blocks that have no text.
- **And it ate my token cap.** With a 900 token limit the model spent the whole budget thinking and the summary stopped mid-sentence. The cap is 2,500 now.
- **The agent corrected me twice.** First I had no Client VPN check, then my endpoint advice was risky. Both are fixed. I would rather be corrected by an agent than by an outage.
- **The past and the present disagree.** Resilience Hub billed $34.73 in December, but there are zero apps in any of the four regions, and the Client VPN endpoint is gone too. Billing remembers, a scan sees now. I print that in the report instead of hiding it.
- **I left the third agent off on purpose.** The Well-Architected agent needs Business Support+ or higher, and paying for support to review a sandbox did not feel like cutting costs.

---

## 💰 What It Costs

About **ten cents a month**, almost all of it Cost Explorer API calls at a cent each. The Lambda runs about 35 seconds at 256 MB, which I measured. The model adds a little more, and I have not looked up Haiku 5.5's price yet. The FinOps agent is free in preview. The DevOps agent is the only part that can get expensive: $0.0083 per second of work, so about 50 cents a minute, and nothing while idle. New customers get two free months. After that, a weekly review like the first one is about $2.30 a month, and each alarm investigation is about $4 at AWS's own eight minute average. The limit here is five a month, so the worst case is roughly $23. A budget and a daily alarm warn me before that.

---

## 📚 Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the flow, the choices and why
- [`docs/AWS-AGENTS.md`](docs/AWS-AGENTS.md): setting up the AWS agents and the full comparison
- [`docs/PRODUCTION.md`](docs/PRODUCTION.md): what the agents can actually do, and how to roll them out to prod
- [`docs/RUNBOOK.md`](docs/RUNBOOK.md): deploy, run, turn off, troubleshoot
- [`docs/sample-report.md`](docs/sample-report.md): a sanitized real report

---

## 🚧 Limitations and Next Steps

- **Prices are rough.** They are us-east-1 list prices, and the FinOps agent showed that eu-central-1 interface endpoints cost about 20% more. Good for ranking, not for billing.
- **One account.** Scanning a whole AWS Organization is the obvious next step: a read-only role in each member account, with the report grouped by account.
- **The Terraform is validated, not battle-tested.** CI runs `terraform validate`, but I never ran a real `plan` on an empty account, because I deployed the first version with API calls. Read the plan before you apply.
- **The scanner sees that something exists, not that it is used.** The first DevOps review marked four of ten findings wrong for that reason. Checking what a WAF ACL is attached to is the next fix.
- **Next:** write the diff into the email subject, add a check for idle WorkSpaces from usage data, and map findings to individual Well-Architected question IDs.

---

## 📄 License

MIT. Built by [Mohamed Elhadad](https://github.com/mohamed-ibrahim09).
