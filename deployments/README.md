# Deployments

## New account or environment: AWX SAML key (run once)

AWX sign-in through IAM Identity Center needs a service-provider key pair that is
not stored in the repo. The `secrets` stack creates an empty Secrets Manager secret
for it (`secrets` in `env.yaml`); you fill it once with a script. The deployment
(`external_secrets` in `env.yaml`) copies it into the cluster as the `awx-saml-sp`
Secret, and AWX does not finish starting until the secret has a value.

1. Deploy the `secrets` stack (it is in the workflow's stack list).
2. Run the script from `deployments/scripts/` (`set-awx-saml-secret.sh` or `.ps1`) with credentials for the target account. The secret name is
   `<account_name>-<region_prefix>-<environment>-awx-saml-sp`.

Linux / macOS / WSL:

```
./deployments/scripts/set-awx-saml-secret.sh -n <secret_name> -H <awx_host> -r <region> [-p <aws_profile>]
```

PowerShell 7+:

```
./deployments/scripts/set-awx-saml-secret.ps1 -Name <secret_name> -AwxHost <awx_host> -Region <region> [-Profile <aws_profile>]
```

Example for md-preproduction dev:

```
./deployments/scripts/set-awx-saml-secret.sh -n md-preproduction-use1-dev-awx-saml-sp -H awx.dev.titancoretech.net -r us-east-1 -p admin-mdpp
```

- `<awx_host>` is `awx_operator.host` from `env.yaml`, such as `awx.dev.titancoretech.net`.
- The script refuses to overwrite a secret that already has a key; add `-f` / `-Force` to rotate it.
- It writes the public certificate to `<secret_name>.crt` in the current directory.
  Do not commit it; it is only needed if Identity Center asks for it.
- After rotating, restart the AWX web and task pods once the Secret refreshes.

See `docs/argocd-awx-identity-center-sso.md` for the rest of the SSO setup.
