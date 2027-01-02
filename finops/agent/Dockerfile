# Lab 16: the FinOps agent image. Build it from the repository root:
#   docker build -f finops/agent/Dockerfile -t northwind/finops-agent:0.1.0 .
#
# The base is pinned by digest (the same image as CI and the Orders API), every Python package
# is pinned by hash, and the image carries the generated Northwind data, checked by the quality
# gate at build time: a build whose data fails a check never produces an image.
# The code, the tool descriptions and the agent's instructions all ship in this one image, so
# rolling back the image rolls back a bad prompt exactly like bad code.
FROM python:3.12-bookworm@sha256:1881c05f01b230414fa4b1fc23f0ac4890a34d1ebdfddbf8e06324dc0bf02ff3

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /app
COPY finops/agent/requirements.txt /tmp/requirements.txt
RUN pip install --require-hashes -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY finops/ /app/finops/
RUN python finops/generator/generate_northwind.py --out /data/northwind \
 && python finops/quality/check_quality.py --local /data/northwind

# Runs as a user with no home and no shell rights; the pod also makes the filesystem read-only.
USER 10001:10001
EXPOSE 8080
ENV AGENT_DATA=/data/northwind
ENTRYPOINT ["python", "-m", "finops.agent.http_server"]
