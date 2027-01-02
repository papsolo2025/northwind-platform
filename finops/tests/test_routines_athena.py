"""Lab 11 part 2: the routines read Athena through OIDC with a read-only role, keep the account ID out
of public text, and give no figures when the data can't be reached. AWS and GitHub are simulated."""
import io
import json
import re
from pathlib import Path

import boto3
import pytest
import yaml
from botocore.exceptions import ClientError

from finops.common import aws_session
from finops.common.athena import AthenaRunner, AthenaUnavailable
from finops.routines import run as routines

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = "123456789012"
ROLE = f"arn:aws:iam::{ACCOUNT}:role/northwind-github-routines"
ACTIONS = {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": "42",
           "ACTIONS_ID_TOKEN_REQUEST_URL": "https://token.example/id?api-version=2.0",
           "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-token"}


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeSTS:
    def __init__(self):
        self.calls = []

    def assume_role_with_web_identity(self, **kw):
        self.calls.append(kw)
        return {"Credentials": {"AccessKeyId": "AKIAEXAMPLE", "SecretAccessKey": "secret", "SessionToken": "token"}}


def opener_returning(value, seen):
    def opener(req):
        seen.append(req)
        return Resp(json.dumps({"value": value}).encode())
    return opener


def test_oidc_token_asks_github_for_the_sts_audience():
    seen = []
    assert aws_session.github_oidc_token(ACTIONS, opener_returning("jwt", seen)) == "jwt"
    assert seen[0].full_url.endswith("&audience=sts.amazonaws.com")
    assert seen[0].get_header("Authorization") == "Bearer request-token"


def test_no_oidc_permission_is_a_clear_error():
    with pytest.raises(RuntimeError, match="id-token: write"):
        aws_session.github_oidc_token({"GITHUB_ACTIONS": "true"})


def test_actions_swaps_the_token_for_the_routines_role_and_masks_the_account(capsys):
    sts, seen = FakeSTS(), []
    sess = aws_session.session("us-west-2", ROLE, ACTIONS, opener_returning("jwt", seen), sts_client=sts)
    call = sts.calls[0]
    assert call["RoleArn"] == ROLE and call["WebIdentityToken"] == "jwt"
    assert call["RoleSessionName"] == "finops-routine-42" and call["DurationSeconds"] == 1800
    assert sess.get_credentials().access_key == "AKIAEXAMPLE"
    out = capsys.readouterr().out
    assert f"::add-mask::{ROLE}" in out and f"::add-mask::{ACCOUNT}" in out


def test_outside_actions_the_normal_credential_chain_is_used():
    sts = FakeSTS()
    sess = aws_session.session("us-west-2", ROLE, {}, sts_client=sts)
    assert isinstance(sess, boto3.Session) and sts.calls == []


def test_control_totals_come_from_the_raw_bucket():
    class S3:
        def get_object(self, Bucket, Key):
            self.asked = (Bucket, Key)
            return {"Body": io.BytesIO(b'{"2026-11": {"rows": 1}}')}

    class Sess:
        def client(self, name):
            assert name == "sts"
            return type("STS", (), {"get_caller_identity": lambda self: {"Account": ACCOUNT}})()

    s3 = S3()
    assert aws_session.control_totals(Sess(), {}, s3_client=s3) == {"2026-11": {"rows": 1}}
    assert s3.asked == (f"finops-dp-{ACCOUNT}-raw", "control/control_totals.json")


def test_athena_errors_become_athena_unavailable():
    class Client:
        def start_query_execution(self, **kw):
            raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "not authorized"}},
                              "StartQueryExecution")

    class Sess:
        def client(self, name, region_name=None):
            return Client()

    with pytest.raises(AthenaUnavailable, match="not authorized"):
        AthenaRunner(session=Sess()).query("SELECT 1")


def test_unreachable_data_gives_no_figures_and_no_account_id():
    class Tools:
        def data_quality(self, force=False):
            raise AthenaUnavailable(f"User: arn:aws:sts::{ACCOUNT}:assumed-role/x is not authorized")

    r = routines.run("daily", Tools())
    assert not r.gate_passed and r.post and "could not reach the cost data" in r.title
    assert ACCOUNT not in r.body and "<account>" in r.body
    assert "finops-data-quality" in r.labels and r.tickets[0]["response"] == "data"


def test_no_token_in_actions_fails_the_pipeline_with_a_data_report(tmp_path, monkeypatch):
    for k, v in {"GITHUB_ACTIONS": "true", "AWS_ROUTINES_ROLE_ARN": ROLE}.items():
        monkeypatch.setenv(k, v)
    for k in ("ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(k, raising=False)
    code = routines.main(["--routine", "daily", "--athena", "--control", "aws", "--out", str(tmp_path)])
    assert code == routines.GATE_FAILED
    assert "could not reach the cost data" in (tmp_path / "report.md").read_text()


def test_routines_role_is_read_only_and_scoped():
    text = (ROOT / "bootstrap/github_routines.tf").read_text()
    tf = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))  # code, not comments
    assert "data.aws_iam_policy_document.github_trust.json" in tf           # main branch of this repo only
    assert "ReadOnlyAccess" not in tf and '"*"' not in tf                    # no broad grants
    actions = re.findall(r'"([a-z0-9-]+:[A-Za-z*]+)"', tf)
    assert actions and all(a.split(":")[0] in {"athena", "glue", "s3", "kms", "budgets"} for a in actions)
    writes = [a for a in actions if a.split(":")[1].startswith(("Put", "Delete", "Create", "Update"))]
    assert writes == ["s3:PutObject"]                                        # Athena's own results only
    assert "athena-results/results/*" in tf and "alias/finops-data" in tf
    assert not re.search(r"\d{12}", tf)                                      # no account ID in the repo


def test_workflow_uses_oidc_only_for_athena():
    wf = yaml.safe_load((ROOT / ".github/workflows/finops-routines.yml").read_text())
    assert wf["permissions"] == {"contents": "read", "issues": "write", "id-token": "write"}
    inputs = wf[True]["workflow_dispatch"]["inputs"]                          # yaml reads "on" as True
    assert inputs["source"]["options"] == ["local", "athena"] and inputs["source"]["default"] == "local"
    steps = wf["jobs"]["routine"]["steps"]
    generate = next(s for s in steps if s.get("name", "").startswith("generate"))
    assert generate["if"] == "env.SOURCE == 'local'"
    run_step = steps[-1]
    assert run_step["env"]["AWS_ROUTINES_ROLE_ARN"] == "${{ secrets.AWS_ROUTINES_ROLE_ARN }}"
    assert "--athena --control aws" in run_step["run"]
    assert not any("aws-actions" in s.get("uses", "") for s in steps)       # no third-party action


def test_github_trust_accepts_the_id_subject_for_main_only():
    """GitHub's subject carries the owner and repository IDs; the rule must match it, for main only."""
    tf = (ROOT / "bootstrap/github_oidc.tf").read_text()
    assert "repo:${local.github_owner}@${var.github_owner_id}/${local.github_name}@${var.github_repo_id}:ref:refs/heads/main" in tf
    assert "repo:${var.github_repo}:ref:refs/heads/main" in tf
    assert 'test     = "StringEquals"\n      variable = "token.actions.githubusercontent.com:sub"' in tf  # no wildcards
    variables = (ROOT / "bootstrap/variables.tf").read_text()
    assert 'variable "github_owner_id"' in variables and 'variable "github_repo_id"' in variables
    assert not re.search(r"@\d+", tf)                                        # IDs live in tfvars, not the code

