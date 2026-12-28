"""Look up resource names from Terraform outputs, so scripts never hard-code them.

Bucket names contain the AWS account ID, which stays out of this public repository.
Setting an environment variable with the output's name in capitals (for example
RAW_BUCKET) overrides the lookup, which is handy in CI or when Terraform isn't available.
"""
from __future__ import annotations

import os
import subprocess
from functools import lru_cache

TF_DIR = "finops/terraform"


@lru_cache(maxsize=None)
def tf_output(name: str) -> str:
    override = os.environ.get(name.upper())
    if override:
        return override
    try:
        value = subprocess.run(
            ["terraform", f"-chdir={TF_DIR}", "output", "-raw", name],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
    except (FileNotFoundError, subprocess.CalledProcessError) as err:
        raise SystemExit(
            f"Could not read the Terraform output '{name}'. "
            f"Run 'terraform -chdir={TF_DIR} init' first, or set {name.upper()}."
        ) from err
    if not value:
        raise SystemExit(f"The Terraform output '{name}' is empty.")
    return value
