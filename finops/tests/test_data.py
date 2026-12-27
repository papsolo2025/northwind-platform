"""Lab 2 and 5: the planted gaps show up with the numbers the case expects."""
import json

from finops.common.curate import run_sql_file
from finops.common.athena import LocalRunner
from finops.quality.check_quality import run_checks

GAPS = "finops/sql/gap_queries.sql"


def q(con, name, path=GAPS):
    return run_sql_file(con, path, name)


def test_generator_is_repeatable():
    import yaml
    from finops.generator.generate_northwind import generate
    cfg = yaml.safe_load(open("finops/generator/northwind_config.yaml"))
    a, _ = generate(cfg)
    b, _ = generate(cfg)
    assert a.equals(b)


def test_monthly_spend_and_growth(con):
    rows = con.execute("SELECT charge_month, SUM(billed_cost) FROM northwind_curated GROUP BY 1 ORDER BY 1").fetchall()
    first = float(rows[0][1])
    assert 245_000 < first < 255_000                     # about $250K a month
    assert float(rows[1][1]) / first > 1.03               # growing about 4% a month


def test_g01_allocation_is_about_45_percent(con):
    pct = float(q(con, "g01_allocation")[0][0])
    assert 43 <= pct <= 47


def test_g04_no_commitment_coverage(con):
    assert float(q(con, "g04_commitment_coverage")[0][0]) == 0.0


def test_g04_opportunity_is_positive(con):
    floor, commit, saving = q(con, "g04_commitment_opportunity")[0]
    assert float(commit) < float(floor) and float(saving) > 0


def test_g10_nonprod_runs_at_weekends(con):
    ratios = dict(q(con, "g10_nonprod_weekend"))
    assert 0.97 <= float(ratios["nonprod"]) <= 1.03
    assert float(ratios["prod"]) < 0.9


def test_g19_nat_to_s3_is_avoidable(con):
    nat, pct, avoidable = q(con, "g19_nat_to_s3")[0]
    assert float(pct) == 70 and 2000 < float(avoidable) < 4000


def test_anomaly_finds_only_the_planted_spike(con):
    rows = run_sql_file(con, "finops/sql/05_anomaly.sql", "anomalies")
    assert len(rows) == 2
    assert all(r[0] == "checkout-prod" and r[1] == "Amazon Elastic Compute Cloud" for r in rows)
    assert str(rows[0][2]) == "2026-11-18"


def test_unit_cost_rises(con):
    rows = run_sql_file(con, "finops/sql/06_cloud_compare.sql", "unit_cost")
    costs = [float(r[3]) for r in rows]
    assert costs == sorted(costs) and costs[0] > 450


def test_cloud_compare_has_both_providers(con):
    rows = run_sql_file(con, "finops/sql/06_cloud_compare.sql", "cloud_compare")
    assert {r[0] for r in rows} == {"AWS", "Microsoft"}


def test_quality_check_passes_on_good_data(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    results = run_checks(LocalRunner(str(northwind_dir)), control, synthetic=True)
    assert all(ok for _, ok, _ in results), results


def test_quality_check_fails_on_wrong_control(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    first = sorted(control)[0]
    control[first]["billed_cost"] *= 1.10      # pretend the invoice says 10% more
    results = run_checks(LocalRunner(str(northwind_dir)), control, synthetic=True)
    assert any(not ok for name, ok, _ in results if first in name)


def test_quality_check_fails_on_missing_month(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    control["2026-12"] = {"rows": 10170, "billed_cost": 282000.0, "orders": 522839}  # the invoice has a month the data lacks
    results = run_checks(LocalRunner(str(northwind_dir)), control, synthetic=True)
    assert any(not ok for name, ok, detail in results if name == "every control month is in the data" and "2026-12" in detail)


def test_quality_check_fails_on_row_count_mismatch(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    first = sorted(control)[0]
    control[first]["rows"] += 1                 # pretend one row went missing in the load
    results = run_checks(LocalRunner(str(northwind_dir)), control, synthetic=True)
    assert any(not ok for name, ok, _ in results if name == f"row count {first} matches control")
