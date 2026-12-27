# AWX configuration as code

Creates AWX organizations, teams, credentials, projects, inventories, hosts, job templates
and schedules from one vars file, so nothing is clicked by hand. Every task is idempotent:
rerun it after editing the vars file and only the changes are applied.

| File | Purpose |
|---|---|
| `awx-config.yml` | Playbook using the `awx.awx` collection |
| `vars/mdpp-dev.yml` | The objects to create (edit this) |
| `requirements.yml` | Installs the `awx.awx` collection |
| `run.sh` | Logs in and runs the playbook |

## Run it

Requires `ansible`, and `kubectl` access to the cluster:

```bash
pip install ansible
aws eks update-kubeconfig --name md-preproduction-use1-dev-main-cluster --region us-east-1 --profile admin-mdpp
export GIT_TOKEN=<github token>     # only if a credential in the vars file uses it
./deployments/awx/run.sh            # add -h <host> or -v <vars file> to override
```

`run.sh` signs in as the local `admin` user, whose password it reads from the
`awx-admin-password` secret. This works while SAML sign-in is being fixed. To use a token
instead, create one in AWX (Users, your user, Tokens) and export `CONTROLLER_OAUTH_TOKEN`.

## Adding objects

Add entries to `vars/mdpp-dev.yml`; objects refer to each other by name. Keep secrets out of
the file: use `"{{ lookup('env', 'NAME') }}"` as in the `github-token` credential.
Copy the vars file (for example `vars/mdpp-prod.yml`) for another environment and pass it with `-v`.
To capture a setup made in the UI, use `awx export` (`pip install awxkit`).
