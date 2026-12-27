#!/usr/bin/env bash
# Generates the AWX SAML service-provider cert/key and stores it as the value of the
# Secrets Manager secret created by the `secrets` stack (deploy that stack first).
# Run with no arguments to be prompted (defaults in brackets; press Enter to accept),
# or pass flags to skip prompts:
#   set-awx-saml-secret.sh [-p profile] [-r region] [-n secret-name] [-H awx-host] [-f]
set -euo pipefail

name="" host="${AWX_HOST:-}" region="" profile="" force=0
while getopts "n:H:r:p:f" opt; do
  case $opt in
    n) name=$OPTARG ;; H) host=$OPTARG ;; r) region=$OPTARG ;; p) profile=$OPTARG ;; f) force=1 ;;
    *) exit 2 ;;
  esac
done

ask() { # ask <prompt> <default> -> value
  local answer
  read -r -p "$1${2:+ [$2]}: " answer
  echo "${answer:-$2}"
}

if [[ -z $profile ]]; then
  profile=$(ask "AWS profile (blank = default credentials)" "${AWS_PROFILE:-}")
fi
[[ -n $profile ]] && export AWS_PROFILE=$profile

if [[ -z $region ]]; then
  region=$(ask "AWS region" "${AWS_REGION:-$(aws configure get region 2>/dev/null || echo us-east-1)}")
fi
aws_args=(--region "$region")

if [[ -z $name ]]; then
  mapfile -t found < <(aws secretsmanager list-secrets "${aws_args[@]}" \
    --query "SecretList[?ends_with(Name, '-awx-saml-sp')].Name" --output text | tr '\t' '\n' | sed '/^$/d')
  if [[ ${#found[@]} -eq 0 ]]; then
    echo "No secret ending in -awx-saml-sp in $region. Deploy the secrets stack first." >&2; exit 1
  elif [[ ${#found[@]} -eq 1 ]]; then
    name=$(ask "Secret name" "${found[0]}")
  else
    echo "Secrets found:"; printf '  %s\n' "${found[@]}"
    name=$(ask "Secret name" "")
  fi
fi
[[ -n $name ]] || { echo "Secret name is required." >&2; exit 2; }

[[ -n $host ]] || host=$(ask "AWX host (awx_operator.host in env.yaml, e.g. awx.dev.example.com)" "")
[[ -n $host ]] || { echo "AWX host is required." >&2; exit 2; }

if ! aws secretsmanager describe-secret --secret-id "$name" "${aws_args[@]}" >/dev/null 2>&1; then
  echo "Secret $name not found. Deploy the secrets stack first." >&2; exit 1
fi
if [[ $force -eq 0 ]]; then
  current=$(aws secretsmanager get-secret-value --secret-id "$name" "${aws_args[@]}" --query SecretString --output text 2>/dev/null || true)
  if [[ $current == *'"cert"'* ]]; then
    answer=$(ask "Secret already has a cert/key. Replace it? (yes/no)" "no")
    [[ $answer == yes ]] || { echo "Left unchanged."; exit 1; }
  fi
fi

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
openssl req -x509 -newkey rsa:4096 -nodes -days 3650 -subj "/CN=$host" \
  -keyout "$tmp/sp.key" -out "$tmp/sp.crt" 2>/dev/null
python3 -c 'import json,sys; print(json.dumps({"cert": open(sys.argv[1]).read().strip(), "key": open(sys.argv[2]).read().strip()}))' \
  "$tmp/sp.crt" "$tmp/sp.key" > "$tmp/value.json"

aws secretsmanager put-secret-value --secret-id "$name" --secret-string "file://$tmp/value.json" "${aws_args[@]}" >/dev/null
cp "$tmp/sp.crt" "./$name.crt"
echo "Stored cert/key in $name. Public cert saved to ./$name.crt (upload it to the IdC SAML app if it asks for one)."
