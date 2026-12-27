#!/usr/bin/env bash
# Crée le cluster Kubernetes local (k3s dans Docker) et y installe Dapr.
source "$(dirname "$0")/commun.sh"

if k3d cluster list "$CLUSTER" >/dev/null 2>&1; then
  echo "Le cluster $CLUSTER existe déjà."
else
  # Un seul nœud : la capacité annoncée est celle de la machine.
  # Les ports ne sont ouverts que sur la machine locale (127.0.0.1), API Kubernetes comprise.
  k3d cluster create "$CLUSTER" --image "$K3S_IMAGE" --servers 1 --agents 0 --no-lb \
    --api-port 127.0.0.1:6550 \
    -p "127.0.0.1:8090:30090@server:0:direct" \
    -p "127.0.0.1:8091:30091@server:0:direct" \
    -p "127.0.0.1:8092:30092@server:0:direct" \
    -p "127.0.0.1:8093:30093@server:0:direct" \
    --k3s-arg "--kubelet-arg=serialize-image-pulls=false@server:0" \
    --k3s-arg "--disable=traefik@server:0" --k3s-arg "--disable=servicelb@server:0" \
    --kubeconfig-update-default --kubeconfig-switch-context=false --wait
fi

titre "Installation de Dapr $DAPR_VERSION"
helm upgrade --install dapr dapr --repo https://dapr.github.io/helm-charts/ \
  --version "$DAPR_VERSION" --kube-context "k3d-$CLUSTER" \
  --namespace dapr-system --create-namespace \
  --set global.ha.enabled=false --set global.logAsJson=true \
  --set global.actors.enabled=false --set global.scheduler.enabled=false \
  --set dapr_sidecar_injector.sidecarDropALLCapabilities=true \
  --wait --timeout 10m
k -n dapr-system get pods
