# ArgoCD and AWX sign-in with IAM Identity Center (md-preproduction dev)

How ArgoCD and AWX on the dev EKS cluster are wired to AWS IAM Identity Center
SAML applications, what lives where in this repo, and how to repeat the setup.

- Account: `md-preproduction` (533267408704), region `us-east-1`
- Identity Center lives in the management account (485147667400)
- Hostnames: `argocd.dev.titancoretech.net`, `awx.dev.titancoretech.net`
- Config entry point: `deployments/md-preprod/dev/env.yaml`

## What is in the repo

| File | Purpose |
|---|---|
| `deployments/md-preprod/dev/env.yaml` | `eks_addons`: ArgoCD `sso` block and `awx_operator` block |
| `policies/argocd-identity-center-idp.yaml` | ArgoCD IdP `sso_url` and `sso_issuer` (loaded by `argocd.sso.idp_file`) |
| `policies/argocd-identity-center-signing-cert.pem` | ArgoCD-mdpp signing certificate (public) |
| `policies/argocd-rbac-policy.csv` | ArgoCD RBAC, one line per user email |
| `policies/awx-values.yaml` | Environment-neutral AWX operator values |
| `policies/awx-identity-center-idp.yaml` | Identity Center IdP entry for AWX SAML |
| `policies/karpenter/md-preproduction-dev-nodepool.yaml` | NodePool that AWX must target |
| `policies/nova-secrets.yaml`, `policies/healthpath-secrets.yaml` | Secrets Manager read policies for team service accounts (`nova-secrets` uses `[[placeholders]]`) |
| `scripts/set-awx-saml-secret.sh`/`.ps1` | Creates the AWX SAML key pair in Secrets Manager |
| `scripts/create-app-team-access.sh`/`.ps1` | Creates an app team's IdC permission set, group and assignments |

`[[placeholders]]` are not rendered inside files loaded through `values` or
`idp_file`, so those files use literal hostnames and the literal nodepool name.
Inline keys under `argocd.sso` win over `idp_file`.

Never commit the AWX SP private key (`awx-sp.key`).

## Identity Center limits to know

- Custom SAML 2.0 applications cannot be created through the API
  (`aws sso-admin create-application` fails), so create them in the console.
- Identity Center SAML cannot send group claims. ArgoCD access is therefore
  granted per user email, with `rbac_default_policy: role:readonly` for others.

## 1. Create the ArgoCD application

IAM Identity Center console (management account) > Applications > Add
application > Add custom SAML 2.0 application. Name it `ArgoCD-mdpp`.

1. Download the IAM Identity Center SAML metadata: copy the sign-in URL and
   issuer URL, and download the certificate (`.pem`).
2. Application ACS URL: `https://argocd.dev.titancoretech.net/api/dex/callback`
3. Application SAML audience: `https://argocd.dev.titancoretech.net/api/dex/callback`
4. Attribute mappings:
   - `Subject` = `${user:email}`, format `emailAddress`
   - `email` = `${user:email}`, format `unspecified`
5. Assign your users or groups to the application.
5a. Set the application start URL to `https://argocd.dev.titancoretech.net`
   (application properties > Application start URL). Without it the
   Identity Center tile starts an IdP-initiated login, which ArgoCD's Dex does
   not support, and sign-in fails with `Bad Request: User session error`.
   With the start URL, the tile opens ArgoCD, which starts the SP-initiated
   flow itself. Custom SAML apps can't be managed by CDK, so this is a console
   setting.
6. Repo updates:
   - Put the sign-in URL in `sso_url` and the issuer in `sso_issuer` in
     `policies/argocd-identity-center-idp.yaml`.
   - Replace `policies/argocd-identity-center-signing-cert.pem` with the
     downloaded certificate.

`env.yaml` references both through `idp_file` and `ca_pem_file`.

### ArgoCD RBAC

Edit `policies/argocd-rbac-policy.csv`. Each user needs the email Identity
Center sends. Current state:

```
g, kbrigthain@gmail.com, role:admin
```

A `role:deployer` role exists (applications get/sync/action, logs get,
projects get). Add users with `g, user@example.com, role:deployer`.

## 2. Create the AWX application

