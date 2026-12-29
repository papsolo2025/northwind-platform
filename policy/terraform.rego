# Policy as code for Northwind's Terraform (Lab 4).
#
# Conftest reads every .tf file as HCL and runs these rules before a change can
# merge. Run with --combine, so input is a list of {path, contents}, one per file.
# A rule adds a message to `deny`; any message fails the check.
#
#   conftest test --parser hcl2 --combine --policy policy --data policy/guardrails.yaml $(git ls-files '*.tf')
#   conftest verify --policy policy --data policy/guardrails.yaml   # the unit tests
#
# Each rule maps to a goal in the README: every dollar owned (tags), and
# guardrails that stop a costly or unsafe change before it reaches AWS.
package main

# The approved values live in policy/guardrails.yaml, the one file engineers
# read and the IAM guardrail uses too. Conftest loads it with --data, so it
# arrives here as data.guardrails.
default guardrails := {}

guardrails := data.guardrails

required_tags := {t | some t in object.get(guardrails, "required_tags", [])}

allowed_environments := {e | some e in object.get(guardrails, "allowed_environments", [])}

approved_instance_types := {t | some t in object.get(guardrails, "approved_instance_types", [])}

# Fail closed: without policy/guardrails.yaml the lists above would be empty and
# the rules would pass everything. So a missing or incomplete file is itself a failure.
guardrail_lists := ["required_tags", "allowed_environments", "approved_instance_types"]

deny contains msg if {
	some name in guardrail_lists
	count(object.get(guardrails, name, [])) == 0
	msg := sprintf("policy/guardrails.yaml: %s is missing or empty. Run conftest with --data policy/guardrails.yaml.", [name])
}

# The only place an S3 bucket may be declared directly: every other bucket goes
# through this module, which blocks public access and encrypts with KMS.
golden_bucket_module := "modules/secure-bucket/"

# A value Terraform works out later (for example "${var.owner}") can't be
# checked here; only literal values are.
is_literal(v) if {
	is_string(v)
	not contains(v, "${")
}

# 1. Every dollar owned -------------------------------------------------------

deny contains msg if {
	some f in input
	some p in f.contents.provider.aws
	not p.default_tags
	msg := sprintf("%s: the aws provider has no default_tags. Add default_tags with %v so every resource's cost has an owner.", [f.path, sort(required_tags)])
}

deny contains msg if {
	some f in input
	some p in f.contents.provider.aws
	some dt in p.default_tags
	present := {k | some k, _ in object.get(dt, "tags", {})}
	missing := required_tags - present
	count(missing) > 0
	msg := sprintf("%s: default_tags is missing %v. These tags map every cost to a team and a budget (see policy/guardrails.yaml).", [f.path, sort(missing)])
}

deny contains msg if {
	some f in input
	some p in f.contents.provider.aws
	some dt in p.default_tags
	env := dt.tags.environment
	is_literal(env)
	not allowed_environments[env]
	msg := sprintf("%s: environment tag is %q; use one of %v so reports group costs the same way.", [f.path, env, sort(allowed_environments)])
}

# 2. Storage guardrails ------------------------------------------------------

deny contains msg if {
	some f in input
	some name, _ in f.contents.resource.aws_s3_bucket
	not contains(f.path, golden_bucket_module)
	msg := sprintf("%s: aws_s3_bucket.%s is declared directly. Use modules/secure-bucket, which blocks public access and encrypts with KMS.", [f.path, name])
}

public_access_flags := ["block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"]

deny contains msg if {
	some f in input
	some name, blocks in f.contents.resource.aws_s3_bucket_public_access_block
	some b in blocks
	some flag in public_access_flags
	object.get(b, flag, false) != true
	msg := sprintf("%s: aws_s3_bucket_public_access_block.%s must set %s = true.", [f.path, name, flag])
}

deny contains msg if {
	some f in input
	some name, blocks in f.contents.resource.aws_s3_bucket_server_side_encryption_configuration
	some b in blocks
	some r in b.rule
	some d in r.apply_server_side_encryption_by_default
	d.sse_algorithm != "aws:kms"
	msg := sprintf("%s: aws_s3_bucket_server_side_encryption_configuration.%s uses %q; use \"aws:kms\" with a customer-managed key.", [f.path, name, d.sse_algorithm])
}

deny contains msg if {
	some f in input
	some name, keys in f.contents.resource.aws_kms_key
	some k in keys
	object.get(k, "enable_key_rotation", false) != true
	msg := sprintf("%s: aws_kms_key.%s must set enable_key_rotation = true.", [f.path, name])
}

# 3. Cost guardrails ---------------------------------------------------------

# Every Athena workgroup caps how much one query may scan, so a single bad
# query can't run up the bill.
has_scan_cap(wg) if {
	some c in wg.configuration
	c.bytes_scanned_cutoff_per_query
}

deny contains msg if {
	some f in input
	some name, groups in f.contents.resource.aws_athena_workgroup
	some wg in groups
	not has_scan_cap(wg)
	msg := sprintf("%s: aws_athena_workgroup.%s has no bytes_scanned_cutoff_per_query. Set a per-query scan limit (cost guardrail).", [f.path, name])
}

instance_resources := {"aws_instance", "aws_launch_template"}

deny contains msg if {
	some f in input
	some type in instance_resources
	some name, items in f.contents.resource[type]
	some r in items
	t := r.instance_type
	is_literal(t)
	not approved_instance_types[t]
	msg := sprintf("%s: %s.%s uses %s, which isn't an approved instance type. Approved: %v (policy/guardrails.yaml).", [f.path, type, name, t, sort(approved_instance_types)])
}
