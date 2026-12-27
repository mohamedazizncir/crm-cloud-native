#!/usr/bin/env bash
# Remet la base d'un service dans l'état d'une sauvegarde. Les données plus récentes sont perdues.
#   bash scripts/restaurer.sh clients clients-20261227-020000.dump
source "$(dirname "$0")/commun.sh"
service="${1:-}"; fichier="${2:-}"
case "$service" in clients|ventes|notifications) ;; *) echo "Usage : $0 clients|ventes|notifications fichier.dump"; exit 1;; esac
[[ "$fichier" =~ ^$service-[0-9]{8}-[0-9]{6}\.dump$ ]] || { echo "Nom de sauvegarde invalide : $fichier"; exit 1; }

job="restauration-$(date +%H%M%S)"
titre "Arrêt de $service-service"
kn scale "deploy/$service-service" --replicas=0
kn wait --for=delete pod -l "app=$service-service" --timeout=60s
# Le service redémarre même si la restauration échoue ; elle est faite en une seule transaction.
trap 'kn scale "deploy/$service-service" --replicas=2; kn rollout status "deploy/$service-service" --timeout=120s' EXIT

titre "Restauration de $fichier"
kn get cronjob sauvegarde -o json | python -c "
import json, sys
j = json.load(sys.stdin)['spec']['jobTemplate']
j.update(apiVersion='batch/v1', kind='Job', metadata={'name': '$job', 'namespace': 'crm'})
j['spec'].update(backoffLimit=0, ttlSecondsAfterFinished=600)
# La règle réseau met quelques secondes à s'appliquer à un nouveau pod.
j['spec']['template']['spec']['containers'][0]['command'] = ['sh', '-c',
    'for i in \$(seq 30); do pg_isready -q -h postgres && break; sleep 2; done; '
    'exec pg_restore -h postgres -U postgres -d ${service}_db --clean --if-exists --single-transaction /sauvegardes/$fichier']
json.dump(j, sys.stdout)" | kn apply -f -
kn wait --for=condition=complete "job/$job" --timeout=90s
