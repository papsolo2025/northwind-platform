# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `forecast_spend` (Lab 5, part a): projected spend for 1 to 12 months as a range, driver-based (orders x cost per 1,000 orders). Low end: cost per order held at the latest month. High end: current trends continue. The gap is what the rising unit cost adds if nothing changes. Beyond 3 months, or with less than 3 months of history, it's flagged indicative only. Projections are returned under `derived`, apart from the query results, and the assistant is told to give the range and assumptions, never a single certain number.
- `finops/tests/test_forecast.py`: 12 tests (77 in total).
- `budget_vs_actual` (Lab 5, part b): each team's spend for a month against its monthly budget in `finops/budgets.yaml`, with variance, percent of budget and status (over, at risk at 90% or more, on track). Untagged spend is reported as unbudgeted, and teams that spend without a budget are listed. Northwind's November: checkout and payments over budget; 56% of spend has no owner, so no budget covers it.
- `plan_budget` (Lab 5, part b): a driver-based budget for 1 to 12 months, expected orders x cost per 1,000 orders. Order growth defaults to the historical rate and cost per order to the latest month; either can be set, for example a target of $500 per 1,000 orders. The comparison line uses the same orders with cost per order still rising, so the saving reflects efficiency only.
- `evaluate_investment` (Lab 5, part c): NPV, IRR, payback (plain and discounted) and ROI for a saving. Name a finding (`savings_plan`, `schedule`, `nat_endpoint`) and the monthly saving comes from the data, or give any monthly saving. Upfront cost, running cost, horizon (1 to 60 months) and the yearly discount rate (default 8%) are inputs, and the assistant is told to ask for costs rather than invent them. Edge cases say what they mean: no upfront cost gives no IRR; an IRR over 1,000% points to payback instead; a Savings Plan's commitment risk is stated. `finops/tests/test_business_case.py`: 19 tests (114 in total).
- `finops/budgets.yaml`: modelled monthly budgets for the eight teams. New query `spend_by_team`. `finops/tests/test_budget.py`: 18 tests (95 in total).

