#!/usr/bin/env bash
# Creates an app-team access role in IAM Identity Center, like App-team-Cluster-ns-access (nova):
# a permission set with read access to EKS, plus an Identity Center group assigned to it in
# every account of the organization. Run it with credentials for the management account
# (or the Identity Center delegated admin).
#   ./create-app-team-access.sh [-t team] [-g group] [-n permission-set] [-a acct1,acct2] [-d PT8H] [-u user1,user2] [-G group2,group3] [-p profile] [-r region]
# -u adds Identity Center users (user names) to the team group; -G also assigns existing groups.
# Every value is prompted with a default; flags skip the prompts.
set -euo pipefail

TEAM="" GROUP="" PSNAME="" ACCOUNTS="" DURATION="" USERS="" EXTRA_GROUPS="" PROFILE_ARG="${AWS_PROFILE:-}" REGION=""
while getopts "t:g:n:a:d:u:G:p:r:" opt; do
  case $opt in
    t) TEAM=$OPTARG ;; g) GROUP=$OPTARG ;; n) PSNAME=$OPTARG ;; a) ACCOUNTS=$OPTARG ;;
    d) DURATION=$OPTARG ;; u) USERS=$OPTARG ;; G) EXTRA_GROUPS=$OPTARG ;; p) PROFILE_ARG=$OPTARG ;; r) REGION=$OPTARG ;; *) exit 1 ;;
  esac
done

ask() { local v; read -r -p "$1 [$2]: " v; echo "${v:-$2}"; }

[ -n "$PROFILE_ARG" ] || PROFILE_ARG=$(ask "AWS profile (blank = default credentials)" "")
[ -z "$PROFILE_ARG" ] || export AWS_PROFILE=$PROFILE_ARG
export AWS_PAGER=""
[ -n "$REGION" ] || REGION=$(ask "Identity Center region" "us-east-1")
export AWS_DEFAULT_REGION=$REGION

while [ -z "$TEAM" ]; do read -r -p "Team name (for example nova): " TEAM; done
TEAM_LC=$(echo "$TEAM" | tr '[:upper:]' '[:lower:]')
[ -n "$PSNAME" ]   || PSNAME=$(ask "Permission set name" "${TEAM}-Cluster-ns-access")
[ -n "$GROUP" ]    || GROUP=$(ask "Identity Center group" "${TEAM_LC}-team")
[ -n "$DURATION" ] || DURATION=$(ask "Session duration" "PT8H")

read -r INSTANCE_ARN STORE_ID < <(aws sso-admin list-instances --query "Instances[0].[InstanceArn,IdentityStoreId]" --output text)

if [ -z "$ACCOUNTS" ]; then
  ACCOUNTS=$(aws organizations list-accounts --query "Accounts[?Status=='ACTIVE'].Id" --output text | tr '\t' ',')
  ACCOUNTS=$(ask "Accounts (comma separated; default = every active account)" "$ACCOUNTS")
fi

# Permission set: reuse it if the name exists.
PS_ARN=""
for arn in $(aws sso-admin list-permission-sets --instance-arn "$INSTANCE_ARN" --query "PermissionSets[]" --output text); do
  name=$(aws sso-admin describe-permission-set --instance-arn "$INSTANCE_ARN" --permission-set-arn "$arn" --query "PermissionSet.Name" --output text)
  [ "$name" = "$PSNAME" ] && PS_ARN=$arn && break
done
if [ -z "$PS_ARN" ]; then
  PS_ARN=$(aws sso-admin create-permission-set --instance-arn "$INSTANCE_ARN" --name "$PSNAME" \
    --description "Cluster access for the $TEAM team (namespace access is set in EKS RBAC)" \
    --session-duration "$DURATION" --query "PermissionSet.PermissionSetArn" --output text)
  echo "Created permission set $PSNAME"
else
  echo "Permission set $PSNAME already exists; updating its policy."
fi

POLICY='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["eks:List*","eks:Describe*","eks:AccessKubernetesApi"],"Resource":"*"}]}'
aws sso-admin put-inline-policy-to-permission-set --instance-arn "$INSTANCE_ARN" --permission-set-arn "$PS_ARN" --inline-policy "$POLICY"

# Group: reuse it if the name exists.
GROUP_ID=$(aws identitystore get-group-id --identity-store-id "$STORE_ID" \
  --alternate-identifier "UniqueAttribute={AttributePath=displayName,AttributeValue=$GROUP}" \
  --query GroupId --output text 2>/dev/null || true)
