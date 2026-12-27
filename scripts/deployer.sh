#!/usr/bin/env bash
# Construit les images, les charge dans le cluster et déploie le CRM et sa supervision.
source "$(dirname "$0")/commun.sh"
[ -f .env ] || { echo "Copiez d'abord .env.example vers .env"; exit 1; }

titre "Construction des images $VERSION"
pids=()
for s in clients ventes notifications; do
  docker build -q --build-arg SERVICE=$s --build-arg VERSION="$VERSION" -t "crm/$s-service:$VERSION" services & pids+=($!)
done
docker build -q -t "crm/front:$VERSION" front & pids+=($!)
for p in "${pids[@]}"; do wait "$p"; done
k3d image import -c "$CLUSTER" crm/{clients-service,ventes-service,notifications-service,front}:"$VERSION" 2>&1 | grep -iE 'success|erro' || true

titre "Secrets"
k apply -f k8s/base/namespace.yaml
# secret <espace> <nom> <clé=valeur>... : crée ou met à jour, sans écrire de fichier
secret() {
  local espace=$1 nom=$2; shift 2
  k -n "$espace" create secret generic "$nom" "${@/#/--from-literal=}" --dry-run=client -o yaml | k apply -f -
}
secret crm postgres POSTGRES_PASSWORD="$POSTGRES_PASSWORD" CLIENTS_DB_PASSWORD="$CLIENTS_DB_PASSWORD" \
  VENTES_DB_PASSWORD="$VENTES_DB_PASSWORD" NOTIFICATIONS_DB_PASSWORD="$NOTIFICATIONS_DB_PASSWORD"
secret crm clients-db password="$CLIENTS_DB_PASSWORD"
secret crm ventes-db password="$VENTES_DB_PASSWORD"
secret crm notifications-db password="$NOTIFICATIONS_DB_PASSWORD"
secret crm redis REDIS_PASSWORD="$REDIS_PASSWORD"
secret crm front-acces htpasswd="$CRM_UTILISATEUR:$(printf %s "$CRM_MOT_DE_PASSE" | openssl passwd -apr1 -stdin)"
secret supervision grafana GF_SECURITY_ADMIN_PASSWORD="$GRAFANA_MOT_DE_PASSE"

titre "Déploiement"
# Supervision d'abord : les sidecars envoient leurs traces à Jaeger dès le démarrage.
k apply -k k8s/supervision
k kustomize k8s | sed -E "s#(image: crm/[a-z-]+):.*#\1:$VERSION#" | k apply -f -
for r in statefulset/postgres statefulset/redis deploy/clients-service deploy/ventes-service deploy/notifications-service deploy/front; do
  kn rollout status "$r" --timeout=300s
done
for r in jaeger prometheus grafana kube-state-metrics; do k -n supervision rollout status "deploy/$r" --timeout=300s; done

titre "CRM déployé"
echo "CRM         $URL   ($CRM_UTILISATEUR, mot de passe dans .env)"
echo "Grafana     http://localhost:8091   (admin, mot de passe dans .env)"
echo "Prometheus  http://localhost:8092"
echo "Jaeger      http://localhost:8093"
