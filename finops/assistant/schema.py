"""What the assistant knows about the data: tables and columns in plain language.

The describe_data tool returns this, so the AI writes SQL against real column names and
understands what each one means, instead of guessing.
"""

TABLES = {
    "northwind_curated": {
        "about": "Northwind's cloud bill in FOCUS format: one row per resource, service and day, "
                 "AWS and Azure together. Checked against the invoice by the quality gate.",
        "columns": {
            "charge_period_start": "timestamp: start of the charge period",
            "charge_date": "date of the charge",
            "charge_month": "text YYYY-MM, e.g. 2026-11 (the table is partitioned by this)",
            "day_of_week": "1 = Monday to 7 = Sunday",
            "provider_name": "cloud: 'AWS' or 'Microsoft' (Azure)",
            "sub_account_name": "AWS account or Azure subscription, e.g. 'checkout-prod'",
            "service_name": "e.g. 'Amazon Elastic Compute Cloud'",
            "service_category": "'Compute', 'Databases', 'Networking', 'Storage', 'Management and Governance' "
                                "or 'AI and Machine Learning' (Amazon Bedrock)",
            "charge_category": "FOCUS charge type; this bill has 'Usage' only",
            "pricing_category": "'Standard' (on demand) or 'Committed' (covered by a reservation or Savings Plan)",
            "commitment_discount_id": "reservation or Savings Plan id, empty if on demand",
            "usage_type": "provider usage type, e.g. 'NatGateway-Bytes'. Compute and databases add the family "
                          "after a colon ('BoxUsage:m7g', 'InstanceUsage:db.r6g'); Bedrock adds the model "
                          "('InvokeModel:anthropic.claude-haiku'); 'UnusedCommitment:<family>' is commitment "
                          "paid for but not used",
            "billed_cost": "decimal USD: what the invoice charges",
            "effective_cost": "decimal USD: cost after discounts, used for showback",
            "list_cost": "decimal USD: on-demand price before discounts (0 for unused commitment)",
            "owner": "team from the owner tag, or 'untagged'",
            "environment": "'prod', 'nonprod', 'dr', 'sandbox', 'shared' or 'unknown'",
            "product": "product from the product tag ('web-store', 'mobile-app', 'marketing-site', 'shared'), "
                       "or 'untagged'",
        },
    },
    "orders": {
        "about": "Orders per month, for unit economics. Join on orders.month = northwind_curated.charge_month.",
        "columns": {"month": "text YYYY-MM", "orders": "number of orders that month"},
    },
    "vpc_flow_summary": {
        "about": "Share of NAT gateway bytes by destination, from VPC flow logs.",
        "columns": {"destination": "'s3', 'ecr' or 'internet'", "share_of_nat_bytes": "0 to 1"},
    },
}

TIPS = [
    "Use effective_cost for spend questions and billed_cost to match the invoice.",
    "Filter charge_category = 'Usage' so taxes and credits stay out once real bills include them.",
    "The latest month is (SELECT MAX(charge_month) FROM northwind_curated).",
    "For a compute family: split_part(usage_type, ':', 2). It runs in both engines.",
    "Portable SQL only: it must run in Athena (Trino) and DuckDB.",
]
