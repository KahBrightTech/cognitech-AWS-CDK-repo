# Prerequisites for ArgoCD and AWX (do these before deploying)

Read this before enabling `argocd` or `awx_operator` under `eks_addons` in an
environment's `env.yaml`. Steps marked **console** cannot be done in CDK.
Full detail and the reasoning are in `docs/argocd-awx-identity-center-sso.md`.

## Both apps

| Prerequisite | Why |
|---|---|
| EKS cluster, Karpenter NodePool and the `eks` stack deployed from the same environment | Add-ons deploy inside the EKS stack |
| A certificate and DNS zone for `*.<environment>.<domain_name>` (the `certificates` section) | The ArgoCD and AWX hostnames use it |
| IAM Identity Center enabled, with users or groups to assign (Identity Center lives in the management account) | Sign-in is through IdC SAML apps |
| Console access to the Identity Center management account | Custom SAML 2.0 apps cannot be created by API or CDK |
| Hostnames chosen: `argocd.<environment>.<domain>` and `awx.<environment>.<domain>` | They go into the SAML ACS URLs and audiences |

Identity Center SAML cannot send group claims, so access is granted per user
email, not per group.

## ArgoCD

1. **console:** IdC > Applications > Add custom SAML 2.0 application (`ArgoCD-<env>`).
   - ACS URL and audience: `https://argocd.<environment>.<domain>/api/dex/callback`
   - Attribute mappings: `Subject` = `${user:email}` (format `emailAddress`), `email` = `${user:email}`.
   - Application start URL: `https://argocd.<environment>.<domain>` (without it sign-in fails with `Bad Request: User session error`).
   - Assign users or groups.
2. Put the IdC sign-in URL and issuer in `policies/argocd-identity-center-idp.yaml`
   and the downloaded certificate in `policies/argocd-identity-center-signing-cert.pem`.
3. Add each user's IdC email to `policies/argocd-rbac-policy.csv`
   (`g, user@example.com, role:admin` or `role:deployer`).
4. Check that `argocd.sso` in `env.yaml` points at those files.

## AWX

1. **console:** create a second custom SAML 2.0 application (`AWX-<env>`).
   - ACS URL: `https://awx.<environment>.<domain>/sso/complete/saml/`
   - Audience: `https://awx.<environment>.<domain>`
   - Attribute mappings: `Subject` = `${user:email}`, `User.Email` = `${user:email}`, `User.FirstName` = `${user:givenName}`, `User.LastName` = `${user:familyName}`.
   - Relay state (application properties): `idc`. Without it AWX rejects tile sign-ins.
   - Assign users or groups.
   - Sign in from the IdC portal tile. Starting at the AWX URL (SP-initiated) is refused by IdC with 403.
   - Custom SAML apps can't be deleted or disabled through the API; remove replaced apps in the console so old tiles can't be used.
2. Put the IdC sign-in URL, issuer and certificate in `policies/awx-identity-center-idp.yaml`.
3. Make `node_selector` and `postgres_selector` in `policies/awx-values.yaml`
   equal the Karpenter NodePool name in `policies/karpenter/`
   (`<account_name>-<environment>-nodepool`). A mismatch leaves AWX pods Pending.
4. Keep the `secrets` entry (`awx-saml-sp`) and the `external_secrets` block in `env.yaml`.
5. After the `secrets` stack is deployed, create the AWX SAML key once per account:
   see `deployments/README.md` and the scripts `scripts/set-awx-saml-secret.sh` / `.ps1`.
   AWX stays in `ContainerCreating` until the secret has a value.

## Users and teams

- **ArgoCD users:** assign them to the ArgoCD app in IdC. They get read-only
  access by default; add a line to `policies/argocd-rbac-policy.csv` only for
  `role:admin` or `role:deployer`.
- **AWX users:** assign them to the AWX app in IdC; the first sign-in creates the user.
- **App teams (namespace access):** run `scripts/create-app-team-access.sh`/`.ps1`,
  then add `<team>-team: sso:<PermissionSet>` to `eks_access_principals` in
  `base.yaml`, an access entry and a Role/RoleBinding in `env.yaml`. See
  `docs/argocd-awx-identity-center-sso.md` sections 6 and 7.
- **Team secrets:** a service account with `identity: pod_identity` and
  `policy: policies/<team>-secrets.yaml`; the policy file may use `[[placeholders]]`.

## Deploy order

1. Complete the console steps and file edits above and commit them.
2. Deploy the base stacks (network, security, iam, certificates, key-pairs).
3. Deploy the `secrets` stack, then run the AWX secret script from the repo root:
   `scripts/set-awx-saml-secret.sh` (Linux, macOS, WSL) or
   `scripts/set-awx-saml-secret.ps1` (PowerShell 7+). Arguments and an
   example are in `deployments/README.md`.
4. Deploy the `eks` stack (installs External Secrets, ArgoCD and AWX).
5. Sign in to both through the IdC portal tiles. The first AWX SAML login
   creates a normal user; promote an admin with `awx-manage promote_admin <user>`.
   If AWX sign-in fails, see the troubleshooting table in
   `docs/argocd-awx-identity-center-sso.md`.

## Checks before you deploy

- `python -m pytest tests/unit/test_eks_addons_stack.py -q` renders the ArgoCD and AWX values and checks the SAML wiring and nodepool selector.
- `[[placeholders]]` are not rendered inside `values`, `idp_file` or similar files, so those files use literal hostnames and names.
- Never commit the AWX SP private key.