Create a second custom SAML 2.0 application named `AWX-mdpp-2` (the current
dev app; an earlier `AWX-mdpp` app returned "Resource not found" and was
replaced, which is why the name has a suffix).

1. Application ACS URL: `https://awx.dev.titancoretech.net/sso/complete/saml/`
2. Application SAML audience: `https://awx.dev.titancoretech.net`
3. Attribute mappings (match `attr_*` in the values file): `User.Email` =
   `${user:email}`, `User.FirstName` = `${user:givenName}`,
   `User.LastName` = `${user:familyName}`; Subject = `${user:email}`.
4. Set the application's relay state to `idc` and assign users or groups.
   Users sign in from the IdC portal tile; IdC refuses SP-initiated sign-in
   (starting at the AWX URL) with 403. A tile without the relay state, or the
   tile of a replaced app, fails in AWX with an empty `social ''` error.
5. Copy the sign-in URL, issuer and certificate into
   `policies/awx-identity-center-idp.yaml` (`entity_id`, `url`, `x509cert`),
   referenced by `awx_operator.saml_idp_file`. The SP entity ID, org info and
   contacts are derived from `awx_operator.host`, the account name and the
   `Owner` tag, so nothing else is hardcoded.

AWX schedules onto the Karpenter NodePool
`<account_name>-<environment>-nodepool` (`node_selector` and
`postgres_selector` in `policies/awx-values.yaml`). It must equal the NodePool
name in `policies/karpenter/` (`md-preproduction-dev-nodepool` here). A wrong
name leaves AWX pods Pending.

## 3. AWX service-provider key pair (once per account, not in the repo)

AWX needs its own SAML key and certificate. Two pieces create it:

1. The `secrets` section of `env.yaml` makes the `secrets` stack create an empty
   Secrets Manager secret named `<account_name>-<region_prefix>-<environment>-awx-saml-sp`
   (`md-preproduction-use1-dev-awx-saml-sp` here). The stack never holds the key.
2. After that stack is deployed, run the script in `scripts/` once per
   account. It generates the cert and key and stores them in the secret (see
   `deployments/README.md`):

```
./scripts/set-awx-saml-secret.sh -n <secret_name> -H <awx_host> -r <region> [-p <profile>]
./scripts/set-awx-saml-secret.ps1 -Name <secret_name> -AwxHost <awx_host> -Region <region> [-Profile <profile>]
```

`external_secrets` then installs External Secrets and builds the `awx-saml-sp`
Kubernetes Secret from it; AWX starts as soon as the secret has a value.
Rotate by running the script with `-f` / `-Force`; the Kubernetes Secret refreshes
within an hour, then restart the AWX web and task pods.
If the cluster already holds a hand-made `awx-saml-sp` Secret, delete it before
the first sync so External Secrets can own it.
Notes:
- The Identity Center certificate in the values file verifies login responses
  (required). The SP key pair signs AWX's own requests (optional on the
  Identity Center side).
- Identity Center does not need `awx-sp.crt` to issue responses. Upload it to
  the `AWX-mdpp-2` application only if login fails with a signature error.

## 4. AWX admin access

The first SAML login creates a normal user. Promote an admin with
`awx-manage promote_admin <user>` or `awx-manage createsuperuser`, or add a
`SOCIAL_AUTH_SAML_USER_FLAGS_BY_ATTR` setting. Team and org mapping is set in
the AWX UI.

## 5. Validate

```
python -m pytest tests/unit/test_eks_addons_stack.py -q
```

These tests render the ArgoCD and AWX Helm values and check the SAML wiring and
the nodepool selector. They do not prove sign-in works; they only check that
the files load and render. After deploy, sign in to both through Identity
Center, from the IdC portal tile (`https://<identity-store-id>.awsapps.com/start`).

## 6. Adding users

- **ArgoCD:** assign the user to the `ArgoCD-mdpp` application (console, or
  `aws sso-admin create-application-assignment` with the application ARN,
  principal id and `--principal-type USER`; run it in the management account).
  No CSV change is needed for read-only access: users not listed in
  `policies/argocd-rbac-policy.csv` get `rbac_default_policy` (`role:readonly`).
  Add a `g, <email>, role:admin|role:deployer` line only for more access.
