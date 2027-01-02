"""AWS credentials for the scheduled routines, with no stored keys (Lab 11 part 2).

In GitHub Actions, the job asks GitHub for a short-lived OIDC token (it needs the
`id-token: write` permission), and AWS STS swaps that token for 30-minute credentials for the
routines role. The role's trust policy accepts only this repository's main branch, so a fork
or another branch gets nothing. No third-party action is involved: it is two HTTPS calls.

Outside GitHub Actions (a laptop with `aws sso login`), the normal boto3 credential chain is used.

The account ID is in the role ARN and the bucket names. In a job log it is masked, so it never
appears in the public log even though the repository is public.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

import boto3

AUDIENCE = "sts.amazonaws.com"
SESSION_SECONDS = 1800


def in_github_actions(env=os.environ) -> bool:
    return env.get("GITHUB_ACTIONS") == "true"


def mask(value: str, env=os.environ) -> None:
    """Ask GitHub Actions to hide this value from the rest of the log."""
    if value and in_github_actions(env):
        print(f"::add-mask::{value}")


def github_oidc_token(env=os.environ, opener=urllib.request.urlopen) -> str:
    url, token = env.get("ACTIONS_ID_TOKEN_REQUEST_URL"), env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not url or not token:
        raise RuntimeError("No GitHub OIDC token: the job needs 'permissions: id-token: write'.")
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}audience={urllib.parse.quote(AUDIENCE)}",
                                 headers={"Authorization": f"Bearer {token}", "User-Agent": "northwind-finops"})
    with opener(req) as resp:
        return json.loads(resp.read())["value"]


def session(region: str, role_arn: str | None = None, env=os.environ, opener=urllib.request.urlopen,
            sts_client=None) -> boto3.Session:
    """A boto3 session: the routines role through OIDC in GitHub Actions, the usual chain elsewhere."""
    if not (role_arn and in_github_actions(env)):
        return boto3.Session(region_name=region)
    mask(role_arn, env)
    mask(role_arn.split(":")[4] if role_arn.count(":") >= 5 else "", env)  # the account ID
    sts = sts_client or boto3.client("sts", region_name=region)  # AssumeRoleWithWebIdentity needs no keys
    creds = sts.assume_role_with_web_identity(
        RoleArn=role_arn,
        RoleSessionName=f"finops-routine-{env.get('GITHUB_RUN_ID', 'local')}",  # shows in CloudTrail
        WebIdentityToken=github_oidc_token(env, opener),
        DurationSeconds=SESSION_SECONDS,
    )["Credentials"]
    return boto3.Session(aws_access_key_id=creds["AccessKeyId"], aws_secret_access_key=creds["SecretAccessKey"],
                         aws_session_token=creds["SessionToken"], region_name=region)


def control_totals(sess, env=os.environ, s3_client=None) -> dict:
    """Read the control totals the load script put next to the bill: s3://finops-dp-<account>-raw/control/.

    They come from the invoice side, not from Athena, so the gate compares two independent sources."""
    account = sess.client("sts").get_caller_identity()["Account"]
    mask(account, env)
    s3 = s3_client or sess.client("s3")
    body = s3.get_object(Bucket=f"finops-dp-{account}-raw", Key="control/control_totals.json")["Body"].read()
    return json.loads(body)


def write_token_file(path: str, env=os.environ, opener=urllib.request.urlopen) -> None:
    """For tools that sign in themselves (Cloud Custodian): write GitHub's OIDC token to a file.

    With AWS_ROLE_ARN and AWS_WEB_IDENTITY_TOKEN_FILE set, boto3, and so any tool built on it,
    swaps the token for the role's credentials on its own. The token is short-lived and only
    useful with a role whose trust policy accepts this repository's main branch."""
    role = env.get("AWS_ROLE_ARN", "")
    mask(role, env)
    mask(role.split(":")[4] if role.count(":") >= 5 else "", env)
    token = github_oidc_token(env, opener)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # readable by this job only
    with os.fdopen(fd, "w") as fh:
        fh.write(token)


if __name__ == "__main__":  # python -m finops.common.aws_session oidc-token FILE
    import sys

    if len(sys.argv) != 3 or sys.argv[1] != "oidc-token":
        sys.exit("usage: python -m finops.common.aws_session oidc-token FILE")
    write_token_file(sys.argv[2])
    print(f"GitHub OIDC token written to {sys.argv[2]}")
