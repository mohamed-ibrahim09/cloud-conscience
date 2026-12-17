output "report_bucket" {
  value = aws_s3_bucket.reports.bucket
}

output "lambda_name" {
  value = aws_lambda_function.agent.function_name
}

output "run_now" {
  value = "aws lambda invoke --function-name ${aws_lambda_function.agent.function_name} --payload '{\"dry_run\":false}' --cli-binary-format raw-in-base64-out out.json"
}
