output "id" {
  description = "Bucket ID (same as its name)."
  value       = aws_s3_bucket.this.id
}

output "arn" {
  description = "Bucket ARN, for IAM policies."
  value       = aws_s3_bucket.this.arn
}

output "bucket" {
  description = "Bucket name."
  value       = aws_s3_bucket.this.bucket
}
