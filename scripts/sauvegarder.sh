#!/usr/bin/env bash
# Lance tout de suite la sauvegarde planifiée chaque nuit.
source "$(dirname "$0")/commun.sh"
job="sauvegarde-$(date +%H%M%S)"
kn create job "$job" --from=cronjob/sauvegarde
kn wait --for=condition=complete "job/$job" --timeout=90s
kn logs "job/$job"
