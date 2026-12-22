# Runbook

## Deploy

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # put your email in, it is git-ignored
terraform init
terraform plan
terraform apply
```

Then open the AWS SNS email and click Confirm. Nothing gets delivered until you do.

If you want the budget alarm to see the project's own spend, turn on the `Project` cost allocation tag in Billing.

## Already built the stack some other way?

Then do this first so Terraform adopts it and does not clash:

```bash
python scripts/gen_imports.py <your 12 digit account id>   # writes infra/terraform/imports.tf, git-ignored
cd infra/terraform
terraform init
terraform plan
terraform apply
```

Needs Terraform 1.5 or newer. Read the plan. It should say some number to import and then small in-place changes (tags, where the Lambda code comes from). If it says it will destroy anything, stop and check that `var.name` and the region match what already exists.

The SNS email subscription is not imported because a pending one has no ARN to import. Terraform makes a new one, you confirm it, and you delete the old duplicate by hand. After a good apply you can delete `imports.tf`.

## Run it now

```bash
aws lambda invoke --function-name cloud-conscience \
  --payload '{"return_report": false}' --cli-binary-format raw-in-base64-out out.json
cat out.json
```

`dry_run: true` writes and sends nothing. `return_report: true` puts the markdown in the response.

## Where the reports are

Bucket `cloud-conscience-reports-<account id>`. `latest/` is always the newest run. `reports/<date>/` keeps history for 90 days. Each has `report.md` and `findings.json`.

## Turning it off

- stop alarms from starting investigations: disable the rule in the `cloud-conscience-ops-alarms` stack, or set `MaxPerMonth=0`
- pause the weekly agent review: set `TriggerStatus=Inactive` on `cloud-conscience-ops-review`
- stop the schedule: `terraform apply -var schedule_enabled=false`, or disable the `cloud-conscience-weekly` rule
- make runs do nothing: set `ENABLED=false` on the function
- skip only the model: `ENABLE_LLM=false`
- remove everything: `terraform destroy` (empty the bucket first)

## When something looks off

- Summary says "template (unavailable: AccessDenied ... Marketplace ...)": Haiku 5.5 needs a Marketplace subscription on the account. Get someone with `aws-marketplace:Subscribe` to enable it, or set `model_id` to something that does not need one, like `us.amazon.nova-lite-v1:0`.
- "no text block" or a cut-off summary: raise `MAX_LLM_TOKENS`. Haiku spends tokens thinking.
- A check shows up under "could not run": missing permission, or the service does not exist in that region. The rest of the report is still fine.
- No email: you probably did not confirm the SNS subscription. Check spam.
- Too noisy: cut `regions`, or change `severity_for_cost` in `models.py`.

## Adding or changing a check

Write a function with `@check(id, lens, pillar)` in `src/cloud_conscience/checks/`. Put any real logic in a plain function and test it. Run the tests, apply, and if it needs a new API permission add it to the inline policy in `infra/terraform/main.tf`.

## Sharing a report

```python
from cloud_conscience.sanitize import redact
print(redact(open("report.md").read(), names=["some-team-name"]))
```

It handles account ids, resource ids, emails and IPs. It does not catch every internal name, so read the result yourself, and do not publish security findings.
