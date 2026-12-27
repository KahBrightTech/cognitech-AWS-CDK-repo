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

command -v ansible-playbook >/dev/null || { echo "Install Ansible first: pip install ansible"; exit 1; }
ansible-galaxy collection install -r requirements.yml >/dev/null

export CONTROLLER_HOST="https://$HOST"
if [ -z "${CONTROLLER_OAUTH_TOKEN:-}" ]; then
  export CONTROLLER_USERNAME=admin
  CONTROLLER_PASSWORD=$(kubectl get secret awx-admin-password -n "$NS" -o jsonpath='{.data.password}' | base64 -d)
  export CONTROLLER_PASSWORD
fi

ansible-playbook awx-config.yml -e "@$VARS"
