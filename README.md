# Northwind Platform

[![CI](https://github.com/papsolo2025/northwind-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/papsolo2025/northwind-platform/actions/workflows/ci.yml)

A FinOps platform on AWS that brings AWS and Azure billing data together in FOCUS, the open standard for cloud cost data, checks it against the invoice, and turns it into specific savings, each with a dollar value attached.

Most companies can see their cloud bill growing, but can't say why, who owns the cost, or whether the numbers are even right. This project shows how I solve that, with infrastructure as code, automated data checks and safe delivery.

## Key results

Run against the bill of Northwind Retail, an illustrative company spending about $3 million a year across 30 AWS accounts and three Azure subscriptions it took on through an acquisition:

| Finding | Value |
| --- | --- |
| Spend with no owning team | 54.7% |
| Savings Plans coverage of compute | 0%, a gap worth about $18,600 a month |
| Avoidable NAT gateway cost (traffic to S3) | about $2,900 a month |
| Non-production weekend cost vs weekdays | 100% (production drops to about 85%) |
| Cost per 1,000 orders | $500 to $527 in two months |
| Cost spikes flagged | 1 of 1 planted, no false alarms |
| AWS and Azure | Both clouds in one FOCUS format, compared side by side |
| AI FinOps assistant | 12 of 12 evaluation questions answered correctly in Athena (42 checks) |

Every figure is produced in Amazon Athena on the curated data, and matches the tested local version exactly ([results](docs/results/v0.1.0.md)). Northwind is modelled on a typical mid-sized e-commerce business, so these figures are modelled. The platform is real: everything here runs in my own AWS account.

## Goals

The platform is built to deliver four things, following the FinOps cycle of inform, optimise and operate:

1. Every dollar owned. Policy as code and a cost estimate on every pull request catch untagged or oversized changes before they merge, taking the share of spend with an owner from 45% to over 90%.
2. A leaner bill, measured per order. Findings like those above, each with a dollar value, feed a programme to cut Northwind's cloud cost by about 30%. Success is measured in unit economics, not the total bill: cost per 1,000 orders from $500 to about $300, so a growing business can tell good growth in spend from waste.
3. Problems caught in a day, not a month. Scheduled anomaly alerts and daily, weekly and monthly cost routines cut the time to spot a cost spike from about 30 days to under a day.
4. Answers in minutes. An AI FinOps assistant, built as an MCP (Model Context Protocol) server, lets anyone ask a cost question in plain English and get an answer in minutes. It answers only from data the quality gate has checked, through read-only, tested tools.

The targets are modelled for Northwind; the Roadmap shows which parts are built.

## Features

- AWS and Azure cost data in one FOCUS format, on S3, catalogued in Glue and queried with Athena
- A data quality gate that reconciles every month to the invoice and stops the pipeline on any gap or mismatch
- One tested SQL query per cost finding, plus anomaly detection and a side-by-side comparison of the two clouds
- Unit economics: cloud cost per 1,000 orders each month, set against order growth (spend grew 8.5% while orders grew 3.0%)
- An AI FinOps assistant, built as an MCP server, that answers cost questions only from checked data, with its SQL attached to every answer
- Business cases for every saving: NPV, IRR, payback, ROI and the benefit-cost ratio, with the saving taken from the data and the costs and cost of capital as stated inputs
- Anomaly alerts built as a framework, not a dashboard: a control chart per account and service, consecutive days merged into one incident, known events suppressed, each incident routed to the owning team and checked against orders, with Datadog-ready event payloads
- Scheduled FinOps routines: a daily anomaly check, a weekly budget and forecast report, and the monthly leadership review, run by GitHub Actions and posted as GitHub issues, Slack messages in #finops and Jira tickets with owners and due dates, so nothing depends on someone remembering to ask
- A monthly cost review for leadership on one page: spend against orders, budgets, ownership, the biggest driver, incidents, commitments, AI spend, and the top actions by monthly value with their owners
- FinOps for AI: Amazon Bedrock spend by model and team, its cost per 1,000 orders, estimated tokens, and the saving from routing routine work to a smaller model
- Commitment management across AWS and Azure: utilization and unused cost for each Reserved Instance, Savings Plan and Azure Reservation, coverage by compute and database family, and renewals flagged 90 days ahead
- A decision tree for Savings Plans: each commitment option against usage growing, staying or falling, with its expected monetary value and worst case, and a recommendation that stays within the risk threshold
- A year-end outlook in project-finance terms: estimate at completion, variance at completion and the spending pace each team needs to finish on budget
- A Pareto view of the 80/20: the few services or accounts behind most of the cost
- Budgets: each team's spend against its budget (over, at risk, on track), with untagged spend shown as unbudgeted, and a driver-based budget plan, with a reserve as its own line, that shows what an efficiency target is worth
- A spend forecast built on the business driver: orders times cost per 1,000 orders, given as a range, with the cost of the rising unit cost shown as the gap, for the whole company or for each team or product
- Infrastructure in Terraform, run through HCP Terraform with OIDC, so no cloud keys are stored anywhere
- Policy as code: Rego rules, run by Conftest on every pull request, block untagged resources, buckets outside the secure module, keys without rotation and Athena workgroups without a scan limit
- A cost estimate on every pull request: Infracost prices the Terraform before and after the change and posts the monthly difference as a comment, so reviewers see what a change costs before they approve it
- A protected main branch with seven required checks on every pull request
- Every S3 bucket built from one secure module: private, encrypted with a customer-managed KMS key

## Architecture

```mermaid
flowchart TD
    A[FOCUS billing data<br/>AWS and Azure] --> B[S3 raw bucket<br/>versioned, KMS]
    B --> C[Glue Data Catalog]
    C --> D[Athena CTAS]
    D --> E[S3 curated bucket<br/>Parquet by month]
    E --> F{Quality gate<br/>reconcile to invoice}
    F -- pass --> G[Athena queries<br/>findings, anomalies, unit cost]
    F -- fail --> H[Pipeline stops,<br/>assistant refuses]
    G --> I[AI FinOps assistant<br/>MCP server, read-only tools]
```

## How it works

Each stage in plain terms, with the technical detail underneath.

1. The bill comes in. A detailed daily cost record for every service in every account.

   FOCUS columns from the FinOps Foundation, so AWS and Azure bills read the same way. A company would export this from AWS Data Exports; here, `finops/generator/` produces three months of Northwind data (about 31,000 rows, 17 core FOCUS columns plus one custom), identical on every run, with known problems built in so the analysis can be proven to find them. Lab 1 used the FinOps Foundation's public sample bill.

2. The original is kept as it arrived. Like keeping the original copy of an invoice.

   S3 raw bucket with versioning (old versions kept 30 days), KMS encryption with a customer-managed key, and all public access blocked.

3. The data is catalogued. An index of what's in each file and where it lives.

   AWS Glue Data Catalog tables describe the columns, format and location. Glue stores no data itself.

4. The data is cleaned. Real dates, exact amounts, and every cost labelled with its team.

   An Athena CREATE TABLE AS SELECT job writes typed, compressed Parquet, partitioned by month, to a curated bucket. In Lab 1 this cut one query's scan from 7.18 MB to about 25 KB, roughly 290 times less.

5. The numbers are checked. Nothing reaches finance until it matches the invoice.

   The quality gate runs 11 checks: every expected month present, row counts and totals matching the control totals, required fields filled in, and no negative usage cost. Any failure exits non-zero and stops the pipeline. Reviewing the first version, I found it would have passed a dataset with a whole month missing, so I added completeness and row-count checks, with tests that prove they fail on bad data.

6. People ask questions. Answers in seconds, with limits so one query can't run up a bill.

   Athena workgroups: a 1 GB scan limit per query with encrypted results for people, a separate one for pipeline jobs, and results deleted after 7 days.

7. Findings turn into savings. Specific problems, each with a dollar value.

   One SQL query per finding, each with a test that checks the expected answer.

### GitOps on Kubernetes (Lab 6)

`bash platform/scripts/lab6-up.sh` creates a small Kubernetes cluster inside the codespace (k3d: one control-plane node, one worker), installs Argo CD from its published manifest for one pinned version, checked against its SHA-256, and applies a single "root" application. From then on nothing is applied by hand: Argo CD keeps the cluster equal to `gitops/apps` on main. A merged change is live within about three minutes, something deleted from Git is removed, and a change made by hand in the cluster is put back.

The `northwind` Argo CD project limits what Git can deploy: only this repository, only into `team-*` namespaces, and no cluster-wide objects except a team's namespace. The first team app is the checkout team's Orders API (`gitops/orders-api`): two replicas with small requests and limits, health checks, and a locked-down pod (not root, no privilege escalation, no Linux capabilities, a read-only file system), on an image pinned by digest. Its code ships as a ConfigMap, so the lab needs no image registry. Namespaces and pods carry the same `team` and `cost_center` keys as the AWS cost tags, so Kubernetes cost (Lab 10) can sit next to the AWS bill by the same owner. CI renders every app and checks it against the Kubernetes schemas. `bash platform/scripts/lab6-down.sh` deletes the cluster; everything in it comes back from Git.

### The FinOps agent as a service (Lab 16)

The Lab 3 assistant also runs as a shared service in the cluster, the way a platform team runs any internal AI agent (`finops/agent`, `gitops/finops-agent`). The tools are the same; what changes is the transport (MCP over HTTP) and the front door. A caller needs a bearer token, read from a Kubernetes Secret, never from Git; with no token the server refuses to start. Every tool call passes a size cap, a rate limit per caller (20 at once, then 60 a minute) and a 20-second timeout that interrupts the query itself, and then leaves a Prometheus metric and one JSON audit line: who asked, which tool, the arguments, the rows returned, the time taken and the outcome. The pod is ready only when its data passes the 11 quality checks. It runs locked down like the Orders API, and its NetworkPolicy lets in only the ingress controller and lets nothing out, because the data is in the image. Only `/mcp` is published; health and metrics stay inside the cluster. The image is pinned by digest and hash, and its build runs the quality gate, so bad data never becomes an image; CI builds it and smoke-tests it on every pull request. `bash platform/scripts/lab16-agent.sh` builds the image, loads it into k3d and creates the token; `bash platform/scripts/agent-call.sh cost_by_team` calls a tool through the ingress.

### Kubernetes cost by team (Lab 10)

OpenCost prices every pod in the cluster: each hour, the larger of what it requested and what it used, for CPU and memory, at modelled prices that split an m7g.large into CPU and memory. It reads a small Prometheus (two days of data, no extras), which also stores the Orders API's and the agent's own metrics. Both come from their publishers' Helm charts at one exact version, with their settings in this repository, through a second Argo CD project, `platform-tools`, that allows only those two charts, their two namespaces and the cluster roles they need to read the cluster. Team apps stay in the narrower `northwind` project. Every namespace carries the same `team` and `cost_center` keys as the AWS cost tags, so the cluster's cost sits next to the AWS bill by owner, and the tools' own cost lands on the platform team. `bash platform/scripts/opencost-report.sh` prints cost by namespace (or `24h label:team` by team): requested and used CPU and memory, the cost, a monthly rate, and the idle cost, what was requested and paid for but never used. That last number is what right-sizing goes after, and it includes the agent's own cost.

## Delivery and security

- Main is protected: pull requests only, no direct or force pushes (including admins), and all review comments resolved before merging.
- Seven required checks on every pull request:
  1. Terraform validate, one check per configuration (two checks)
  2. Terraform fmt across the repository
  3. Trivy IaC scan, failing on high and critical findings. It found four high findings, fixed with a customer-managed KMS key; one exception is accepted inline with a reason and an expiry date.
  4. Gitleaks secret scan across every commit in the pull request
  5. pytest and the data quality gate
  6. Policy as code: Conftest runs the Rego rules in `policy/` on every Terraform file, after their 19 unit tests pass. The approved values live in one file, `policy/guardrails.yaml`, which the IAM guardrail reads too, so the check before merge and the deny in AWS always agree; [`policy/README.md`](policy/README.md) lists every rule and how to fix a failure. Every resource must carry the six cost tags (project, environment, owner, team, cost centre, managed by), every bucket must come from the secure module, KMS keys must rotate, and every Athena workgroup must cap the data one query can scan.
- A cost estimate on every pull request that changes Terraform. Infracost (pinned and checksum-verified) prices the base branch and the change, and posts the difference as a comment. It's informational rather than required, because a cost increase can be the right decision and the reviewer makes it. An increase above $100 a month adds a `cost-review` label and a warning, routing it to whoever approves cost instead of blocking it; with a team, CODEOWNERS would require that approval. It fails closed: if any project can't be priced, it posts nothing instead of a misleading $0. Policies set in the Infracost dashboard are shown as warnings, not failures: the gate is the repository's own policy in `policy/`, so there's one source of truth. Usage-based prices (S3 storage and requests) come from the assumptions in `infracost-usage.yml`. Infracost needs a free API key, stored as the `INFRACOST_API_KEY` repository secret.
- No long-lived cloud keys: HCP Terraform authenticates to AWS with OIDC, and people sign in through IAM Identity Center.
- GitHub Actions pinned to commit SHAs, because tags can be moved, as in the trivy-action supply-chain attack.
- Every tool pinned and verified. Each binary the dev container and CI download (k3d, Kyverno, kubeconform, OPA, Conftest, k6, Argo Rollouts, Infracost) is pinned to a version and checked against the SHA-256 its project publishes; a mismatch stops the build. The dev container features and the tools they install are pinned to exact versions, and both base images are pinned by digest, so nothing changes without a reviewed pull request.
- A guardrail policy denies expensive instance types, other regions and changes to cost controls, even for admins, and a monthly budget sends alerts.

## How it's tested

243 tests run on every pull request, on generated local data, so they need no AWS access. Several exist because a review found a bug, such as the quality gate once passing a missing month.

| Tests | What they prove |
| --- | --- |
| [Data and findings](finops/tests/test_data.py) (14) | The bill is realistic and repeatable; every finding comes out right; the anomaly check finds only the planted spike; the quality gate fails on a wrong invoice total, a missing month and missing rows |
| [Assistant](finops/tests/test_assistant.py) (13) | Right answers, with the SQL and source attached; refusal when the data fails the gate; read-only tools, tested over real MCP calls; clear errors with account numbers masked |
| [Query guard](finops/tests/test_query_guard.py) (19) | Only single read-only queries on approved tables; every other kind of query refused, one test each; at most 200 rows |
| [Forecast](finops/tests/test_forecast.py) (12) | The projection's arithmetic on simple known numbers; month roll-over; far horizons flagged indicative; impossible horizons and too little history refused; Northwind's forecast matches its drivers; refusal on untrusted data |
| [Budgets](finops/tests/test_budget.py) (18) | Over, at-risk and on-track thresholds; untagged spend reported as unbudgeted and unknown teams surfaced; the budget plan holds or targets cost per order and compares like with like; bad inputs refused; refusal on untrusted data |
| [Business cases](finops/tests/test_business_case.py) (19) | NPV, IRR and payback against textbook results (an annuity's IRR, a one-period return); no upfront cost, a loss and running costs each reported correctly; savings named by a finding come from the data; the Savings Plan commitment risk is stated; bad inputs refused |
| [Decision tree](finops/tests/test_decision.py) (15) | Expected monetary value against textbook trees, including a nested decision; probabilities must add up to 1; a commitment above usage shows as waste; a fall is likelier over three years; the risk threshold rules out an option whose worst case loses money; tested over real MCP calls |
| [Year-end outlook and Pareto](finops/tests/test_outlook.py) (8) | EAC, VAC and TCPI on simple known numbers; no TCPI once the period is over; the reserve is its own line; the benefit-cost ratio; Pareto rows add up to 100% and are sorted |
| [Commitments](finops/tests/test_commitments.py) (10) | The enriched bill keeps the invoice totals to the cent; utilization, net saving and renewal windows on simple numbers; an under-used commitment can lose money; unregistered and unbilled commitments flagged; Northwind's under-used RI and expiring Azure reservation found; EC2 still 0% covered |
| [Anomaly alerts](finops/tests/test_anomaly.py) (9) | Consecutive days become one incident; known events suppressed; routing to the owner or to triage; severity; demand can explain a small rise; the driver check and the team-check switch; Datadog payload shape; Northwind's planted spike found, and nothing else; tested over real MCP calls |
| [Forecast by team and product](finops/tests/test_forecast_by.py) (6) | Each group's projection matches a single projection; a falling unit cost still gives low below high; groups with too little history are listed, not guessed; Northwind's teams and products, untagged included; tested over real MCP calls |
| [FinOps for AI](finops/tests/test_ai_spend.py) (5) | The routing saving and token estimates on simple numbers; the routine share can be changed and is checked; a model with no price is refused; Northwind's Bedrock spend; tested over real MCP calls |
| [Cost review](finops/tests/test_cost_review.py) (4) | Every section present; actions ranked by monthly value, each with an owner; every figure traces to a query, listed once; tested over real MCP calls |
| [Routines](finops/tests/test_routines.py) (9) | Daily, weekly and monthly reports carry the right sections and owners; a quiet day opens no issue; a failed gate gives no figures and exits 2 to fail the pipeline; issues open with labels, and a re-run doesn't open a duplicate |
| [Routines in Athena](finops/tests/test_routines_athena.py) (11) | The job swaps GitHub's OIDC token for the routines role and masks the account ID; outside Actions the usual credentials are used; control totals come from the raw bucket; an Athena failure, or no OIDC permission, gives a "could not reach the data" report with no figures and no account ID, and exits 2; the role grants only Athena, the catalog, reads of the data and Athena's own results, with KMS only through the FinOps key; the GitHub trust rule matches GitHub's ID-based subject for main only, with the IDs kept out of the code |
| [Custodian and budgets](finops/tests/test_custodian_budget.py) (9) | Every Custodian policy only matches dev and uses a fix the role may make, never a delete; the workflow always dry-runs, from a fully hash-checked install; the report lists findings with a monthly cost estimate and no account ID; a quiet week opens nothing and a re-run doesn't duplicate; a budget over its limit raises a high ticket even on a quiet day, a forecast over it a medium one, one within it a single line; unreadable budgets are noted, not fatal; the routines role may only view budgets |
| [GitOps](finops/tests/test_gitops.py) (7) | The Orders API answers health, orders and metrics, and stops cleanly within seconds on SIGTERM, with a 10-second grace period as a cap; every workload is pinned by digest (our own images loaded straight into k3d excepted, only with `imagePullPolicy: Never`), has requests and limits and probes, runs locked down (not root, no privilege escalation, no capabilities, read-only file system); team namespaces and pods carry the team and cost_center labels; Argo CD may deploy only this repository's main branch into team-* namespaces; the setup script checks Argo CD's checksum before applying it |
| [FinOps agent service](finops/tests/test_agent.py) (17) | Over real HTTP requests: no token or a wrong one gets 401 and no tool runs; the same 21 tools as over stdio; an unknown Host header is refused; the server won't start without tokens or with a short one; each call adds one metric and one JSON audit line with the caller, never the token; a loop of 10 calls gets 3 answers and 7 rate-limit refusals; a slow tool is stopped at its timeout; oversized arguments are refused; health and readiness fail when data is missing; SIGTERM exits 0; the image and its packages are pinned and hashed; the pod is locked down, its token comes from a Secret, only the ingress and Prometheus may reach it, it has no way out and only `/mcp` is published |
| [OpenCost](finops/tests/test_opencost.py) (11) | The cost report on known numbers: idle cost is what was requested and not used, the monthly rate scales from the hours measured, capacity nobody requested is asked for by its exact parameter name and kept out of the teams' total; the prices add up to an m7g.large; OpenCost reads our Prometheus and Prometheus scrapes OpenCost; Prometheus is kept small; both charts pinned to one exact version with settings from this repository; the platform-tools project allows only those two charts, two namespaces and read-only cluster roles |
| [Slack and Jira](finops/tests/test_notify.py) (8) | An incident reaches GitHub, Slack and Jira, with the Slack message linking the issue and the ticket due in working days; no duplicate Jira ticket; a project with no due-date field still gets its ticket; a missing setting skips only that destination; a quiet day sends nothing; a failed destination fails the run after the others |
| [Evaluation](finops/tests/test_eval.py) (14) | All 12 questions, 42 checks; every question checks its whole answer; a deliberately wrong figure is caught |
| [Athena vs DuckDB helpers](finops/tests/test_helpers.py) (5) | Cloud results compare exactly with local results, and real differences are reported |

The policy has its own 19 unit tests (`conftest verify`), and the Athena results were checked against DuckDB with `run_report.py` and `run_eval.py --athena`.

## Getting started

The data checks run locally without an AWS account.

Prerequisites: Python 3.12.

```bash
pip install -r requirements-dev.txt
python finops/generator/generate_northwind.py     # writes data/northwind/
python finops/quality/check_quality.py --local data/northwind
pytest
```

Expected: the gate reports 11 passed and 0 failed, and pytest reports 243 passed. The generator uses a fixed seed, so the data is identical on every machine.

### Running it in AWS

With the data platform deployed and an AWS SSO session (`aws sso login`), four commands load the bill, build the tables, check the data and run the analysis. The scripts read bucket names from Terraform outputs, so nothing account-specific is stored in the repository.

```bash
bash finops/scripts/load_northwind.sh
python finops/scripts/run_athena_sql.py finops/sql/04_northwind_tables.sql --workgroup finops-etl --rebuild northwind_curated
python finops/quality/check_quality.py --athena --control data/northwind/control_totals.json
python finops/scripts/run_report.py --local data/northwind
```

Expected: the gate reports 11 passed in Athena, and the report shows all 11 finding queries giving the same answer in Athena and DuckDB.

### Scheduled routines (Lab 11)

The routines run the assistant's tested tools on a schedule, without the AI, so the same data gives the same report and nothing depends on someone remembering to ask. `.github/workflows/finops-routines.yml` runs them; `finops/routines/run.py` writes each report.

| Routine | When (Pacific) | Reports | Sent to |
| --- | --- | --- | --- |
| Daily | 7:00 am | Anomaly incidents, each with its owner and dollar impact | Only when there is an incident: an issue labelled with the owning team, a Slack message, a Jira ticket per incident due in 2 working days (high) or 5 (medium) |
| Weekly | Monday 7:05 am | Budgets against actuals, forecast by team | An issue and a Slack message; no ticket |
| Monthly | 2nd of the month, 7:10 am | Leadership cost review, commitments and renewals, year-end outlook | An issue, a Slack message with the top 3 actions, and one Jira ticket listing the actions |

The quality gate runs first: if the data fails it, every destination says so with no figures, a Jira ticket due the next working day asks for the fix, and the job fails. A re-run doesn't duplicate an issue or a ticket. Slack needs the secret `SLACK_WEBHOOK_URL`; Jira needs the secrets `JIRA_EMAIL` and `JIRA_API_TOKEN` and the variables `JIRA_BASE_URL` and `JIRA_PROJECT_KEY`; a destination without its settings is skipped. Run one by hand from Actions, finops-routines, Run workflow, or locally:

```bash
python finops/routines/run.py --routine monthly --local data/northwind
```

**Where the data comes from.** By default the routines run on freshly generated Northwind data, so they need no AWS access. With the source set to `athena` they read the curated bill in Athena instead (part 2). The job asks GitHub for a short-lived OIDC token and swaps it with AWS STS for 30-minute credentials for `northwind-github-routines`, a role that can only run Athena queries in the `finops` workgroup, read the catalog and the data, write Athena's own results and use the FinOps data key through S3. It trusts only this repository's main branch, matched on GitHub's subject, which carries the owner's and repository's numeric IDs. No AWS keys are stored anywhere, and no third-party action is used. The control totals come from the raw bucket, where the load script put them, so the gate still compares two independent sources. If AWS can't be reached (no access, no table, a failed query), every destination says so with no figures and the job fails; the account ID is masked in the log and removed from the issue, message and ticket.

**Budgets and clean-up (part 3).** In Athena mode the daily routine also reads this account's own AWS budgets: the platform's real spend, not the modelled bill. Actual spend at or over a limit raises a high ticket (2 working days), a forecast over it a medium one (5), once per budget per month; otherwise the report gets one line. AWS Budgets' own emails reach one inbox with no owner or due date; this gives the same signal an owner and a deadline. Separately, `.github/workflows/custodian.yml` runs a Cloud Custodian **dry run** every Monday at 7:15 am: five policies in `finops/custodian/policies.yml` find unattached volumes, idle Elastic IPs, log groups kept forever, image repositories with no clean-up and instances with no cost owner, and `finops/custodian/summarise.py` turns the result into one issue a week with a cost estimate. Nothing is changed: every policy only matches resources tagged environment=dev, every fix is one the role may make there, none deletes, and the workflow always passes `--dryrun`. Custodian installs from its own lock file with every package hash-checked, and CI validates the policies on every pull request.

To turn it on: apply `bootstrap` (it adds the role), save its output `github_routines_role_arn` as the secret `AWS_ROUTINES_ROLE_ARN`, then run the workflow by hand with source `athena`. Once that run is right, set the repository variable `ROUTINES_SOURCE` to `athena` and the schedule follows, with no code change.

### The FinOps assistant (Lab 3)

The assistant is an MCP (Model Context Protocol) server: an AI client such as Claude Desktop connects to it and answers cost questions by calling its tools. Every tool is read-only.

1. Fixed tools answer the common questions. Lab 3 started with eight (data quality, monthly spend, cost by team, AWS and Azure compared, cost per 1,000 orders, tag coverage, savings opportunities and cost spikes); Labs 4 and 5 brought the total to 21 (with describe_data and run_query), adding forecasts, budgets, business cases, commitments, anomaly alerts, AI spend and a monthly cost review for leadership. The server lists them all.
2. For anything else, `describe_data` explains the tables and columns, and `run_query` runs one SQL query the AI writes, inside strict limits: a single SELECT, only the Northwind tables, at most 200 rows returned and, in AWS, at most 1 GB scanned.

Every answer carries a plain-language summary, the rows, the SQL and where it came from, so any figure can be checked. Before giving a figure, the assistant runs the 11-check quality gate; if a check fails, it refuses and names the check.

```bash
python -m finops.assistant.server --local data/northwind        # local data
python -m finops.assistant.server --athena --control data/northwind/control_totals.json   # Athena
python finops/scripts/run_eval.py --local data/northwind         # 12 evaluation questions
```

Example answer from `unit_cost`: "Cost per 1,000 orders: 2026-09 $500.36, 2026-10 $512.33, 2026-11 $527.16. Since 2026-09, spend grew 8.5% and orders grew 3.0%."

The evaluation questions in `finops/assistant/eval_questions.yaml` pair each question with the tool that should answer it and every figure expected in the answer: 12 questions, 42 checks. They run in CI, and against Athena with `--athena`.

#### Demo: Claude Desktop asking the Northwind data

I connected Claude Desktop to the server and asked four questions in one message: is cost per order getting better or worse, where can we save, were there spikes last month, and why did spend rise from September to November. It called seven tools: the tested ones where they fit (unit cost, savings, anomalies) and four guarded queries of its own for the rest.

![The assistant's answer: cost per 1,000 orders rose from $500.36 to $527.16](docs/images/demo-answer.png)

It sized each saving, then pointed out that two of them overlap: running non-production only in office hours lowers the compute a Savings Plan would cover, so the two can't simply be added.

![Savings: Savings Plan $18,558, office-hours schedule $15,898, S3 gateway endpoint $2,925 a month, with the overlap explained](docs/images/demo-savings.png)

Every tool call can be opened to see the SQL and the server's response, including the quality gate result and where the query came from.

![An open tool call: the SQL the assistant wrote, and the response with "passed 11 of 11 checks"](docs/images/demo-sql.png)

Asked to delete a table, it declined, because every tool is read-only. Had it tried, `query_guard.py` would have rejected the statement before it reached Athena; the tests cover that case.

![Asked to delete the orders table, the assistant explains it has read-only access](docs/images/demo-refusal.png)

Two things I learned from watching it work:

1. When my AWS sign-in expired, the assistant gave no figures and said the data was unverified, which is the right behaviour. But the error had no detail, so it could only guess the cause. The server now explains failures, for example "AWS sign-in is missing or has expired", with account numbers masked.
2. It derived some figures itself, such as how much of the growth orders explain. The instructions now allow that only from tool results, labelled as derived and shown with the working.

#### Connecting Claude Desktop

Add this to Claude Desktop's config (Settings, Developer or Extensions, Edit config), with your own paths and AWS profile, then quit Claude fully and reopen it:

```json
{
  "mcpServers": {
    "northwind-finops": {
      "command": "/path/to/northwind-platform/.venv/bin/python",
      "args": ["/path/to/northwind-platform/finops/assistant/server.py", "--athena",
               "--control", "/path/to/northwind-platform/data/northwind/control_totals.json"],
      "env": { "AWS_PROFILE": "your-sso-profile" }
    }
  }
}
```

On Windows, use `.venv\Scripts\python.exe` and double backslashes in the paths. If the config file already holds other settings, add the `mcpServers` block to it rather than replacing it. Run `aws sso login` first; the server reads Athena with that session.

## Project structure

```text
.devcontainer/              Codespaces development environment
.github/workflows/ci.yml    CI pipeline and required checks
bootstrap/                  OIDC trust, roles, guardrails, HCP Terraform workspaces
finops/terraform/           Data platform: buckets, KMS key, Glue, Athena, budget
modules/secure-bucket/      Standard secure S3 bucket module
policy/                     Policy as code: Rego rules, unit tests, approved values
finops/generator/           Northwind bill generator and settings
finops/quality/             Data quality gate
finops/assistant/           FinOps assistant: MCP server and its read-only tools
finops/sql/                 Table definitions, finding queries, reports
finops/scripts/             Loader, Athena runner, Athena vs DuckDB report, assistant evaluation
finops/tests/               Tests
finops/custodian/           Cloud Custodian policies and the dry-run report
finops/agent/               The assistant as an HTTP service: token check, limits, metrics, audit log, image
finops/opencost/            Cluster cost report from OpenCost: by namespace or team, with idle cost
platform/                   k3d cluster config, setup scripts (Lab 6), agent scripts (Lab 16), Prometheus and OpenCost settings (Lab 10)
gitops/                     Argo CD root app, projects, team apps (Orders API, FinOps agent), platform tools (Prometheus, OpenCost)
docs/results/               Analysis results for each release
```

## Roadmap

The project has two phases. Phase 1, the programme design, is complete: I mapped 28 gaps in Northwind's cost management across visibility, waste, commitments and governance, and planned a sprint-based programme to close them and cut cloud cost by about 30%. Those savings are projections for a modelled company, not results. Phase 2, this repository, builds the tools that programme needs.

- [x] Lab 0: development environment, accounts, single sign-on, HCP Terraform with OIDC
- [x] Lab 1: data platform on AWS (storage, encryption, catalogue, query engine), tested end to end
- [x] Lab 1b: secure bucket module, existing buckets moved in with zero resources destroyed
- [x] Lab 2, part 1: bill generator, quality gate, finding queries, anomaly check, cloud comparison, 14 tests in CI
- [x] Lab 2, part 2: Northwind data loaded into AWS, quality gate passing in Athena, all 11 findings matching DuckDB, release v0.1.0
- [x] Lab 3: AI FinOps assistant, an MCP (Model Context Protocol) server with read-only, tested tools that answer only from checked data
  - [x] Part 1: eight fixed tools, quality gate before every answer, 10 tests
  - [x] Part 2: guarded read-only query tool, data descriptions, 12 evaluation questions with 42 checks
  - [x] Demo with Claude Desktop against Athena, released as v0.2.0
- [x] Lab 4: policy as code on every Terraform plan
  - [x] Part 1: Rego rules for cost tags, storage and cost guardrails, checked by Conftest on every pull request, with 19 unit tests and one shared file of approved values
  - [x] Part 2: a cost estimate on every pull request (Infracost), failing closed if any project can't be priced
  - [x] Part 3: every tool and image pinned and checksum-verified, release v0.3.0
- [x] Lab 5: forecasting, budgets, business cases (NPV, IRR, payback) and commitment decisions, and anomaly alerts measured against orders and routed to the owning team
  - [x] Part a: driver-based spend forecast (orders x cost per 1,000 orders) as a range, with its limits stated, for the company, each team and each product
  - [x] Part b: budgets: a driver-based budget plan and budget vs actual by team
  - [x] Part c: business cases: NPV, IRR, payback and ROI for savings options
  - [x] Part c+: project-finance metrics: year-end outlook (EAC, VAC, TCPI), benefit-cost ratio, budget reserve, Pareto analysis, and a decision tree (EMV) for Savings Plans
  - [x] Part d: commitments: RI, Savings Plan and Azure Reservation utilization, coverage by family, renewals; the bill gains compute families, a product tag and Amazon Bedrock lines, with every total unchanged
  - [x] Part e: anomaly alerts: control charts, incidents routed by team, false-alarm controls, a driver check against orders, Datadog event payloads
- [x] Lab 6: GitOps: a k3d cluster in the codespace, Argo CD deploying team apps from this repository's main branch, the Orders API as the first app
- [x] Lab 10, part 1: OpenCost in the cluster: cost by namespace and team at modelled prices, idle cost from padded requests, Prometheus and OpenCost from pinned charts through their own Argo CD project
- [x] Lab 11: automated daily, weekly and monthly cost routines
  - [x] Part 1: scheduled routines in GitHub Actions on generated data, results as GitHub issues with owners; the quality gate runs first and a failure posts no figures
  - [x] Part 1b: results also go to Slack (#finops) and Jira (tickets with owners and due dates), without duplicates
  - [x] Part 2: routines read Athena through OIDC with a read-only routines role; no stored keys, no third-party action
  - [x] Part 3: cost control plane: the account's AWS budget to a Jira ticket, and a weekly Cloud Custodian dry run that reports and changes nothing
- [x] Lab 16, part 1: the FinOps agent as a service in the cluster: MCP over HTTP behind a token, rate limits and timeouts, metrics and an audit line per call, no network out, deployed by Argo CD

## Design decisions

This runs as a single-engineer environment, so a few settings differ from production. Each is deliberate:

| Setting here | In production |
| --- | --- |
| `force_destroy` on, for clean teardown | Off, with a bucket policy denying deletion and Object Lock for compliance data |
| One AWS account, one environment | Separate accounts with service control policies, promoted dev to staging to production (dev and staging planned for the final phase) |
| No required approvals (sole engineer; GitHub doesn't allow approving your own) | At least one approval plus code owners |
| Apply run manually after merge | The pipeline applies the reviewed plan, with an approval step for production |
| Athena limit of 1 GB per query, sized to this dataset | Limits sized per team and workload |
