#!/usr/bin/env bash
# Supprime le cluster et toutes ses données.
source "$(dirname "$0")/commun.sh"
k3d cluster delete "$CLUSTER"
