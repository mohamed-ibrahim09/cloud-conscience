# Using the agents in production

I built and tried all of this in a sandbox. Production is a different conversation: other people's data, other people's pager, and a security team that will ask what these things can actually do. This is what I checked before saying yes, and the order I would roll it out in.

Nothing here has been run against a prod account yet. The templates are validated by CloudFormation and the sandbox copy of the agent role is live, but I have not touched a production account.

## What the agents can actually do

I read the IAM policies AWS attaches. Counts are from December 18, 2026, and AWS can change managed policies, so check again before you rely on this.

**DevOps agent.** Its access policy (`AIDevOpsAgentAccessPolicy`) allows 1,007 actions, none of them whole-service wildcards and none explicitly denied.
- It cannot read S3 objects, DynamoDB items, secrets, SSM parameters or KMS keys, and it cannot run commands or start sessions on instances.
- It can read **CloudWatch Logs** (`GetLogEvents`, `FilterLogEvents`, `StartQuery`). In most prod accounts that is where passwords, tokens and customer data end up by accident. This is the biggest thing to think about.
- It has `support:CreateCase`, so it could open real AWS Support cases. I added an explicit deny for that on the role.
- It has `eks:AccessKubernetesApi`, so what it can see in a cluster depends on that cluster's RBAC.
- The operator role, which is what people use through the web app, can create and delete things inside the agent itself (skills, triggers, memory) and can open support cases and create a secret.

**FinOps agent.** The role the wizard creates allows 243 actions, almost all reads. The exception is EventBridge: it can create, edit and delete rules, but only rules tagged as managed by the agent itself, in the same account. It cannot touch your own rules. Its trust policy is pinned to your account and the agent space. The operator role can create and delete the agent's own automations, tasks and documents.

So I was wrong to call them "read-only" earlier. They are mostly read, they cannot change your infrastructure, and a few specific things are worth knowing about.

## Before you start

- **Sign-off.** Ask your security and platform owners before anything. These agents read logs and configuration across accounts, and the output goes to a service that is still being built (the FinOps agent is a preview).
- **A tooling account.** Put the agent space in a separate account, not in prod. Prod accounts are only *sources* that the space is allowed to look at.
- **Support plan.** The Well-Architected agent needs Business Support+ or higher. Prod accounts usually have it already. My sandbox does not, which is why I left that one off. Support customers also get monthly credits toward the DevOps agent.
- **Logs.** Check what your prod log groups contain. If anything sensitive lands in them, decide whether to exclude those accounts, scrub the logs, or skip the DevOps agent there. The agent space has a `KmsKeyArn` option if you want the agent's own stored data under your key.
- **Cost.** The FinOps agent is free in preview. The DevOps agent bills per second of work and nothing while idle, with a free trial for new customers, so a weekly trigger across many accounts will show up on the bill. It publishes metrics under `AWS/AIDevOps` (`ConsumedInvestigationTime`, `ConsumedEvaluationTime`, `ConsumedChatRequests`). Put an alarm on them before you turn on schedules.
- **Preview terms.** Check the preview terms for the FinOps and Well-Architected agents with whoever owns that decision.

## Rollout, in this order

1. **One prod account, chat only.** Deploy `infra/cloudformation/ops-agent-prod-account-role.yaml` in a single low-risk prod account (it needs the monitoring account ID and the agent space ARN). In the tooling account deploy `ops-agent-prod-association.yaml` with the agent space ID and that prod account ID. Leave schedules off.
2. **Ask it things and read the trace.** Use the web app. Check what it looked at. Confirm it cannot open a support case.
3. **Turn on the weekly review.** Deploy `ops-agent-review.yaml` with `TriggerStatus=Inactive` first, run the custom agent by hand once, and only then set it to Active. Watch the consumption metrics for a few weeks.
4. **FinOps agent, org wide.** Create it in the management account or, better, in a delegated administrator account, so the broad access stays out of the management account. Start without Jira and Slack. Add them later if the answers are good.
5. **Well-Architected agent.** Only where Business Support+ already exists. Follow AWS's guided organization setup.
6. **More accounts.** Add accounts one at a time, with StackSets once you trust the role.

## Rolling back

Delete the association stack for an account to stop the agent watching it. Delete the role stack in that account to remove its access completely. Deleting the agent space stack removes everything the DevOps agent holds. The FinOps agent is deleted from its page in the console, and its two roles go with it.

## What the scanner does in prod

The scanner is read-only, and it is safe to run in a prod account: it uses `SecurityAudit` and `ViewOnlyAccess`, cannot read S3 objects, and writes only to its own bucket. But it is a single-account tool. For now you would deploy one copy per account. A version that assumes a role in each account and groups findings by account is the next thing I would build.

## What I have not done

- Run any of this in a prod account.
- Seen more than one weekly review. The first cost about $0.53 at list price, in a small account.
- Tested the cross-account templates beyond CloudFormation's own validation.
- Gotten any security review.
