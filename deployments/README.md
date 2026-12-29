# Deployments

## New account or environment: AWX SAML key (run once)

AWX sign-in through IAM Identity Center needs a service-provider key pair that is
not stored in the repo. The `secrets` stack creates an empty Secrets Manager secret
for it (`secrets` in `env.yaml`); you fill it once with a script. The deployment
(`external_secrets` in `env.yaml`) copies it into the cluster as the `awx-saml-sp`
Secret, and AWX does not finish starting until the secret has a value.

1. Deploy the `secrets` stack (it is in the workflow's stack list).
2. Run the script from `scripts/` (`set-awx-saml-secret.sh` or `.ps1`) with credentials for the target account. The secret name is
   `<account_name>-<region_prefix>-<environment>-awx-saml-sp`.

Run it with no arguments and answer the prompts. Each prompt shows a default in
brackets; press Enter to accept it:

```
./scripts/set-awx-saml-secret.sh      # Linux, macOS, WSL
./scripts/set-awx-saml-secret.ps1     # PowerShell 7+
```

| Prompt | Default |
|---|---|
| AWS profile | `AWS_PROFILE`, else blank (default credentials) |
| AWS region | `AWS_REGION`, else the profile's region, else `us-east-1` |
| Secret name | the secret ending in `-awx-saml-sp` found in that region (you pick if several) |
| AWX host | `AWX_HOST`, else `awx.dev.titancoretech.net` (change it for other environments) |

Flags skip the matching prompt: `-p` profile, `-r` region, `-n` secret name, `-H` host,
`-f` replace without asking (PowerShell: `-Profile -Region -Name -AwxHost -Force`).
- The AWX host is `awx_operator.host` from `env.yaml`, such as `awx.dev.titancoretech.net`.
- If the secret already has a key, the script asks before replacing it (`-f` / `-Force` skips the question).
- It writes the public certificate to `<secret_name>.crt` in the current directory.
  Do not commit it; it is only needed if Identity Center asks for it.
- After rotating, restart the AWX web and task pods once the Secret refreshes.

See `docs/argocd-awx-identity-center-sso.md` for the rest of the SSO setup.

## App-team access roles (Identity Center)

`scripts/create-app-team-access.sh` (or `.ps1`) creates a role like nova's
`App-team-Cluster-ns-access`: a permission set with EKS read access, an Identity Center group,
and an assignment of that group to every active account in the organization. It prompts for team
name, permission set, group, accounts and session length (defaults shown); flags
`-t -g -n -a -d -u -G -p -r` (PowerShell: `-Team -Group -PermissionSet -Accounts -Duration -Users -ExtraGroups -Profile -Region`)
skip the prompts. `-u` adds Identity Center users (by user name) to the team group, and `-G` also assigns other existing groups to the permission set. Run it with management-account credentials. It is safe to rerun.

It only creates the role and assignments. To give the team namespace access in a cluster, add the
permission set to `eks_access_principals` in `base.yaml` as `<team>-team: sso:<PermissionSet>` (the role ARN is looked up at deploy time, so no ARN or suffix is needed), an access entry with
`kubernetes_groups: [<team>-team]`, and a Role/RoleBinding for that group in `env.yaml`.
