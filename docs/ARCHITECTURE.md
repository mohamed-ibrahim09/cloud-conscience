# Architecture notes

Not a spec, just why things are the way they are.

## What I wanted

Something that sweeps a few regions once a week for almost no money and cannot break anything. I did not want auto-fix, a dashboard, or a rival to Trusted Advisor. It is a small opinionated checker.

## The flow

EventBridge starts the Lambda. The Lambda loops over the checks: regional ones once per region, global ones once. Every check is wrapped, so if one dies with an AccessDenied it goes into the report and the rest keep going. It also stops starting new checks when the 300 second timeout gets close.

Findings are sorted by `estimated dollars a month + severity * 25`. The 25 is just a number I picked so a critical security gap beats a $5 leak but real money still beats noise. It lives in one line of `models.py` if you hate it.

The top 25 go to the model for a summary. Then it writes the report to S3 twice, once under today's date and once under `latest/`, and publishes to SNS. Before writing it reads the old `latest/findings.json` to work out what is new and what is gone since last time.

## Choices

**Plain checks, model for the words.** I did not want a model "looking at the account". It would say different things on different days, cost more, and I could not test it. So the checks find things, and the model only turns a sorted list into a readable paragraph. The report says which of the two wrote the summary.

**One scanner, three lenses.** FinOps, Ops and Well-Architected all look at the same resources, so one registry with a lens and pillar tag on each check was simpler than three programs.

**Lambda and nothing else.** It is 35 seconds of work a week. No containers, no Step Functions.

**Haiku 5.5.** At first Bedrock refused it with an AccessDenied about AWS Marketplace permissions. I did not want to subscribe on someone else's behalf, so for a while I ran Amazon Nova Lite, which needs no subscription. Later I retried Haiku and it worked from the Lambda role without me changing anything, so my guess is the first call starts a subscription that takes a while. I did not confirm that. Then it broke twice in different ways: Haiku can return a reasoning block before the text, which my parser did not expect, and the model spent my whole 900 token cap thinking. Now the parser skips non-text blocks and the cap is 2500.

**The fallback is a feature.** Both of those failures still produced a full report with the reason written in it. There are tests for that.

**All prices in one file.** If a price is wrong, fix `pricing.py` and every check follows.

## Permissions

The role has the `SecurityAudit` and `ViewOnlyAccess` managed policies (they read config and metadata, not S3 objects) plus a small inline policy: Cost Explorer, Budgets, a few service reads, put and get on its own report folders, publish to its own topic, and InvokeModel on one model.

Other guards: concurrency of 1, a 300 second timeout, a token cap, its own $5 budget alarm, and two off switches (`schedule_enabled` in Terraform, `ENABLED=false` on the function).

The weak spot is prompt injection through resource names and tags, since the model reads them. It has no tools and only writes text, and the real tables sit right next to its summary. A misleading sentence is the worst I can come up with.

## Pillars

Cost is `finops.py`. Operational excellence is `ops.py`. Security, reliability, performance and sustainability are `wellarchitected.py`. Findings carry the pillar name but I did not map them to the individual Well-Architected question ids. That would be worth doing.

## What a run costs

Measured once: 35 seconds billed at 256 MB, about 3.4k tokens in.

- Lambda: about $0.00015
- Cost Explorer: two calls at a cent each, so $0.02, which is most of it
- The model: Nova Lite was about $0.0003 a run. I have not priced Haiku 5.5.
- S3, SNS, logs: basically nothing

About 4 runs a month, so around ten cents.

## Where it falls short

- Prices are list prices. No savings plans, reserved instances or credits.
- Cost Explorer is the past and the scan is now. They can disagree.
- The S3 versioning check stops at 50 buckets, the WAF check at 100 ACLs per scope.
- One account. The region list is config, not discovery.

## Adding a check

```python
@check("FIN-017", "finops", "cost-optimization")
def my_check(ctx, region):
    ec2 = ctx.client("ec2", region)
    ...
    return [Finding(...)]
```

If there is real logic in it, put that in a plain function and test it, like `open_ingress` and `top_movers`.
