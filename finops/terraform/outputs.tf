output "raw_bucket" {
  value = aws_s3_bucket.this["raw"].bucket
}

output "curated_bucket" {
  value = aws_s3_bucket.this["curated"].bucket
}

output "athena_results_bucket" {
  value = aws_s3_bucket.this["athena_results"].bucket
}

output "athena_workgroup" {
  value = aws_athena_workgroup.finops.name
}

output "glue_database" {
  value = aws_glue_catalog_database.finops.name
}


output "athena_etl_workgroup" {
  value = aws_athena_workgroup.finops_etl.name
}