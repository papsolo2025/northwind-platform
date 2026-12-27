import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def northwind_dir(tmp_path_factory):
    """Generate the Northwind data once for the whole test session."""
    from finops.generator.generate_northwind import generate
    import json
    import pandas as pd

    cfg = yaml.safe_load((ROOT / "finops/generator/northwind_config.yaml").read_text())
    out = tmp_path_factory.mktemp("northwind")
    df, control = generate(cfg)
    for ym in control:
        df[df["ChargePeriodStart"].str.startswith(ym)].to_csv(out / f"northwind_focus_{ym}.csv", index=False)
    nat = cfg["gaps"]["G19_nat_destination_share"]
    pd.DataFrame([{"destination": k, "share_of_nat_bytes": v} for k, v in nat.items()]).to_csv(out / "vpc_flow_summary.csv", index=False)
    pd.DataFrame([{"month": ym, "orders": c["orders"]} for ym, c in control.items()]).to_csv(out / "orders.csv", index=False)
    (out / "control_totals.json").write_text(json.dumps(control))
    return out


@pytest.fixture(scope="session")
def con(northwind_dir):
    from finops.common.curate import connect_local
    return connect_local(northwind_dir)
