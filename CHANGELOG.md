# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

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
