# Fonctions et variables partagées par les scripts (à charger avec « source »).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export CLUSTER=crm
export NS=crm
export VERSION="${VERSION:-1.0.0}"
# Versions figées : le déploiement est identique d'une machine à l'autre.
export K3S_IMAGE="rancher/k3s:v1.37.4-k3s1"
export DAPR_VERSION="1.19.3"

# Git Bash convertit les chemins « /xxx » en chemins Windows : on désactive ce comportement.
export MSYS_NO_PATHCONV=1

if [ -f .env ]; then set -a; . ./.env; set +a; fi
export URL="${URL:-http://localhost:8090}"

# Le contexte est imposé : aucun risque d'agir sur un autre cluster.
k() { kubectl --context "k3d-$CLUSTER" "$@"; }
kn() { k -n "$NS" "$@"; }
titre() { printf '\n\033[1m%s\033[0m\n' "$*"; }