- **AWX:** assign the user or group to `AWX-mdpp-2`. The first sign-in creates the AWX user
  as a normal member of the `Default` organization (no other permissions). To make someone a
  system administrator, add their email to `policies/awx-admins.yaml` (referenced by
  `awx_operator.saml_admins_file` in `env.yaml`) and deploy;
  the flag is applied at every sign-in (and removed when they are taken off the list). Roles
  for everyone else (teams, job templates, inventories) are granted inside AWX. Permission
  changes can take a minute to show; sign out and back in.

## 7. App-team cluster access (nova, healthpath)

Teams get namespace-scoped access through Identity Center permission sets:

1. Run `scripts/create-app-team-access.sh` (or `.ps1`) once per team; it creates
   the permission set, the IdC group and the account assignments. Details are
   in `deployments/README.md`.
2. In `deployments/md-preprod/base.yaml`, add `<team>-team: sso:<PermissionSet>`
   under `eks_access_principals`. The role ARN is looked up at deploy time, so no
   ARN or suffix is stored. The lookup needs exactly one role named
   `AWSReservedSSO_<PermissionSet>_<16 hex>` in the cluster's account, so the
   permission set must be assigned to that account first.
3. In `env.yaml`, add an access entry with `kubernetes_groups: [<team>-team]` and
   a Role/RoleBinding for that group in the team's namespace.
4. The shared ClusterRole `eks-console-namespaces` (bound to every team group by
   `team-console-namespaces`) gives teams **read-only** access to cluster-wide
   objects so the EKS console Overview and Compute tabs load (namespaces, nodes,
   pods, services, events, PVs/PVCs, workloads, jobs, ingresses, storage classes
   and metrics). Secrets and ConfigMaps are not included. Teams can change
   things only in their own namespace.
5. Secrets Manager access for a team's pods uses a service account in
   `env.yaml` with `identity: pod_identity` and `policy: policies/<team>-secrets.yaml`.
   Policy files under `policies/` that are loaded through a service account's
   `policy` are rendered, so they can use `[[account_id]]`, `[[region]]`,
   `[[account_name]]`, `[[region_prefix]]` and `[[environment]]` instead of
   hard-coded values (see `policies/nova-secrets.yaml`).

## 8. Troubleshooting AWX sign-in

| Symptom | Cause | Fix |
|---|---|---|
| "Resource not found" | The IdC app is broken or the ACS URL is wrong | Create a new app, update `policies/awx-identity-center-idp.yaml` and redeploy |
| "No access" after starting at the AWX URL | IdC refuses SP-initiated requests with 403 | Sign in from the IdC portal tile instead |
| AWX log `social ''`, then back to the login page | Relay state missing, attribute mappings missing, or the tile of an old app whose certificate AWX no longer trusts | Set relay state `idc`, add the four attribute mappings, use the current app's tile |
| Tile still shows an old app | Custom SAML apps can't be deleted or disabled by API | Remove old apps in the console |

To see where a sign-in stops, compare CloudTrail `Federate` events (the
successful one carries `app-id ins-<application id>`; CloudTrail lags 5-15
minutes) with `kubectl logs -n awx deploy/awx-web -c awx-web`, where a
`POST /sso/complete/saml/` means IdC sent the assertion.

## 9. Clean-up checklist

- Remove the duplicate or unused Identity Center apps (the old `AWX-mdpp`,
  "ArgocCD", "ArgoCD Dev", empty "Custom SAML 2.0 application") in the console so
  only `ArgoCD-mdpp` and `AWX-mdpp-2` remain.
- Add more users to `policies/argocd-rbac-policy.csv` as needed.
- Certificates expire in 2031; update the files above before then.

## What was found and changed during review

- The AWX `node_selector` and `postgres_selector` pointed at NodePool `default`;
  corrected to `md-preproduction-dev-nodepool`, and unit tests updated.
- AWX had no SSO; the SAML `extra_settings` block was added.
- ArgoCD RBAC had a single admin; a `role:deployer` role was added.
- ArgoCD was pointed at the new `ArgoCD-mdpp` application and its certificate.
- Identity Center values for both apps were moved into external files
  (`idp_file` option added for ArgoCD).