if [ -z "$GROUP_ID" ] || [ "$GROUP_ID" = "None" ]; then
  GROUP_ID=$(aws identitystore create-group --identity-store-id "$STORE_ID" --display-name "$GROUP" \
    --description "$TEAM team" --query GroupId --output text)
  echo "Created group $GROUP"
fi

if [ -z "$USERS" ] && [ -t 0 ]; then
  echo "Identity Center users:"
  aws identitystore list-users --identity-store-id "$STORE_ID" --query "Users[].UserName" --output text | tr '\t' '\n' | sed 's/^/  /'
  USERS=$(ask "Users to add to $GROUP (Identity Center user names, comma separated; type none to skip)" "none")
fi
IFS=',' read -ra USER_LIST <<< "$USERS"
for u in "${USER_LIST[@]}"; do
  u=$(echo "$u" | tr -d ' ')
  case "${u,,}" in ""|none) continue ;; esac
  uid=$(aws identitystore get-user-id --identity-store-id "$STORE_ID" \
    --alternate-identifier "UniqueAttribute={AttributePath=userName,AttributeValue=$u}" \
    --query UserId --output text 2>/dev/null || true)
  if [ -z "$uid" ] || [ "$uid" = "None" ]; then echo "  user $u not found, skipped"; continue; fi
  if aws identitystore create-group-membership --identity-store-id "$STORE_ID" --group-id "$GROUP_ID" \
      --member-id "UserId=$uid" >/dev/null 2>&1; then echo "  added $u to $GROUP"; else echo "  $u is already in $GROUP (or could not be added)"; fi
done

# Groups that get the permission set: the team group plus any extra existing groups.
PRINCIPAL_IDS=("$GROUP_ID")
if [ -z "$EXTRA_GROUPS" ] && [ -t 0 ]; then
  EXTRA_GROUPS=$(ask "Other existing groups to assign too (comma separated; type none to skip)" "none")
fi
IFS=',' read -ra XG <<< "$EXTRA_GROUPS"
for g in "${XG[@]}"; do
  g=$(echo "$g" | sed 's/^ *//;s/ *$//')
  case "${g,,}" in ""|none) continue ;; esac
  gid=$(aws identitystore get-group-id --identity-store-id "$STORE_ID" \
    --alternate-identifier "UniqueAttribute={AttributePath=displayName,AttributeValue=$g}" \
    --query GroupId --output text 2>/dev/null || true)
  if [ -z "$gid" ] || [ "$gid" = "None" ]; then echo "  group $g not found, skipped"; else PRINCIPAL_IDS+=("$gid"); fi
done

# Assign the groups to every account. Existing assignments are skipped by the API.
IFS=',' read -ra ACCT_LIST <<< "$ACCOUNTS"
for acct in "${ACCT_LIST[@]}"; do
  acct=$(echo "$acct" | tr -d ' ')
  for pid in "${PRINCIPAL_IDS[@]}"; do
    req=$(aws sso-admin create-account-assignment --instance-arn "$INSTANCE_ARN" --target-id "$acct" --target-type AWS_ACCOUNT \
      --permission-set-arn "$PS_ARN" --principal-type GROUP --principal-id "$pid" \
      --query "AccountAssignmentCreationStatus.RequestId" --output text)
    for _ in $(seq 1 30); do
      status=$(aws sso-admin describe-account-assignment-creation-status --instance-arn "$INSTANCE_ARN" \
        --account-assignment-creation-request-id "$req" --query "AccountAssignmentCreationStatus.Status" --output text)
      [ "$status" != "IN_PROGRESS" ] && break
      sleep 2
    done
    echo "  $acct ($pid): $status"
  done
done

cat <<EOF

Done. In each account, the role is named AWSReservedSSO_${PSNAME}_<suffix> (the suffix is generated
per account once it is provisioned). To give $TEAM access in a cluster:
  1. Add the role ARN (arn:aws:iam::<account>:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_${PSNAME}_<suffix>)
     to eks_access_principals in deployments/<account>/base.yaml.
  2. Add an access entry for it with kubernetes_groups: [${TEAM_LC}-team], and a Role/RoleBinding for that
     group in the namespaces the team owns (see nova-team and nova-admin in env.yaml).
EOF
