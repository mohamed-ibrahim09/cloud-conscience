terraform {
  required_version = ">= 1.5"
  required_providers {
    aws     = { source = "hashicorp/aws", version = ">= 5.0" }
    archive = { source = "hashicorp/archive", version = ">= 2.4" }
  }
}

provider "aws" {
  region = var.home_region
  default_tags {
    tags = { Project = var.name, ManagedBy = "terraform", Owner = var.owner_tag }
  }
}

data "aws_caller_identity" "me" {}

locals {
  account_id = data.aws_caller_identity.me.account_id
}

# where the reports go
resource "aws_s3_bucket" "reports" {
  bucket = "${var.name}-reports-${local.account_id}"
}

resource "aws_s3_bucket_public_access_block" "reports" {
  bucket                  = aws_s3_bucket.reports.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "reports" {
  bucket = aws_s3_bucket.reports.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "reports" {
  bucket = aws_s3_bucket.reports.id
  rule {
    id     = "expire-old-reports"
    status = "Enabled"
    filter {}
    expiration { days = var.report_retention_days }
  }
}

# email
resource "aws_sns_topic" "report" {
  name = "${var.name}-report"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.report.arn
  protocol  = "email"
  endpoint  = var.alert_email # recipient must click the confirmation link
}

# the role. read-only on purpose
data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "agent" {
  name               = "${var.name}-agent"
  assume_role_policy = data.aws_iam_policy_document.assume.json
}

# these two only read config. no s3 object reads, no changes.
resource "aws_iam_role_policy_attachment" "security_audit" {
  role       = aws_iam_role.agent.name
  policy_arn = "arn:aws:iam::aws:policy/SecurityAudit"
}

resource "aws_iam_role_policy_attachment" "view_only" {
  role       = aws_iam_role.agent.name
  policy_arn = "arn:aws:iam::aws:policy/job-function/ViewOnlyAccess"
}

data "aws_iam_policy_document" "extra" {
  statement {
    sid       = "CostAndBudgetsRead"
    actions   = ["ce:GetCostAndUsage", "budgets:ViewBudget", "quicksight:DescribeAccountSubscription", "quicksight:ListUsers",
                 "resiliencehub:ListApps", "workspaces:DescribeWorkspaces", "appstream:DescribeFleets",
                 "s3:GetAccountPublicAccessBlock", "iam:GenerateCredentialReport", "iam:GetCredentialReport"]
    resources = ["*"]
  }
  statement {
    sid       = "WriteReports"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.reports.arn}/reports/*", "${aws_s3_bucket.reports.arn}/latest/*", "${aws_s3_bucket.reports.arn}/agents/*"]
  }
  statement {
    sid       = "ReadPreviousRun"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.reports.arn}/latest/*", "${aws_s3_bucket.reports.arn}/agents/*"]
  }
  statement {
    sid       = "ReadAgentReviews"
    actions   = ["aidevops:ListBacklogTasks", "aidevops:ListJournalRecords"]
    resources = ["arn:aws:aidevops:${var.home_region}:${local.account_id}:agentspace/*"]
  }
  statement {
    sid       = "SendTheEmail"
    actions   = ["ses:SendEmail"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "ses:FromAddress"
      values   = [var.mail_from != "" ? var.mail_from : "not-set@example.com"]
    }
  }
  statement {
    sid       = "PublishReport"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.report.arn]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.agent.arn}:*"]
  }
  statement {
    sid     = "InvokeOneSmallModel"
    actions = ["bedrock:InvokeModel"]
    resources = [
      "arn:aws:bedrock:*::foundation-model/${var.foundation_model_id}",
      "arn:aws:bedrock:${var.home_region}:${local.account_id}:inference-profile/${var.model_id}",
    ]
  }
}

resource "aws_iam_role_policy" "extra" {
  name   = "extra"
  role   = aws_iam_role.agent.id
  policy = data.aws_iam_policy_document.extra.json
}

# the lambda itself
data "archive_file" "code" {
  type        = "zip"
  source_dir  = "${path.module}/../../src"
  output_path = "${path.module}/../../dist/${var.name}.zip"
  excludes    = ["**/__pycache__/**"]
}

resource "aws_cloudwatch_log_group" "agent" {
  name              = "/aws/lambda/${var.name}"
  retention_in_days = 14 # yes, it follows its own advice
}

resource "aws_lambda_function" "agent" {
  function_name                  = var.name
  role                           = aws_iam_role.agent.arn
  runtime                        = "python3.12"
  handler                        = "cloud_conscience.handler.lambda_handler"
  filename                       = data.archive_file.code.output_path
  source_code_hash               = data.archive_file.code.output_base64sha256
  timeout                        = 300
  memory_size                    = 512
  reserved_concurrent_executions = 1 # cannot fan out and run up a bill

  environment {
    variables = {
      REGIONS        = join(",", var.regions)
      HOME_REGION    = var.home_region
      REPORT_BUCKET  = aws_s3_bucket.reports.bucket
      SNS_TOPIC_ARN  = aws_sns_topic.report.arn
      MODEL_ID       = var.model_id
      ENABLE_LLM     = tostring(var.enable_llm)
      MAX_LLM_TOKENS = "4000"
      MAIL_FROM      = var.mail_from
      MAIL_TO        = var.mail_from != "" ? var.alert_email : ""
      MAIL_REGION    = var.mail_region
      AGENT_SPACE_ID = var.agent_space_id
      ENABLED        = "true" # kill switch: set to "false" to make runs no-ops
    }
  }
  depends_on = [aws_cloudwatch_log_group.agent]
}

# weekly schedule. schedule_enabled = false turns it off
resource "aws_cloudwatch_event_rule" "weekly" {
  name                = "${var.name}-weekly"
  schedule_expression = var.schedule
  state               = var.schedule_enabled ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "weekly" {
  rule      = aws_cloudwatch_event_rule.weekly.name
  target_id = "agent"
  arn       = aws_lambda_function.agent.arn
}

resource "aws_lambda_permission" "events" {
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.agent.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.weekly.arn
}

# budget alarm for this project's own spend
resource "aws_budgets_budget" "self" {
  name         = "${var.name}-self-cost"
  budget_type  = "COST"
  limit_amount = tostring(var.self_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = [format("user:Project$%s", var.name)] # needs the Project tag activated for cost allocation
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }
}
