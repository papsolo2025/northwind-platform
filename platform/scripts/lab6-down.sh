#!/usr/bin/env bash
# Lab 6: delete the k3d cluster. Everything in it came from Git, so lab6-up.sh rebuilds it.
set -euo pipefail
k3d cluster delete northwind
