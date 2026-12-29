# Unit tests for terraform.rego: one passing case, then one failing case per rule,
# so a rule that silently stops working fails the build.
#   conftest verify --policy policy
package main

# A provider block that meets every tag rule.
good_tags := {
	"project": "northwind-platform",
	"environment": "dev",
	"owner": "${var.owner}",
	"team": "${var.team}",
	"cost_center": "${var.cost_center}",
	"managed_by": "terraform",
}

file(path, contents) := [{"path": path, "contents": contents}]

provider_with(tags) := {"provider": {"aws": [{"region": "us-west-2", "default_tags": [{"tags": tags}]}]}}

resource(type, name, body) := {"resource": {type: {name: [body]}}}

# 1. Tags ---------------------------------------------------------------------

test_tagged_provider_passes if {
	count(deny) == 0 with input as file("finops/terraform/versions.tf", provider_with(good_tags))
}

test_provider_without_default_tags_fails if {
	some msg in deny with input as file("x/versions.tf", {"provider": {"aws": [{"region": "us-west-2"}]}})
	contains(msg, "has no default_tags")
}

test_missing_team_and_cost_center_fails if {
	tags := object.remove(good_tags, ["team", "cost_center"])
	some msg in deny with input as file("x/versions.tf", provider_with(tags))
	contains(msg, `["cost_center", "team"]`)
}

test_unknown_environment_fails if {
	tags := object.union(good_tags, {"environment": "testing"})
	some msg in deny with input as file("x/versions.tf", provider_with(tags))
	contains(msg, `environment tag is "testing"`)
}

test_environment_from_variable_is_not_checked if {
	tags := object.union(good_tags, {"environment": "${var.environment}"})
	count(deny) == 0 with input as file("x/versions.tf", provider_with(tags))
}

test_missing_guardrails_file_fails_closed if {
	some msg in deny with input as file("x/versions.tf", provider_with(good_tags)) with data.guardrails as {}
	contains(msg, "approved_instance_types is missing or empty")
}

test_real_guardrails_file_has_every_list if {
	count(data.guardrails.required_tags) == 6
	count(data.guardrails.allowed_environments) > 0
	count(data.guardrails.approved_instance_types) > 0
}

# 2. Storage ------------------------------------------------------------------

test_bucket_inside_module_passes if {
	count(deny) == 0 with input as file("modules/secure-bucket/main.tf", resource("aws_s3_bucket", "this", {"bucket": "${var.name}"}))
}

test_bucket_outside_module_fails if {
	some msg in deny with input as file("finops/terraform/main.tf", resource("aws_s3_bucket", "logs", {"bucket": "my-logs"}))
	contains(msg, "aws_s3_bucket.logs is declared directly")
}

all_public_blocked := {
	"block_public_acls": true,
	"block_public_policy": true,
	"ignore_public_acls": true,
	"restrict_public_buckets": true,
}

test_public_access_fully_blocked_passes if {
	count(deny) == 0 with input as file("m/main.tf", resource("aws_s3_bucket_public_access_block", "this", all_public_blocked))
}

test_public_access_partly_open_fails if {
	body := object.union(all_public_blocked, {"restrict_public_buckets": false})
	some msg in deny with input as file("m/main.tf", resource("aws_s3_bucket_public_access_block", "this", body))
	contains(msg, "restrict_public_buckets = true")
}

sse(algorithm) := {"rule": [{"apply_server_side_encryption_by_default": [{"sse_algorithm": algorithm}]}]}

test_kms_encryption_passes if {
	count(deny) == 0 with input as file("m/main.tf", resource("aws_s3_bucket_server_side_encryption_configuration", "this", sse("aws:kms")))
}

test_s3_managed_encryption_fails if {
	some msg in deny with input as file("m/main.tf", resource("aws_s3_bucket_server_side_encryption_configuration", "this", sse("AES256")))
	contains(msg, `uses "AES256"`)
}

test_kms_rotation_on_passes if {
	count(deny) == 0 with input as file("f/main.tf", resource("aws_kms_key", "data", {"enable_key_rotation": true}))
}

test_kms_rotation_missing_fails if {
	some msg in deny with input as file("f/main.tf", resource("aws_kms_key", "data", {"description": "no rotation"}))
	contains(msg, "aws_kms_key.data must set enable_key_rotation = true")
}

# 3. Cost ---------------------------------------------------------------------

test_workgroup_with_scan_cap_passes if {
	body := {"name": "finops", "configuration": [{"bytes_scanned_cutoff_per_query": "${var.athena_scan_limit_mb * 1024 * 1024}"}]}
	count(deny) == 0 with input as file("f/main.tf", resource("aws_athena_workgroup", "finops", body))
}

test_workgroup_without_scan_cap_fails if {
	body := {"name": "adhoc", "configuration": [{"enforce_workgroup_configuration": true}]}
	some msg in deny with input as file("f/main.tf", resource("aws_athena_workgroup", "adhoc", body))
	contains(msg, "aws_athena_workgroup.adhoc has no bytes_scanned_cutoff_per_query")
}

test_approved_instance_type_passes if {
	count(deny) == 0 with input as file("f/main.tf", resource("aws_instance", "web", {"instance_type": "t3.small"}))
}

test_unapproved_instance_type_fails if {
	some msg in deny with input as file("f/main.tf", resource("aws_launch_template", "batch", {"instance_type": "m5.4xlarge"}))
	contains(msg, "uses m5.4xlarge, which isn't an approved instance type")
}