- `commitment_decision` (Lab 5, part c+): a decision tree for a Compute Savings Plan. Four options (no commitment; 1 year at 75% or 100% of the compute floor; 3 years at 75%) against usage scenarios (default: grows 20%, stays the same, falls 30%, with probabilities per year; a fall is likelier over three years). Each option gets its expected monetary value, worst case and break-even usage drop. The recommendation is the best EMV whose worst case is within `max_monthly_loss`. The floor comes from the data; the discounts (26% for 1 year, 40% for 3 years) and scenarios are stated assumptions. `finops/assistant/decision.py`, `finops/tests/test_decision.py`: 15 tests.
- `year_end_outlook` (Lab 5, part c+): budget at completion, estimate at completion (actual so far plus the average month for the months left), variance at completion and TCPI for each team over a budget period of up to 12 months, with untagged spend projected separately as unbudgeted.
- `cost_pareto` (Lab 5, part c+): the services or accounts behind 80% of the latest month's cost, with new queries `pareto_by_service` and `pareto_by_account`.
- `plan_budget` gains `reserve_pct` (default 5%, 0 to 20%), shown as its own line; `evaluate_investment` gains the benefit-cost ratio. `finops/tests/test_outlook.py`: 8 tests (137 in total).
- `commitment_utilization` (Lab 5, part d): every Reserved Instance, Savings Plan and Azure Reservation in the latest month, with utilization, unused cost, net saving (on-demand equivalent minus everything paid) and days to expiry, plus coverage by compute and database family. Under 80% used or ending within 90 days gets an action. Measured from the bill; terms come from the new commitment register, `finops/commitments.yaml` (modelled). New queries `commitment_utilization` and `coverage_by_family`.
- The generated bill is enriched (Lab 5, part d), with every row split so its parts add up to exactly its cost: compute and database families in the usage type (`BoxUsage:m7g`, `InstanceUsage:db.r6g`), two RDS Reserved Instances and an Azure VM reservation, a `product` tag, and Amazon Bedrock lines by model. Invoice totals, team spend, tag coverage and every finding are unchanged. The curated table gains a `product` column. `finops/tests/test_commitments.py`: 10 tests (147 in total).
- `anomaly_alerts` (Lab 5, part e): a control chart per account and service (new query `control_chart`: 3 standard deviations and $300 above the average of up to 20 earlier days of the same type, weekdays against weekdays, at least 8 days of history). Flagged days become incidents: consecutive days merged, known events suppressed (every rule has an end date), routed to the account's main owner tag (new query `account_owner`) or to FinOps triage, high severity from $1,000, and checked against order growth. A monthly driver check flags cost per 1,000 orders rising more than 2%; team-level driver checks stay off below 80% tag coverage. `datadog=true` adds Datadog Events API payloads, returned and never sent. Rules in `finops/anomaly_rules.yaml`. Northwind: one incident (checkout-prod EC2, Nov 18 to 19, $1,208, to checkout) and the driver alert (+2.9% against orders +1.5%). `finops/tests/test_anomaly.py`: 9 tests (156 in total).
- `forecast_spend` gains `by` ("team" or "product"): the same driver-based projection for each team or product, sharing the company's orders, with untagged spend as its own line and the tag coverage stated. A group whose cost per order is falling still gets its range as low to high; a group with under two months of history is listed, not guessed. New query `spend_by_product`. `finops/tests/test_forecast_by.py`: 6 tests (162 in total).
- `ai_spend` (FinOps for AI): Amazon Bedrock spend in the latest month by model and team, month-on-month growth, share of the cloud bill, cost per 1,000 orders, estimated tokens, and the saving from moving routine large-model traffic to the small model (`routine_share_pct`, default 30%). Prices and the routine share are modelled, in the new `finops/ai_models.yaml`. New query `ai_spend`. `finops/tests/test_ai_spend.py`: 5 tests (167 in total).
- `cost_review`: the monthly cost review for leadership on one page, drawn from the other tools: spend against orders, budgets and the year-end outlook, ownership, the biggest driver, incidents, unused commitments and renewals, AI spend, and the top actions by monthly value with their owners (savings stated as estimates whose delivery costs aren't known yet). Every figure traces to a query in `results`, each listed once. README: the assistant section no longer says eight tools. `finops/tests/test_cost_review.py`: 4 tests (171 in total).
- Scheduled FinOps routines (Lab 11, part 1): `.github/workflows/finops-routines.yml` runs a daily anomaly check (an issue only when there is an incident, labelled with the owning team), a weekly budget and forecast report (Mondays) and the monthly leadership review with commitments and the year-end outlook (the 2nd), or any of them by hand. `finops/routines/run.py` calls the tested tools directly, without the AI; runs the quality gate first and, if it fails, reports no figures and exits 2; writes the report to the job summary; and opens a GitHub issue, skipping a duplicate on re-run. Permissions: contents read, issues write. Part 1 runs on generated data. `finops/tests/test_routines.py`: 9 tests (180 in total).
- Slack and Jira for the routines (Lab 11, part 1b): `finops/routines/notify.py` posts a short message to #finops through an incoming webhook and creates Jira tickets in the project named by `JIRA_PROJECT_KEY` through the REST API: one per incident (labels for the team and severity; due in 2 working days for high, 5 for medium), one for the monthly review listing its actions, and one due the next working day when the data fails its checks. It searches for an open ticket with the same summary first, so a re-run never duplicates, and retries without a due date if the project has no such field. `--notify github,slack,jira` picks destinations; one without its settings is skipped, and a failed one fails the run after the others. Secrets `SLACK_WEBHOOK_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`; variables `JIRA_BASE_URL`, `JIRA_PROJECT_KEY`. `finops/tests/test_notify.py`: 8 tests (188 in total).
- Routines read Athena (Lab 11, part 2): `bootstrap/github_routines.tf` adds `northwind-github-routines`, a role trusted only by this repository's main branch that can run queries in the `finops` workgroup, read the catalog, the curated bill, the lookups and the control totals, write Athena's own results and use the FinOps data key only through S3; no `ReadOnlyAccess` and no wildcard actions. New output `github_routines_role_arn`. `finops/common/aws_session.py` swaps GitHub's OIDC token for the role's 30-minute credentials with two HTTPS calls (no third-party action), masks the role and account ID in the log, and reads the control totals from the raw bucket (`--control aws`). The workflow gains `id-token: write`, a `source` input (local or athena) and the variable `ROUTINES_SOURCE` for scheduled runs; local stays the default. `AthenaRunner` takes a session and raises `AthenaUnavailable` for any AWS failure; the routine then reports that it could not reach the data, with no figures and the account ID removed, and exits 2. `finops/tests/test_routines_athena.py`: 10 tests (198 in total).
- Cost control plane (Lab 11, part 3). Budgets: in Athena mode the daily routine reads this account's AWS budgets (`finops/routines/aws_budget.py`) and raises a Jira ticket when actual spend reaches a limit (high, 2 working days) or the forecast does (medium, 5), one per budget per month, with a Slack line; within budget it adds one line to the report; if the budgets can't be read it says so and carries on. The routines role gains `budgets:ViewBudget` only. Cloud Custodian: `.github/workflows/custodian.yml` runs a dry run every Monday at 7:15 am Pacific through OIDC as `northwind-github-finops`; five policies (`finops/custodian/policies.yml`: unattached EBS, unassociated Elastic IPs, log groups without retention, ECR without a lifecycle policy, instances without cost tags) each match only environment=dev and name a fix the role may make there, never a delete; `finops/custodian/summarise.py` writes the job summary and one issue a week (label `finops-custodian`) with a monthly cost estimate at list price, skipping a quiet week and a duplicate. Custodian installs from `finops/custodian/requirements.txt`, every package pinned and hash-checked; CI validates the policies on every pull request (job `custodian (validate)`). `finops/common/aws_session.py` can write GitHub's OIDC token to a file for tools that sign in themselves. `finops/tests/test_custodian_budget.py`: 9 tests (208 in total).
- GitOps on Kubernetes (Lab 6): `platform/k3d/cluster.yaml` and `platform/scripts/lab6-up.sh` create a k3d cluster in the codespace and install Argo CD v3.6.7 from its published manifest, checked against its SHA-256 before it is applied, then apply one root application (`gitops/argocd/root-app.yaml`) that syncs `gitops/apps` on main with prune and self-heal. The `northwind` AppProject allows only this repository, only `team-*` namespaces and no cluster-wide objects but namespaces. The checkout team's Orders API (`gitops/orders-api`): a standard-library Python service shipped as a ConfigMap, two replicas, requests and limits, probes, not root, no privilege escalation, no capabilities, a read-only file system, the CI image pinned by digest, an ingress at orders.localhost; the namespace and pods carry `team` and `cost_center`. CI gains `kubernetes (kubeconform)`: every app rendered with kustomize and checked against the Kubernetes schemas, the Argo CD objects against their CRD schemas, kubeconform pinned and checksum-verified. Trivy finds nothing in the new manifests. `finops/tests/test_gitops.py`: 5 tests (213 in total).

### Fixed

- Orders API shutdown (found by the Lab 6 self-heal test, ticket NW-82): scaled-down pods stayed Terminating for about 30 seconds and ended in Error. In a container the app is process 1, and Linux ignores a signal that process 1 has no handler for, so SIGTERM did nothing and Kubernetes force-killed the pod after the grace period, cutting off requests in flight. `app.py` now handles SIGTERM and SIGINT: it stops taking new requests, finishes the ones in flight and exits 0, in under a second. A test sends SIGTERM and checks the clean exit (214 in total; skipped on Windows, where SIGTERM doesn't exist).
- GitHub OIDC trust (found by the first Athena run of the routines, ticket NW-81): GitHub's token subject now carries the owner's and the repository's numeric IDs (`repo:OWNER@ID/REPO@ID:ref:refs/heads/main`), so the trust rule, which expected `repo:OWNER/REPO:ref:refs/heads/main`, refused every GitHub role, `northwind-github-finops` included. CloudTrail showed the subject GitHub sent. The rule now matches that form, pinned to new variables `github_owner_id` and `github_repo_id` (kept in `terraform.tfvars`), and the plain form, both for main only, with `StringEquals` instead of `StringLike`. One test added (199 in total).

## [0.3.0] - 2026-12-30

Lab 4: policy as code and a cost estimate on every pull request.

### Added

- A cost estimate on every pull request that changes Terraform (Lab 4, part 2): `.github/workflows/infracost.yml` prices the base branch and the pull request with Infracost and posts the monthly difference as a comment and in the job summary. Infracost 0.10.54 is pinned and verified against its published SHA-256. Informational, not a required check.
- The estimate fails closed: `infracost diff` reports success even when a project couldn't be priced, which would show as $0, so the workflow checks every project and posts nothing if any has an error.
- An increase above $100 a month (`COST_REVIEW_THRESHOLD`) adds a `cost-review` label and a warning, so a larger change is routed to the cost owner rather than blocked. The label comes off again if a later push brings the increase back under.
- Findings from policies set in the Infracost dashboard appear as warnings, and the step fails only on a real error. The repository's own policy stays the one gate.
- `infracost.yml` (the projects to price) and `infracost-usage.yml` (usage assumptions for usage-based prices).
- Policy as code (Lab 4, part 1): `policy/terraform.rego`, Rego rules that Conftest runs on every Terraform file. They require the six cost tags on every resource through the provider's `default_tags`, keep S3 buckets inside `modules/secure-bucket`, require full public access blocking and KMS encryption, KMS key rotation, a scan limit on every Athena workgroup, and only the instance types the IAM guardrail allows.
- `policy/terraform_test.rego`: 19 unit tests, one passing and one failing case per rule, plus checks on the approved-values file.
- `policy/guardrails.yaml`: the approved values (required tags, environments, instance types) in one file, read by the policy and by the IAM guardrail. If it isn't loaded, the policy fails closed.
- `policy/README.md`: every rule, why it exists, and how to fix a failure, for engineers to read before they write Terraform.
- CI job `policy (conftest)`, the seventh required check. Conftest 0.71.0 is pinned and verified against its published SHA-256, in CI and in the dev container.

### Changed

- Every tool and image pinned (Lab 4, part 3). `post-create.sh` checks each download (k3d, Kyverno, kubeconform, OPA, Conftest, k6, Argo Rollouts) against its published SHA-256 and stops on a mismatch; k3d now installs from its release instead of a script on its main branch, and pip is pinned. The dev container features and the tools they install have exact versions, and both base images are pinned by digest (dev container and the CI test job).
- README: a "How it's tested" section listing the 65 tests by file and what each proves.
- Every bucket from `modules/secure-bucket` now gets a lifecycle rule that removes failed multipart uploads after a day. Before, only buckets with an expiry rule had it, so the curated bucket didn't, although the module README said every bucket did. Infracost's first run flagged it. A `moved` block keeps the existing rules on the raw and athena-results buckets in place.
- The IAM guardrail in `bootstrap/guardrail.tf` reads its approved instance types from `policy/guardrails.yaml` instead of the `allowed_instance_types` variable, which is removed. The list is unchanged, so the policy in AWS stays the same.
- `team` and `cost_center` tags on every resource, set through `default_tags` in both Terraform configurations, with validated `team` and `cost_center` variables (defaults `platform` and `CC-1010`).

## [0.2.0] - 2026-12-28

The AI FinOps assistant: an MCP server that answers cost questions in minutes, only from data the quality gate has checked.

### Changed

- Unexpected errors in a tool now reach the AI client as a short message, for example "AWS sign-in is missing or has expired", instead of no detail. Account numbers are masked. `data_quality` now handles errors the same way as the other tools.
- The assistant's instructions allow derived figures only from tool results, labelled as derived and shown with the working.

- Terraform pinned to 1.17.3 in the dev container and in CI, matching HCP Terraform, so every plan and check runs on the same version.
- Argo Rollouts plugin pinned to v1.11.0 in `post-create.sh`, like the other tools.
- README: unit economics stated as a goal and a feature; the AI assistant added to the features; architecture diagram drawn top to bottom, ending at the assistant.

### Added

- FinOps assistant (Lab 3, part 1): `finops/assistant/`, an MCP server built on the MCP Python SDK v2 with eight read-only tools. Each tool returns a summary, the rows, the SQL and its source file, and refuses to answer if the data quality gate fails.
- `finops/sql/07_assistant.sql`: monthly spend by cloud.
- `query_table` on the Athena and DuckDB runners, returning column names with the rows.
- 10 tests for the assistant, including a refusal when a billed total doesn't reconcile (29 in total).
- `mcp>=2.4,<3` in `requirements-dev.txt`.
- Guarded open query (Lab 3, part 2): `run_query` runs one SQL query written by the AI, after `query_guard.py` checks it is a single SELECT on the Northwind tables with no writing keywords. At most 200 rows are returned; in AWS the workgroup caps each scan at 1 GB.
- `describe_data`: tables, columns and tips in plain language, so the AI writes SQL against real column names.
- `finops/assistant/eval_questions.yaml`: 12 evaluation questions with 42 checks covering every figure in each answer, run in CI by `test_eval.py` and against Athena by `finops/scripts/run_eval.py`. Shared logic in `finops/assistant/evaluation.py`.
- 34 more tests (63 in total), including rejected queries: writes, second statements, other schemas, file reads and keywords hidden in comments.
- 2 tests for error messages: an expired sign-in, and masking account numbers (65 in total).
- README demo: Claude Desktop answering four questions against Athena, an open tool call with its SQL, and the refusal to delete a table (`docs/images/`), plus how to connect Claude Desktop.

## [0.1.0] - 2026-12-28

The first end-to-end version: Northwind's bill runs through the platform in AWS, is checked against the invoice, and produces the same findings as the tested local version.

### Added

- Northwind's bill loaded into the raw S3 bucket, and the curated Parquet table built in Athena, partitioned by month (Lab 2, part 2).
- `finops/scripts/run_athena_sql.py`: runs a SQL file in Athena, filling in bucket names from Terraform outputs, with a `--rebuild` option for CREATE TABLE AS SELECT tables.
- `finops/scripts/run_report.py`: runs every finding query in Athena and DuckDB, compares them value by value, and writes `docs/results/v0.1.0.md`.
- Shared helpers for Terraform outputs, SQL files and result comparison, with 5 tests (19 in total).
- Data quality gate passing in Athena: 11 of 11 checks.
- `docs/results/v0.1.0.md`: all 11 finding queries match between Athena and DuckDB.
- Standard README, secure-bucket module README, and a pull request template (#12).
- Northwind bill generator, quality gate, finding queries, anomaly check and cloud comparison, with tests enforced in CI (Lab 2, part 1).
- Secure S3 bucket module, with the existing buckets moved in and no resources destroyed (Lab 1b).
- Data platform on AWS: S3 raw, curated and query-results buckets with a customer-managed KMS key, Glue Data Catalog, and Athena workgroups with a scan limit (Lab 1).
- Development environment, AWS IAM Identity Center, HCP Terraform with OIDC, guardrail policy, budget, a protected main branch and six required checks (Lab 0).

### Changed

- `finops/scripts/load_northwind.sh` now looks up the raw bucket from Terraform outputs instead of needing it set by hand.

[0.1.0]: https://github.com/papsolo2025/northwind-platform/releases/tag/v0.1.0
