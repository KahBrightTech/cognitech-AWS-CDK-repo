#!/usr/bin/env bash
# Generates the AWX SAML service-provider cert/key and stores it as the value of the
# Secrets Manager secret created by the `secrets` stack (deploy that stack first).
# Usage: set-awx-saml-secret.sh -n <secret-name> -H <awx-host> [-r region] [-p profile] [-f]
#   secret-name = <account_name>-<region_prefix>-<environment>-awx-saml-sp
#   e.g. md-preproduction-use1-dev-awx-saml-sp
set -euo pipefail

name="" host="" region="${AWS_REGION:-us-east-1}" profile="" force=0
while getopts "n:H:r:p:f" opt; do
  case $opt in
    n) name=$OPTARG ;; H) host=$OPTARG ;; r) region=$OPTARG ;; p) profile=$OPTARG ;; f) force=1 ;;
    *) exit 2 ;;
  esac
done
[[ -n $name && -n $host ]] || { echo "Usage: $0 -n <secret-name> -H <awx-host> [-r region] [-p profile] [-f]" >&2; exit 2; }

aws_args=(--region "$region")
[[ -n $profile ]] && aws_args+=(--profile "$profile")

if ! aws secretsmanager describe-secret --secret-id "$name" "${aws_args[@]}" >/dev/null 2>&1; then
  echo "Secret $name not found. Deploy the secrets stack first." >&2; exit 1
fi
if [[ $force -eq 0 ]] && aws secretsmanager get-secret-value --secret-id "$name" "${aws_args[@]}" >/dev/null 2>&1; then
  if [[ $(aws secretsmanager get-secret-value --secret-id "$name" "${aws_args[@]}" --query SecretString --output text) == *'"cert"'* ]]; then
    echo "Secret $name already has a cert/key. Use -f to replace it." >&2; exit 1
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
