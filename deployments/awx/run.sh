#!/usr/bin/env bash
# Applies deployments/awx/awx-config.yml to AWX.
#   ./run.sh [-h AWX_HOST] [-v VARS_FILE] [-p AWS_PROFILE] [-r REGION] [-n NAMESPACE]
# Logs in with the local AWX admin user, read from the awx-admin-password secret
# (needs kubectl access to the cluster). Set CONTROLLER_OAUTH_TOKEN instead to skip that.
set -euo pipefail
cd "$(dirname "$0")"

HOST="${AWX_HOST:-awx.dev.titancoretech.net}"
VARS="vars/mdpp-dev.yml"
NS="awx"

while getopts "h:v:p:r:n:" opt; do
  case $opt in
    h) HOST=$OPTARG ;; v) VARS=$OPTARG ;; p) export AWS_PROFILE=$OPTARG ;;
    r) export AWS_REGION=$OPTARG ;; n) NS=$OPTARG ;; *) exit 1 ;;
  esac
done

# Ansible lives in a private venv, so system Python (PEP 668) is left alone.
VENV="${AWX_VENV:-$HOME/.venvs/awx}"
if [ ! -x "$VENV/bin/ansible-playbook" ]; then
  echo "Creating Ansible environment in $VENV ..."
  python3 -m venv "$VENV" || { echo "python3 -m venv failed; run: sudo apt install -y python3-venv"; exit 1; }
  "$VENV/bin/pip" install --quiet ansible
fi
export PATH="$VENV/bin:$PATH"
if ! ansible-galaxy collection list awx.awx 2>/dev/null | grep -q awx.awx; then
  for attempt in 1 2 3; do
    ansible-galaxy collection install -r requirements.yml && break
    if [ "$attempt" = 3 ]; then
      echo "Galaxy is unavailable; installing awx.awx from the AWX GitHub repo instead ..."
      ansible-galaxy collection install \
        "git+https://github.com/ansible/awx.git#/awx_collection,${AWX_COLLECTION_REF:-24.6.1}" \
        || { echo "Could not install awx.awx from Galaxy or GitHub."; exit 1; }
      break
    fi
    echo "Galaxy install failed (attempt $attempt/3), retrying in 10s ..."; sleep 10
  done
fi

export CONTROLLER_HOST="https://$HOST"
if grep -q "REPLACE-WITH" "$VARS"; then
  echo "$VARS still contains a REPLACE-WITH placeholder (for example the playbook repo URL). Edit it first."; exit 1
fi
if grep -q "GIT_TOKEN" "$VARS" && [ -z "${GIT_TOKEN:-}" ]; then
  echo "$VARS reads GIT_TOKEN but it is not set. Export it, or remove the credential if the repos are public."; exit 1
fi
if [ -z "${CONTROLLER_OAUTH_TOKEN:-}" ]; then
  export CONTROLLER_USERNAME=admin
  CONTROLLER_PASSWORD=$(kubectl get secret awx-admin-password -n "$NS" -o jsonpath='{.data.password}' | base64 -d) || true
  if [ -z "${CONTROLLER_PASSWORD:-}" ]; then
    echo "Could not read the AWX admin password. Point kubectl at the cluster first (aws eks update-kubeconfig ... --profile <mdpp profile>), or set CONTROLLER_OAUTH_TOKEN."
    exit 1
  fi
  export CONTROLLER_PASSWORD
fi

ansible-playbook awx-config.yml -e "@$VARS"
