# cognitech-AWS-CDK-repo

AWS infrastructure built with the AWS CDK (Python).

Resources follow the same naming convention and common-tag model as the
[Terraform modules](../Cognitech-terraform-iac-modules), so both estates look
the same in the console.

**What it builds today:** one VPC per environment with an internet gateway and
public subnets, and optionally private subnets with NAT gateways and Elastic IPs.
You choose how many availability zones.

---

## Quick start

Run these once, from the repo root, to get a working toolchain:

```bash
# WSL / Linux
python3 -m venv .venv-linux
source .venv-linux/bin/activate
pip install -r requirements-dev.txt
npm install -g aws-cdk@2

pytest -q
cdk ls --context env=dev
```

### What each command does

| Command                             | What it does                                                                 |
| ----------------------------------- | ---------------------------------------------------------------------------- |
| `python3 -m venv .venv-linux`       | Creates an isolated Python environment in `.venv-linux/`. Run once.          |
| `source .venv-linux/bin/activate`   | Activates it for the current shell. **Required before every `cdk` command.** |
| `pip install -r requirements-dev.txt` | Installs `aws-cdk-lib`, `constructs`, `PyYAML` and `pytest` into the venv.  |
| `npm install -g aws-cdk@2`          | Installs the `cdk` command-line tool. Separate from the Python library.      |
| `pytest -q`                         | Runs the unit tests against the synthesized CloudFormation template.         |
| `cdk ls --context env=dev`          | Lists the stacks for the `dev` environment. Proves the config parses.        |

**`python3 -m venv .venv-linux`** builds the environment in a folder called
`.venv-linux`. The name is arbitrary but it is the one in `.gitignore` and in
`.vscode/settings.json`, so keep it. A venv built on Windows cannot be used from
WSL and vice versa — that is why there is a separate `.venv-win` for the editor.

**`source .venv-linux/bin/activate`** is the step people miss. `cdk.json` runs the
app with `python app.py`, and Ubuntu only ships `python3`, so without an activated
venv the CLI fails with:

```
/bin/sh: 1: python: not found
Subprocess exited with error 127
```

Your prompt should start with `(.venv-linux)` once it is active. Check with:

```bash
which python && python --version      # must resolve inside .venv-linux
```

A prefix like `(admin-mdpp)` is an AWS profile, not a virtual environment.
Deactivate with `deactivate`. You need to re-activate in every new terminal.

**`pip install -r requirements-dev.txt`** pulls in `requirements.txt` (the runtime
libraries) plus `pytest`. Use `requirements.txt` alone if you only want to deploy
and not run tests. Re-run it whenever either file changes.

**`npm install -g aws-cdk@2`** installs the CLI that provides `cdk ls`, `synth`,
`diff`, `deploy` and `bootstrap`. It is versioned independently of the
`aws-cdk-lib` pinned in `requirements.txt`; re-run it when the CLI reports a newer
version. Node 20 still works but is deprecated — the CLI warns that the AWS SDK
will require Node 22+ from January 2027, so upgrade when convenient:

```bash
nvm install 22 && nvm use 22 && npm install -g aws-cdk@2
```

**`pytest -q`** synthesizes each stack in memory and asserts against the resulting
template — no AWS account or credentials needed. 37 tests cover naming, tagging,
AZ counts and the NAT-gateway rules.

**`cdk ls --context env=dev`** reads the merged `md-preprod/dev` configuration and prints the
stack names it would create. It is the fastest way to confirm a config change is
valid, and it also needs no credentials:

```
int-production-use1-dev-network
```

---

## Layout

```
app.py                                  entrypoint: picks an environment, builds the stacks
cdk.json
pyproject.toml                          pytest config (puts src/ on the path)

src/cognitech_cdk/
  common/
    config.py                           Common: naming + tags, mirrors the Terraform object
    environment.py                      loads legacy or account-grouped YAML with defaults
    schema.py                           shared YAML validators
    documents.py                        repo-relative YAML/JSON files and [[placeholders]]
  constructs/
    network.py                          Network: VPC, IGW, subnets, NAT gateways, EIPs
    security.py                         SecurityGroups: groups and the rules between them
    iam.py                              Iam: roles, policies, users and EC2 instance profiles
    lookups.py                          deploy-time lookups (hosted zones, SSO roles)
    <family>.py                         one module per Tenant-account family (see below)
  stacks/
    base.py                             EnvironmentStack: tags, names and exports
    network_stack.py                    NetworkStack: tags, construct, outputs
    security_stack.py                   SecurityStack: security groups, one export per group
    iam_stack.py                        IamStack: roles, profiles, names and ARN exports
    <family>_stack.py                   one stack per Tenant-account family (see below)

deployments/
  md-preprod/
    base.yaml                           account-level defaults
    dev/env.yaml                        environment-specific overrides and resources
  prod/env.yaml                         legacy layout remains supported

tests/unit/
.github/workflows/
  deploy-primary-mdpp-dev.yml           deploy dev into md-preproduction
  pr.yml                                tests + synth on every PR
  sync-stack-choices.yml                regenerates the stack dropdown from `cdk list`
scripts/create_github_oidc_roles.sh     one-time AWS setup for the pipeline
scripts/sync_stack_choices.py           writes that dropdown into the deploy workflows
```

**Constructs** are reusable building blocks. **Stacks** group constructs into one
deployable CloudFormation stack. A construct is not deployable on its own.

### Resources you did not ask for

A deployed stack contains a few things that are not in `env.yaml`:

| Resource                        | Where it comes from                                       |
| ------------------------------- | --------------------------------------------------------- |
| `Custom::VpcRestrictDefaultSG`  | the `restrictDefaultSecurityGroup` feature flag — see below |
| `AWS::Lambda::Function`         | the handler backing that custom resource                   |
| `AWS::IAM::Role`                | the execution role for that Lambda                         |
| `AWS::CDK::Metadata`            | CDK's version marker, added to every stack                 |

**`Custom::VpcRestrictDefaultSG`.** AWS creates a *default security group* with
every VPC. You do not declare it, CloudFormation will not delete it, and out of
the box it allows all traffic between its members plus all outbound.

The flag in `cdk.json` makes CDK strip every ingress and egress rule from it at
deploy time:

```json
"@aws-cdk/aws-ec2:restrictDefaultSecurityGroup": true
```

That is a compliance control — an open default security group is flagged by CIS
AWS Foundations 5.3, the AWS Config rule `vpc-default-security-group-closed`, and
most PCI/HIPAA audits. The Lambda and its role exist only to make that one API
call; they run at create/update/delete and cost nothing at rest.

The practical effect is that anything launched **without** an explicit security
group gets no connectivity, which is the point — it fails loudly instead of
silently inheriting an open group.

To turn it off, set the flag to `false` and redeploy; the three resources go
away. Note that CDK does **not** restore the original rules, so the default
security group stays closed and you would re-open it by hand.

---

## Configuring an environment

Both deployment layouts are supported:

- Legacy: `deployments/<environment>/env.yaml` is self-contained.
- Account-grouped: `deployments/<account>/base.yaml` supplies defaults for
  `deployments/<account>/<environment>/env.yaml`. The base file is optional
  when an environment supplies all required values itself.

Dev now uses `deployments/md-preprod/base.yaml` and
`deployments/md-preprod/dev/env.yaml`; prod remains unchanged.
The following is an example of a complete legacy configuration:

```yaml
account_id: "111122223333"
region: us-east-1

common:
  account_name: int-production
  region_prefix: use1
  global: false
  account_name_abr: intprod     # short form for ALBs/target groups (32-char cap)
  environment_abr: dev
  tags:
    Build-method: aws-cdk
    Environment: development
    ManagedBy: aws-cdk/cognitech-AWS-CDK-repo
    Owner: kbrigthain@gmail.com
    Compliance: hippaa

network:
  name: dev
  cidr_block: 10.20.0.0/16
  azs: 2
  private_subnets: false

security_groups:             # optional, see below
- name: eks-nodes
  description: EKS worker nodes
  ingress:
  - description: Node to node
    source: eks-nodes
    protocol: all
```

### Account defaults and overrides

Put shared `account_id`, `region`, `common` and tags in the account's
`base.yaml`. Dev's base includes its existing development defaults. Other
environments in the same account should override environment-specific values:

```yaml
# deployments/md-preprod/qa/env.yaml
common:
  environment_abr: qa
  tags:
    Environment: quality-assurance
network:
  name: qa
  cidr_block: 10.40.0.0/16
  azs: 2
```

Merge order is **account base, then environment**. Mappings merge recursively,
so overriding `common.tags.Environment` keeps the other inherited tags.
Scalars, lists and explicit `null` replace the corresponding default; lists
are not concatenated or merged by name. For example, `s3_buckets: []` clears
inherited buckets. An empty mapping does not clear inherited mapping keys.
Required fields and tags are validated after merging.

Select this example with `ENV=md-preprod/qa` or
`--context env=md-preprod/qa`. Short names such as `ENV=dev` still work when
exactly one deployment has that environment name. If multiple accounts have
`dev`, a short selection fails and lists the qualified choices rather than
guessing. Discovery returns canonical names such as `md-preprod/dev` and
legacy names such as `prod`.

The account folder itself is not included in resource names. Generated AWS
names use `common.account_name`, `common.region_prefix` and the actual environment
folder name (`dev`, `qa`, `prod`), not `network.name` or `environment_abr`. Relative
references to policies, manifests and application code remain **repository
root relative**, not base-file or environment-file relative.

Descriptions and resource naming fields can explicitly use deployment placeholders:

```yaml
secret_description: "Private key for the [[account_name]] [[environment]] VPC"
```

Supported values are `account_id`, `account_name`, `account_name_abr` (falls back
to `account_name`), `region`, `region_prefix`, `environment` and `domain_name`
(from optional `common.domain_name`, required when referenced). They resolve
after merging account defaults and environment overrides; `environment` is the
selected folder name. Existing literal values are unchanged.

These built-ins are replaced throughout deployment YAML string values, including
ARNs, domains, file paths and embedded values. Other placeholders remain for
dedicated policy/chart/manifest renderers. Unknown placeholders in resource naming
and description fields fail explicitly. References must resolve to the same
configured names as their resource definitions. Generated physical names still
receive the standard prefix: do not repeat it in configuration names unnecessarily.
Define common naming values literally in the base file, not through recursive
placeholders.

Dev's IAM role ARNs, hosts and Karpenter manifest paths use these variables.
When copying to another account/environment, create the matching manifest files
and DNS/IAM resources; substitution does not create external dependencies.
The `Environment: development` tag remains an explicit human-readable label,
separate from the folder name `dev`. The domain is defined once in the account's
`base.yaml` as `common.domain_name: titancoretech.net`. Certificates, the Route 53
issuer and application hosts reference `[[domain_name]]`; set that base value
for each account (or override it per environment).

### `common`

Mirrors the `common` variable in the Terraform modules:

| Key                  | Required | Purpose                                                 |
| -------------------- | -------- | ------------------------------------------------------- |
| `account_name`     | yes      | First segment of every resource name                    |
| `region_prefix`    | yes      | Second segment, e.g.`use1`                            |
| `tags`             | yes      | Applied to every resource in the stack                  |
| `global`           | no       | Marks global (non-regional) resources; default`false` |
| `account_name_abr` | no       | Short account name for length-capped resources          |
| `environment_abr`  | no       | Short environment name, available to future constructs  |
| `domain_name`      | no       | Account DNS domain exposed as `[[domain_name]]` |

`tags` must include `Build-method`, `Environment`, `ManagedBy`, `Owner` and
`Compliance`. `Name` is rejected there — it is built per resource.

### `network`

| Key                      | Required | Default   | Purpose                                          |
| ------------------------ | -------- | --------- | ------------------------------------------------ |
| `name`                   | yes      | —         | VPC name segment, e.g. `dev`                     |
| `cidr_block`             | yes      | —         | VPC range                                        |
| `azs`                    | no       | `2`       | **1 to 4** availability zones                    |
| `private_subnets`        | no       | `false`   | Add private subnets + NAT gateways + Elastic IPs |
| `nat_gateways`           | no       | one per AZ | Only used when `private_subnets: true`          |
| `public_subnet_cidrs`    | no       | carved    | Exact public ranges, one per AZ, in order        |
| `private_subnet_cidrs`   | no       | carved    | Exact private ranges, one per AZ, in order       |
| `cidr_mask`              | no       | `24`      | Prefix length used when a tier has no CIDRs      |
| `public_subnet_name`     | no       | `public`  | Name segment for the public tier, e.g. `edge`    |
| `private_subnet_name`    | no       | `private` | Name segment for the private tier, e.g. `app`    |

**Public subnets only** — no NAT gateways, no Elastic IPs, nothing billed hourly:

```yaml
network:
  name: dev
  cidr_block: 10.20.0.0/16
  azs: 2
  private_subnets: false
```

**With private subnets** — adds a private subnet per AZ plus NAT gateways:

```yaml
network:
  name: prd
  cidr_block: 10.30.0.0/16
  azs: 3
  private_subnets: true
  nat_gateways: 1      # omit for one per AZ
```

`private_subnets: true` with `nat_gateways: 0` is rejected: those subnets would
have no route out.

The network stack exports the VPC ID as `{stack_name}-vpc-id`, each subnet tier
as a comma-separated list, and each subnet by AZ position:

| Output | Export name |
| ------ | ----------- |
| `VpcId` | `{stack_name}-vpc-id` |
| `PublicSubnetIds` | `{stack_name}-public-subnet-ids` |
| `PublicSubnetPrimaryId` | `{stack_name}-public-subnet-primary-id` |
| `PrivateSubnetIds` | `{stack_name}-private-subnet-ids` |
| `PrivateSubnetPrimaryId` | `{stack_name}-private-subnet-primary-id` |

Additional subnets use `secondary`, `tertiary` and `quaternary`. Private
outputs exist only when `private_subnets: true`.

### Subnet CIDR ranges

You can either name every range, or let them be carved from `cidr_block`.

**Explicit** — one CIDR per AZ, in the same order as the zones. This is the
equivalent of the Terraform module's `primary_cidr_block`, `secondary_cidr_block`
and so on:

```yaml
network:
  name: prd
  cidr_block: 10.30.0.0/16
  azs: 3
  private_subnets: true
  public_subnet_cidrs:
    - 10.30.0.0/20      # us-east-1a, "primary"
    - 10.30.16.0/20     # us-east-1b, "secondary"
    - 10.30.32.0/20     # us-east-1c, "tertiary"
  private_subnet_cidrs:
    - 10.30.64.0/20
    - 10.30.80.0/20
    - 10.30.96.0/20
```

**Carved** — omit a tier and it takes the lowest free `/{cidr_mask}` blocks:

```yaml
network:
  name: dev
  cidr_block: 10.20.0.0/16
  azs: 2
  cidr_mask: 24        # default
```

→ `10.20.0.0/24`, `10.20.1.0/24` for public, then `10.20.2.0/24`, `10.20.3.0/24`
for private if it is enabled.

**Mixed** — you can pin one tier and carve the other. Explicit ranges are
reserved first, so a carved tier never collides with them:

```yaml
  public_subnet_cidrs: [10.20.0.0/24, 10.20.1.0/24]
  # private omitted -> gets 10.20.2.0/24 and 10.20.3.0/24
```

The config is validated at synth time, so mistakes fail before a deploy starts:

| Mistake                                   | Error                                      |
| ----------------------------------------- | ------------------------------------------ |
| Fewer or more CIDRs than `azs`            | `lists 2 CIDRs but azs is 3`               |
| A range outside `cidr_block`              | `subnet CIDR 10.99.0.0/24 is outside the VPC range` |
| Two ranges that overlap                   | `subnet CIDRs ... and ... overlap`         |
| `cidr_mask` too large for the VPC         | `no free /26 block left in 10.20.0.0/24`   |

### Availability zones

`azs` is 1 to 4, derived from `region` and named by position:

| `azs` | Zones                                     | Subnets (public only) | Subnets (with private) |
| ------- | ----------------------------------------- | --------------------- | ---------------------- |
| 1       | `us-east-1a`                            | 1                     | 2                      |
| 2       | `us-east-1a`, `-1b`                   | 2                     | 4                      |
| 3       | `us-east-1a`, `-1b`, `-1c`          | 3                     | 6                      |
| 4       | `us-east-1a`, `-1b`, `-1c`, `-1d` | 4                     | 8                      |

Positions use the Terraform words: `primary`, `secondary`, `tertiary`,
`quaternary`. Zones are written into the template rather than looked up, so
`cdk synth` and the tests need no AWS credentials.

Raising `azs` adds subnets; lowering it **deletes** them. Run `cdk diff` first.

### `security_groups`

Optional. A list of security groups to build for whatever runs in the VPC — a
cluster, a load balancer, a database. Each entry becomes one security group in
its own `SecurityStack`; an environment that lists none gets no such stack.

| Key                   | Required | Default        | Purpose                                     |
| --------------------- | -------- | -------------- | ------------------------------------------- |
| `name`                | yes      | —              | Name segment, e.g. `eks-nodes`              |
| `description`         | no       | generated      | Shown in the console; cannot be changed later |
| `ingress`             | no       | none           | Inbound rules                               |
| `egress`              | no       | allow all out  | Outbound rules; listing any closes the rest |
| `allow_all_outbound`  | no       | see below      | `false` with no `egress` blocks all outbound |
| `tags`                | no       | none           | Extra tags, e.g. `kubernetes.io/cluster/dev` |

Each rule takes:

| Key           | Required | Default   | Purpose                                              |
| ------------- | -------- | --------- | ---------------------------------------------------- |
| `source`      | ingress  | —         | Where the traffic comes from                         |
| `destination` | egress   | —         | Where the traffic goes                               |
| `description` | no       | generated | Shown against the rule in the console                |
| `protocol`    | no       | `tcp`     | `tcp`, `udp`, `icmp` or `all`                        |
| `ports`       | tcp/udp  | —         | `443`, or a range like `30000-32767`                 |

`source` and `destination` are one of:

| Value            | Meaning                                       |
| ---------------- | --------------------------------------------- |
| `eks-nodes`      | another group in this list, or the group itself |
| `10.20.0.0/16`   | an IPv4 range                                 |
| `2600:1f18::/32` | an IPv6 range                                 |
| `sg-0abc123`     | a group that already exists outside this stack |
| `pl-0abc123`     | a prefix list, e.g. an AWS service range      |

A cluster and its nodes referring to each other is the normal case and is safe:
rules between two groups are built as separate resources, so neither has to
exist before the other.

```yaml
security_groups:
- name: eks-cluster
  description: EKS control plane
  ingress:
  - description: Inbound traffic from eks nodes on tcp port 443(HTTPS) to eks cluster
    source: eks-nodes
    ports: 443

- name: eks-nodes
  description: EKS worker nodes
  tags:
    kubernetes.io/cluster/dev: owned
  ingress:
  - description: Inbound traffic from eks nodes on all protocols and ports to eks nodes
    source: eks-nodes          # a group may reference itself
    protocol: all
  - description: Inbound traffic from eks cluster on tcp port 10250(kubelet) to eks nodes
    source: eks-cluster
    ports: 10250
  - description: Inbound traffic from alb on tcp ports 30000-32767(NodePort) to eks nodes
    source: alb
    ports: 30000-32767

- name: alb
  description: Public load balancer in front of the cluster
  ingress:
  - description: Inbound traffic from 0.0.0.0/0 on tcp port 443(HTTPS) to alb
    source: 0.0.0.0/0
    ports: 443
```

Outbound is open unless `egress` is listed, in which case those rules are the
only way out:

```yaml
- name: database
  description: Postgres, no route to the internet
  ingress:
  - description: Inbound traffic from eks nodes on tcp port 5432(PostgreSQL) to database
    source: eks-nodes
    ports: 5432
  egress:
  - description: Outbound traffic to 10.20.0.0/16 on tcp port 5432(PostgreSQL)
    destination: 10.20.0.0/16
    ports: 5432
```

Rule descriptions follow the same canonical format in dev YAML and AWS.
AWS descriptions are derived from the rule's direction, peer, protocol and ports,
without appending free-form purpose text. Ingress includes the destination group;
egress names its destination directly:

```text
Inbound traffic from eks nodes on tcp port 443(HTTPS) to eks cluster
Inbound traffic from eks cluster on tcp port 10250(kubelet) to eks nodes
Outbound traffic to 10.20.0.0/16 on tcp port 5432(PostgreSQL)
```

Configured group keys are displayed with spaces; existing AWS IDs and CIDRs
remain unchanged. Known TCP ports use service labels: `80(HTTP)`, `443(HTTPS)`,
`5432(PostgreSQL)` and `10250(kubelet)`. The Kubernetes NodePort TCP range uses
`ports 30000-32767(NodePort)`; other ports/ranges have no guessed service label.
All-traffic rules say `all protocols and ports`; ICMP rules say `all types and codes`.
The default allow-all IPv4 egress
description follows the same outbound format. CDK's deny-all placeholder is
unchanged when outbound is disabled. Generated descriptions must fit AWS's
255-character limit; an oversized description fails with a request to shorten
the configured group names rather than silently truncating it.

Dev's configured group names include the environment, for example
`md-preproduction-use1-dev-eks-cluster-sg`. Group references in YAML remain
short keys such as `eks-cluster`, not physical names.
Dev also defines `md-preproduction-use1-dev-nlb-sg` with public TCP 80/443
ingress and allows TCP 30000-32767 from that group into `eks-nodes`.
This default group is not attached to a load balancer yet; the existing
load balancer configuration is unchanged.

Mistakes are caught when the config is read, before anything is built: a group
name that is not defined, a repeated group or rule, a port outside 0–65535, a
backwards range, a malformed CIDR, and `allow_all_outbound: true` alongside
`egress` rules that AWS would then ignore.

Each group's ID is exported as `{stack_name}-{name}-sg-id`, and in code a group
is reached by its configured name:

```python
stack.security_groups["eks-nodes"]          # ec2.SecurityGroup
```

The groups live in their own stack, which takes the VPC from the network stack.
CDK turns that into a CloudFormation export/import, so the ordering is enforced
by AWS rather than by you remembering it: the network stack is deployed first,
and it cannot be destroyed while the security stack still imports its VPC.

#### Security groups and EKS

A cluster uses these three group roles. Only two of them are built here;
creating the groups does not attach them to a cluster or its nodes.

| Group                            | Created by          | Attached to                        |
| -------------------------------- | ------------------- | ---------------------------------- |
| `eks-cluster-sg-<cluster>-<id>`  | EKS automatically   | control plane ENIs and, normally, managed node ENIs |
| `eks-cluster` (this config)      | this stack          | control plane ENIs, when passed to the cluster |
| `eks-nodes` (this config)        | this stack          | nodes, when configured in the launch template |

EKS creates its own cluster security group on every cluster and there is no way
to turn that off. By default it allows all traffic from itself and all traffic
outbound. On cluster updates, EKS restores its self-referencing rules and
required tags if removed. You can restrict unrestricted outbound traffic while
preserving required cluster communication; EKS does not restore every rule.

The `eks-cluster` group here is the *additional* group to pass to the cluster as
`resourcesVpcConfig.securityGroupIds`. AWS adds it to the group above rather
than replacing it, and only on the control plane ENIs. Add custom control-plane
rules to this group; a second custom group is unnecessary just to add rules.
Node-level rules belong on `eks-nodes`. If the node launch template specifies
custom security groups, EKS does not automatically attach its cluster security
group to those nodes, so the custom rules must permit the required traffic.

Security group permissions are additive: a restrictive additional group does
not override traffic another attached group allows.

Once `eks-cluster` is attached to the control plane ENIs, rules can use
`source: eks-cluster` to match traffic from those interfaces. The EKS-created
group's ID is only available after cluster creation, so it cannot be a
pre-creation reference in this config.

See [the source documentation](src/cognitech_cdk/sourcecode.md#security-groups-for-eks)
and [AWS's security group requirements](https://docs.aws.amazon.com/eks/latest/userguide/sec-group-reqs.html).

---

### `iam`

Optional. Configures a separate IAM stack for service roles and EC2 instance
profiles. Environments with no roles get no IAM stack; prod is unchanged.

```yaml
iam:
  roles:
  - name: eks-cluster
    description: EKS control plane service role
    assumed_by: eks.amazonaws.com
    managed_policies:
    - AmazonEKSClusterPolicy
  - name: eks-nodes
    description: EKS EC2 worker node role
    assumed_by: ec2.amazonaws.com
    managed_policies:
    - AmazonEKSWorkerNodePolicy
    - AmazonEC2ContainerRegistryPullOnly
    - AmazonEKS_CNI_Policy
  instance_profiles:
  - name: eks-nodes
    role: eks-nodes
```

| Section | Key | Purpose |
| ------- | --- | ------- |
| `roles` | `name` | Required config key; letters/digits, hyphens and underscores |
| `roles` | `assumed_by` | AWS service principal shorthand; use exactly one of this or `trust_policy` |
| `roles` | `trust_policy` | Full IAM trust document or a relative YAML file path |
| `roles` | `description` | Optional description |
| `roles` | `managed_policies` | Optional list of AWS-managed policy names, not ARNs; paths such as `service-role/...` are supported |
| `roles` | `managed_policy_arns` | Optional list of existing managed-policy ARNs, including customer-managed policies |
| `roles` | `custom_policies` | Optional mapping of policy names to IAM permission documents or relative YAML file paths |
| `instance_profiles` | `name` | Required profile config key |
| `instance_profiles` | `role` | Required exact name of an EC2-trusted role in the same `roles` list |

With `assumed_by`, trust is limited to the configured service. With
`trust_policy`, trust is exactly the document supplied; the two fields cannot
be combined, and no extra principal is added. No administrator policies are
attached by default. Unknown fields, malformed entries, duplicate names or
policies, unknown profile roles, and profiles without an explicit EC2
`Allow` / `sts:AssumeRole` service trust statement are rejected.
IAM names include the environment because IAM is account-wide, and complete
names are checked against the 64-character role and 128-character profile limits.

#### Custom permissions and trust

Policies and trust belong to the **role**, never to the instance profile.
An instance profile only carries one EC2-trusted role. All three permission
fields can be combined: `managed_policies` imports AWS-managed policies by
name, `managed_policy_arns` attaches existing policies by ARN, and
`custom_policies` creates named inline policies embedded in the role.

For example, this role uses explicit EC2 trust, attaches a customer-managed
policy and adds an inline S3 permission. Replace the example policy ARN and
bucket with your actual resources before deploying:

```yaml
iam:
  roles:
  - name: app-worker
    trust_policy:
      Version: "2012-10-17"
      Statement:
      - Effect: Allow
        Principal:
          Service: ec2.amazonaws.com
        Action: sts:AssumeRole
    managed_policies:
    - AmazonEKSWorkerNodePolicy
    managed_policy_arns:
    - arn:aws:iam::111122223333:policy/team/CustomWorkerPolicy
    custom_policies:
      ReadAppConfig:
        Version: "2012-10-17"
        Statement:
        - Sid: ReadConfig
          Effect: Allow
          Action:
          - s3:GetObject
          Resource: arn:aws:s3:::example-config-bucket/config/*
          Condition:
            Bool:
              aws:SecureTransport: "true"
  instance_profiles:
  - name: app-worker
    role: app-worker
```

The ARN attachment does **not** create that managed policy; it must already
exist. Inline permissions do not change who can assume the role.

##### Policies in separate YAML files

`trust_policy` and each value in `custom_policies` accept either an embedded
document or a string naming a YAML file. Paths are relative to the repository
root, not the directory containing `env.yaml` or the terminal's working directory. No extra fields
or YAML tags are needed:

```yaml
iam:
  roles:
  - name: app-worker
    trust_policy: policies/ec2-trust.yaml
    custom_policies:
      ReadAppConfig: policies/read-app-config.yaml
  instance_profiles:
  - name: app-worker
    role: app-worker
```

For that example, place the policies in the repository-root `policies/` folder:

```text
deployments/
  dev/
    env.yaml
policies/
  ec2-trust.yaml
  read-app-config.yaml
```

Contents of `policies/ec2-trust.yaml`:

```yaml
Version: "2012-10-17"
Statement:
- Effect: Allow
  Principal:
    Service: ec2.amazonaws.com
  Action: sts:AssumeRole
```

Contents of `policies/read-app-config.yaml` (replace the bucket before use):

```yaml
Version: "2012-10-17"
Statement:
- Effect: Allow
  Action: s3:GetObject
  Resource: arn:aws:s3:::example-config-bucket/config/*
  Condition:
    Bool:
      aws:SecureTransport: "true"
```

Files contain a complete IAM policy document, not an `iam:` or role wrapper.
They are loaded with safe YAML parsing, then validated exactly like embedded
documents. Mixing embedded and file-based permission policies is supported.
`assumed_by` and `trust_policy` remain mutually exclusive, even when trust
comes from a file. File-based permission documents still become **inline IAM
policies** on the role; they do not create customer-managed policies.

The repository includes [a reference permission policy](policies/example-read-config.yaml)
that allows `s3:GetObject` on `example-config-bucket/config/*` over HTTPS.
Dev attaches it to the `eks-nodes` role as `TestReadConfig`. The bucket name is
still an example; replace it in the file to target your resources. The reference is:

```yaml
custom_policies:
  TestReadConfig: policies/example-read-config.yaml
```

For VS Code YAML validation, root-level policy files can start with
`# yaml-language-server: $schema=./iam-policy.schema.json` to use the local
[IAM document schema](policies/iam-policy.schema.json). This overrides
SchemaStore's unrelated Aerleon schema for `policies/**/*.yaml`, which otherwise
reports errors such as `Missing property "terms"`. The directive is a YAML
comment and does not change the policy loaded by CDK; IAM-specific validation
still runs when loading the environment.

Missing/unreadable files, malformed YAML and invalid policy documents fail
configuration loading with the role, policy name (for permissions) and file
path in the error. Only local relative paths are accepted, not absolute paths
or URLs. File contents cannot recursively include other policy files.

Commit the referenced files with the configuration so CI can read them.
The existing dev workflow watches `deployments/md-preprod/dev/`, its account
`base.yaml` and root-level
`policies/`. If you keep shared policies elsewhere, add their paths to
that workflow's push filters too.

For non-EC2 roles, a custom trust document can instead use AWS account/role
principals, federated principals, multiple statements and conditions. For
example, an automation role can use:

```yaml
trust_policy:
  Version: "2012-10-17"
  Statement:
  - Effect: Allow
    Principal:
      AWS: arn:aws:iam::111122223333:role/trusted-automation
    Action: sts:AssumeRole
    Condition:
      StringEquals:
        sts:ExternalId: example-external-id
```

Use this **instead of** `assumed_by`; it is not suitable for an EC2 instance
profile unless the document also explicitly trusts EC2. Use narrowly scoped
principals and conditions, not a wildcard trust principal.

Quote policy version dates so YAML treats them as strings. Documents use IAM
JSON field names (`Statement`, `Effect`, `Action`, `Principal`, `Resource`,
`Condition`); `Statement` can be a single mapping or a nonempty list. Trust
statements require a principal and cannot specify resources; inline permission
statements require resources and cannot specify principals. `Deny` and the
corresponding `Not*` fields are preserved, not silently converted to `Allow`.
Conditions and metadata are preserved. Local validation checks document
structure, not whether AWS accepts every action, condition or referenced
identity. Conditions and deny statements still govern whether EC2 can actually
assume a profile's role.

Dev loads `eks-cluster` trust from
[`policies/eks-cluster-trust.yaml`](policies/eks-cluster-trust.yaml)
and keeps shorthand trust on `eks-nodes`. The node role also attaches
`TestReadConfig` from the example permission-policy file above.
Switching trust formats preserves the role's
logical ID and name.

Dev creates:

| Resource | Name | Usage |
| -------- | ---- | ----- |
| Control-plane role | `md-preproduction-use1-dev-eks-cluster-role` | Pass to the EKS cluster's `role` / `roleArn` |
| Node role | `md-preproduction-use1-dev-eks-nodes-role` | Pass its ARN to a managed node group's `nodeRole` |
| Node instance profile | `md-preproduction-use1-dev-eks-nodes-profile` | Attach to self-managed EC2 worker instances |

For managed node groups, EKS manages the instance profile. Do not specify
`IamInstanceProfile` in their launch templates; supply the node role ARN instead.
The profile created here is for self-managed EC2 workers. Creating the roles and
profile does not create a cluster, node group or EC2 instance.

`AmazonEKS_CNI_Policy` is on the dev node role so the IPv4 VPC CNI can work
without a separate add-on identity. AWS recommends moving this policy to a
dedicated VPC CNI role using IRSA or EKS Pod Identity; remove it from the node
role after that identity is configured. These roles target conventional
EC2-backed EKS, not EKS Auto Mode or Fargate.

The IAM stack has no VPC dependency. A future cluster stack can receive both
the VPC and these roles, letting CDK establish the appropriate dependencies:

```python
iam_stack.iam.roles["eks-cluster"]             # iam.IRole
iam_stack.iam.roles["eks-nodes"]               # iam.IRole
iam_stack.iam.instance_profiles["eks-nodes"]   # iam.CfnInstanceProfile
```

Names and ARNs are exported as `{stack_name}-{name}-role-name`,
`{stack_name}-{name}-role-arn`, `{stack_name}-{name}-profile-name` and
`{stack_name}-{name}-profile-arn`.

Select `md-preproduction-use1-dev-iam` in the deploy workflow, or choose `all`.
Review the diff before deploying permission changes.

See AWS's [cluster IAM role](https://docs.aws.amazon.com/eks/latest/userguide/cluster-iam-role.html)
and [node IAM role](https://docs.aws.amazon.com/eks/latest/userguide/create-node-role.html) guidance.

### Creating and deleting key pairs

Manage key pairs directly in the deployment file; no separate files are needed.
Dev uses the following removal settings:

```yaml
key_pairs:
- name: &eks_node_key_pair eks
  removal_policy: destroy
  create_secret: true
  secret_removal_policy: destroy
  secret_name: *eks_node_key_pair
```

Dev's launch template uses `key_pair: *eks_node_key_pair`. This YAML alias
reuses the value marked by `&eks_node_key_pair`, so renaming `eks` updates
the secret name and launch-template reference automatically. Keep the anchor label unchanged;
only edit its value. Anchors are local to one YAML file and cannot reference
values in an account base file. The secret name can instead be independently configured,
but a key rename must use an unused secret name: its CloudFormation identity also
changes, and CloudFormation creates the replacement before deleting the old secret.
The `destroy` policy does not pre-delete resources to free their names.
Other key references must likewise use the alias or be updated explicitly.

Add an entry and deploy to create a key. Deploy the removal-policy settings
before attempting deletion of an existing key. Remove launch-template references
and deploy the consuming stacks first, then remove the key entry and deploy the
key-pairs stack. If removing the **last** key, explicitly destroy the key-pairs
stack while its configuration still exists; the app omits empty stacks and
`deploy --all` does not delete an omitted stack.

`removal_policy: destroy` allows CloudFormation to delete the key; dev also uses
`secret_removal_policy: destroy` to delete its private-key secret. Use `retain`
instead if manual secret cleanup is preferred. Without the
override, the secret follows `removal_policy`, preserving existing behavior.
Both default to retention when no settings are supplied.

Before recreating the same entry, delete the retained secret or choose an unused
`secret_name`. Secrets pending deletion can reserve their names during the
recovery window. Existing instances keep the original SSH public key; creating
a new key does not update them. Manual deletion in AWS creates CloudFormation
drift and unchanged YAML does not automatically recreate the deleted resource.

### EKS compute configuration

Group worker capacity under `eks[].compute`. This is a YAML configuration block,
not a separate stack:

```yaml
eks:
- name: main
  role: eks-cluster
  subnet_tier: public
  compute:
    launch_templates:
    - name: general
      security_groups: [eks-nodes]
      volume_size: 20
      volume_type: gp3
    node_groups:
    - name: general
      role: eks-nodes
      launch_template: general
      subnet_tier: public
      instance_types: [t3.medium]
      min_size: 1
      desired_size: 1
      max_size: 2
      labels: {workload-type: system}
      taints:
      - {key: workload-type, value: system, effect: NO_SCHEDULE}
    karpenter:
      node_role: eks-nodes
      replicas: 1
      subnet_tier: public
      security_groups: [eks-nodes]
      values:
        nodeSelector: {workload-type: system}
        tolerations:
        - {key: workload-type, operator: Equal, value: system, effect: NoSchedule}
      node_pool:
        instance_categories: [t, m, c]
        capacity_types: [on-demand]
        cpu_limit: 8

eks_addons:
- cluster: main
  addons:
  - name: eks-pod-identity-agent
```

Karpenter still uses the existing `Karpenter` nested stack and requires the Pod
Identity agent in `eks_addons`. Its controller also needs schedulable worker
capacity. A node-group taint such as the example above needs matching tolerations
on workloads intended to use those nodes; Karpenter controller tolerations can be
set through `compute.karpenter.values` using the chart's settings.

#### Native Karpenter YAML templates

Dev keeps the NodeClass and NodePool specifications in separate native Kubernetes
YAML files, referenced under `eks[].compute.karpenter`:

```yaml
node_role: eks-nodes
subnet_tier: public
security_groups: [eks-nodes]
node_class_manifest: policies/karpenter/md-preproduction-dev-nodeclass.yaml
node_pool_manifest: policies/karpenter/md-preproduction-dev-nodepool.yaml
```

Instance categories (`t`, `m`, `c`), on-demand capacity, `amd64` architecture
and the aggregate CPU limit (`"8"`) are configured directly in the NodePool YAML,
under `spec.template.spec.requirements` and `spec.limits`. Custom `variables`
remain optional for templates that need additional substitutions.

Paths remain repository-root relative. Both files must be provided together;
each contains one document: an `EC2NodeClass` (`karpenter.k8s.aws/v1`) or
`NodePool` (`karpenter.sh/v1`). The manifest filenames and resources both use
the `{account_name}-{environment}` naming prefix. The checked-in templates name the resources
`[[account_name]]-[[environment]]-nodeclass` and
`[[account_name]]-[[environment]]-nodepool` (for dev,
`md-preproduction-dev-nodeclass` and `md-preproduction-dev-nodepool`). The
NodePool references the matching NodeClass name. They stay in the existing
Karpenter nested stack and are applied after its Helm chart installs the CRDs.

Templates use the shared `[[variable]]` syntax. Quote whole-value placeholders:
`subnetSelectorTerms: "[[subnet_selector_terms]]"` inserts a native list,
not a string. Lists, mappings, numbers and booleans retain their types.
Custom `variables` can contain built-in placeholders and are resolved before
the manifests; they cannot reference other custom variables or override built-ins.
Unknown placeholders fail explicitly.

| Built-in | Value |
| --- | --- |
| `node_role_name`, `node_role_arn` | IAM role selected by `node_role` |
| `subnet_ids`, `subnet_selector_terms` | IDs / `{id: ...}` terms for `subnet_tier` |
| `security_group_ids`, `security_group_selector_terms` | Cluster SG plus configured `security_groups` |
| `cluster_name`, `cluster_security_group_id` | Cluster identifiers |
| `account_id`, `region`, `partition`, `environment` | Effective deployment values |
| `account_name`, `region_prefix` | Effective `common` naming values |
| `tags`, `node_name` | Common tags plus the generated node Name / that Name |

For tag- or ID-based subnet selectors and name-, tag- or ID-based security-group
selectors, replace the corresponding template fields with custom variables:

```yaml
# nodeclass.yaml spec
subnetSelectorTerms: "[[subnet_terms]]"
securityGroupSelectorTerms: "[[group_terms]]"
```

```yaml
# compute.karpenter.variables in env.yaml
subnet_terms:
- tags:
    karpenter.sh/discovery: "[[cluster_name]]"
group_terms:
- name: "apps-*"
- id: sg-0123456789abcdef0
```

Karpenter ORs separate selector terms; selectors within a term are ANDed. Tag
selectors require matching tags already present on the AWS resources—this
configuration does not add discovery tags automatically. Dev defines its subnet
search directly in `nodeclass.yaml`:

```yaml
subnetSelectorTerms:
- tags:
    Name: "[[account_name]]-[[region_prefix]]-[[environment]]-public-*"
```

This matches primary, secondary, tertiary and any future subnets with the same
public-subnet Name pattern. Account name, region prefix and environment resolve
from the selected deployment, so copying the template does not retain dev's
subnet names. Matching Name tags must still exist in the destination deployment.
Security groups retain the cluster SG by ID and select the worker SG by name:

```yaml
securityGroupSelectorTerms:
- id: "[[cluster_security_group_id]]"
- name: "[[account_name]]-[[region_prefix]]-[[environment]]-eks-nodes-sg"
```

For dev, the worker selector resolves to `md-preproduction-use1-dev-eks-nodes-sg`.
To select generated subnet IDs instead, replace that YAML field with
`subnetSelectorTerms: "[[subnet_selector_terms]]"`.

IAM has no selector terms: set exactly one of `spec.role` or
`spec.instanceProfile`. Dev uses `role: "[[node_role_name]]"`, which resolves
the actual role selected by `node_role: eks-nodes`
(`md-preproduction-use1-dev-eks-nodes-role`), preserving cross-stack references.
To use an existing
profile, replace `role` with `instanceProfile: "[[profile_name]]"` and add
`profile_name` to `variables`. Keep `node_role` pointing to that profile's role
for controller IAM permissions and EKS node access; the profile must already
exist. A `role` in the template must match `node_role`.

Other native spec options—AMI selectors, block devices, kubelet settings,
taints, requirements, limits, weights and disruption budgets—can be placed
directly in the two YAML files or supplied as typed variables. Basic document,
identity, selector and reference shapes are checked during synthesis; Karpenter's
CRDs validate the remaining native options during deployment.

The existing inline `node_pool` settings remain backward compatible, as does
configuration under `eks_addons[].karpenter`. Without manifest files, the original
generated default NodeClass and NodePool are unchanged. Do not combine
`node_pool_manifest` with the old simplified `node_pool` settings.

Launch templates and managed node groups remain in the `NodeGroups` nested
stack. The node group's `launch_template` references a template's `name`;
alternatively, the existing `launch_template_id` / `launch_template_version`
settings select an externally managed template. If neither is supplied, EKS
generates its own launch template. Do not set `instance_type` in the template
and `instance_types` in the node group at the same time.

Existing `eks[].node_groups`, `eks[].launch_templates` and
`eks_addons[].karpenter` configurations remain supported. Moving them under
`compute` preserves resource scopes and logical IDs. Do not define the same
compute setting in both locations; conflicting definitions are rejected.
Fargate profiles are not implemented yet; unsupported compute keys fail validation.

The dev configuration enables two `t3.large` managed system nodes (minimum two,
maximum three) in public subnets, with the `workload-type=system:NoSchedule`
taint. Core add-ons are enabled: VPC CNI, CoreDNS, kube-proxy, Pod Identity Agent,
EBS CSI, EFS CSI, FSx for Lustre CSI, metrics-server, external-dns, cert-manager, CloudWatch observability,
and the AWS Load Balancer Controller, plus the default encrypted gp3 storage
class. Secrets Store CSI and its AWS provider are enabled through the native
`aws-secrets-store-csi-driver-provider` EKS add-on; the duplicate Helm bundle
is disabled.
Controllers select and tolerate the system nodes; node-wide agents retain
placement on all worker pools. Karpenter provisions application nodes, including
AWX and its managed Postgres database. Argo CD, F5 NGINX Ingress Controller,
Kubecost and the AWX operator are enabled on system nodes; Gateway Fabric
remains commented. Argo CD and AWX use the shared public ALB and the
`*.dev.titancoretech.net` certificate. Kubecost also joins that ALB at
`kubecost.dev.titancoretech.net`, without authentication by explicit choice.
The maximum size is a scaling bound, not automatic demand-based scaling;
Karpenter scales its separate application NodePool; Cluster Autoscaler is not enabled.
Resource settings and policy paths
in the example above assume matching IAM roles and security groups already exist.

#### Public-subnet development connectivity

**A public subnet does not automatically give every resource internet access.**
It is called public because its route table has a route to an Internet Gateway.
For ordinary IPv4 internet access through that gateway, a resource also needs
a public IPv4 address or an appropriate address-translation path.

| Resource in a public subnet | Public IPv4 address | Direct internet access through the Internet Gateway |
| --- | --- | --- |
| EC2 instance with an assigned public IPv4 address | Yes | Possible, subject to routes, security groups, and network ACLs |
| EC2 instance with only a private IPv4 address | No | No |
| VPC-attached Lambda network interface | No | No |

**VPC-attached Lambda network interfaces receive private IP addresses, not public
IPs.** Enabling automatic public IP assignment on the subnet does not change
this Lambda behavior. An Internet Gateway does not supply arbitrary
private-address resources with the source NAT provided by a NAT gateway.

For example, this is not a working IPv4 internet path:

```text
Lambda attached to a public subnet, private IP 10.20.0.25
  -> default route to Internet Gateway
  -> public AWS API
     BLOCKED: no public IPv4 mapping for the Lambda network interface
```

The usual internet-egress arrangement for a VPC-attached Lambda is:

```text
Lambda in a private subnet
  -> private-subnet default route to NAT gateway
  -> NAT gateway in a public subnet, using its Elastic IP
  -> public-subnet default route to Internet Gateway
  -> public AWS endpoints / CloudFormation response URL
```

This explanation concerns the IPv4 setup used here. IPv6 egress has different
requirements and is not configured by these examples.

##### Cluster subnets and API endpoint access are different settings

`subnet_tier: public` selects subnets for the EKS cluster's VPC configuration;
node groups have their own subnet selection. This does not mean the managed
public Kubernetes API endpoint is another private resource beside the Lambda
in those subnets. API endpoint access is configured separately:

| API access settings | How clients connect |
| --- | --- |
| Public enabled, private disabled | Clients, including worker nodes, use the public Kubernetes API endpoint |
| Public and private enabled | Clients with the appropriate VPC connectivity can use the private API path; external clients use the public endpoint |
| Public disabled, private enabled | Clients need connectivity to the private API endpoint, for example from the VPC or a connected network |

A Lambda attached to your VPC **can reach the private Kubernetes API without
NAT**, provided DNS, routing, network ACLs, and security groups permit it.
Being in a public subnet does not prevent private VPC communication. By contrast,
reaching the API's public IPv4 addresses requires a suitable outbound path; a
public-subnet Internet Gateway route alone is insufficient for Lambda.

The Kubernetes API endpoint is not an application's ALB, Ingress, or Service.
Changing its public/private access settings does not expose applications or
move worker nodes. Public API access still requires IAM authentication and
Kubernetes authorization, and any configured public endpoint CIDR restrictions
must permit the client's source address.

##### Why CDK creates kubectl-provider Lambdas

CloudFormation directly manages AWS resources such as EKS clusters, managed node
groups, access entries, and launch templates. Kubernetes namespaces, RBAC
objects, and Helm releases are not ordinary native CloudFormation resources.
CDK manages these through custom resources and provider Lambdas:

```text
CloudFormation custom-resource request
  -> framework Lambda
  -> kubectl/Helm handler Lambda
  -> Kubernetes API
  -> framework sends SUCCESS or FAILED to the CloudFormation response URL
```

Reaching the cluster is therefore only part of the network requirement:

| Connection | Why it matters |
| --- | --- |
| Framework to the AWS Lambda API | Invokes the kubectl/Helm handler |
| Handler to AWS APIs such as EKS and STS | Discovers the cluster and obtains credentials as required by the operation |
| Handler to the Kubernetes API | Creates or deletes Kubernetes resources and Helm releases |
| Framework to the CloudFormation presigned S3 response URL | Reports that the custom-resource operation finished |
| Handler to chart/image registries, when used | Retrieves Helm charts or credentials needed by the selected deployment |

Private Kubernetes endpoint access does not automatically provide these other
connections. A VPC-only design must provide NAT or the required service
endpoints, DNS, routes, and endpoint policies. In particular, the EKS service
interface endpoint serves the **AWS EKS management API**, not the cluster's
Kubernetes API. Service endpoints also do not provide general internet access
to public Helm repositories. An S3 endpoint policy must allow the actual
CloudFormation response bucket, not just your application's buckets.

Terraform's Kubernetes and Helm providers usually perform the equivalent work
on the machine running Terraform, such as WSL or a CI runner. They still need
network access, but do not normally create these CDK provider Lambdas. Native
EKS access entries alone do not require kubectl. Setting `kubectl: false` avoids
the kubectl provider only when the configuration no longer includes features
that need it, such as CDK-managed Kubernetes manifests and Helm releases.

##### Networking model used by dev

Dev explicitly enables the public Kubernetes API endpoint and disables the
private endpoint:

```yaml
eks:
- name: main
  subnet_tier: public
  endpoint_public_access: true
  endpoint_private_access: false
```

For this configuration, the synthesized kubectl handler and framework Lambdas
have **no `VpcConfig`**. They are not attached to your VPC; Lambda's AWS-managed
networking supplies default outbound internet connectivity:

```text
Kubectl-provider Lambdas, not attached to the customer VPC
  -> public AWS APIs and the CloudFormation response URL
  -> public Kubernetes API, with authentication and authorization
```

This does not give the Lambdas public inbound endpoints or allow anonymous
invocation. IAM still controls Lambda invocation, and Kubernetes access
permissions still control cluster operations. The Lambdas have no security
groups or subnet attachments in your customer VPC. Public-subnet worker nodes
independently need connectivity to the public API, normally through public IPs
and an Internet Gateway in this test setup.

The outside-VPC provider has no fixed outbound IP. Strict public API CIDR
allowlists require a different, explicitly validated provider network setup,
such as private subnets with NAT Elastic IPs, or private API connectivity.
Enabling private endpoint access can cause CDK to select provider subnets
automatically; do not assume the input settings alone prove Lambda placement.

Before deployment, inspect both generated Lambda resources in the EKS template
under `cdk.out/`. Neither provider should contain `VpcConfig` for this dev model.
The regression test
`test_dev_public_endpoint_keeps_kubectl_providers_outside_vpc` checks the public-only
endpoint and both provider functions' network configurations. After deployment,
use **Lambda console -> Function -> Configuration -> VPC**; each should show
no VPC configured. You can also inspect a deployed function:

```bash
aws lambda get-function-configuration \
  --function-name <provider-function-name> \
  --profile admin-mdpp \
  --region us-east-1 \
  --query '{Function:FunctionName,VPC:VpcConfig}' \
  --no-cli-pager
```

This model is for the development test environment and does not change prod.

##### Why a network failure can make deletion take an hour

CloudFormation must receive a completion response from a custom resource. If
the provider cannot invoke its handler or deliver the response, the resource
can remain in progress until its service timeout expires, commonly one hour.
Retries can produce multiple long-running Lambda invocations. A Lambda platform
log showing execution success is not proof that CloudFormation received the
custom-resource response.

In the failed dev deployment, the deployed template attached both provider
Lambdas to public subnets with Internet Gateway routes. That placement did not
itself supply internet egress. Namespace creation stalled, and namespace deletion
later failed with a missing-response error. The available logs did not identify
the exact outbound call that stalled, so do not interpret this as proof that
private Kubernetes API connectivity itself failed.

For future deployments:

- Verify the actual provider networking in synthesized templates.
- Keep the cluster, provider, and provider permissions available until all
  Kubernetes custom resources have finished cleanup. CDK's generated
  dependencies establish creation order and reverse deletion order.
- Delete through the owning stack rather than deleting the cluster or provider
  independently while a CloudFormation operation is running.
- Inspect provider logs for the first creation failure, not just the later
  rollback timeout. A generic suggestion about Python `cfn-response` is not
  evidence that CDK's provider needs that module added manually.
- Treat shorter timeouts as faster failure reporting, not a connectivity fix.

Changing endpoint settings does **not** repair an existing `DELETE_FAILED`
stack or restore a missing cluster. Recovery of orphaned custom resources is a
separate operation; retaining resources or force-deleting a stack must be
evaluated explicitly rather than used as the default deployment workflow.


#### Namespace-scoped EKS access

Set `namespaces` on an `access_entries` entry to scope its EKS access policies
to those namespaces; omitting it grants cluster scope. Dev grants the
SystemAdministrator role `AmazonEKSAdminPolicy` in `infogrid` and `healthpath`
only, while AdministratorAccess retains `AmazonEKSClusterAdminPolicy` at
cluster scope. SystemAdministrator has no Kubernetes group grants.

EKS access policies and Kubernetes RBAC grants are additive. Namespace scope
does not restrict permissions granted separately through a ClusterRoleBinding.
Deploy the EKS stack to apply access changes.
If the previous shared `admin` entry is already deployed, moving
SystemAdministrator to `system-admin` changes its CloudFormation logical ID.
Remove that principal from the old entry and deploy before adding the new
entry and deploying again; otherwise creation can fail because an access
entry for that principal already exists.

#### Account-level EKS principal ARN references

Account-specific IAM principal ARNs are shared in the account base file:

```yaml
# deployments/md-preprod/base.yaml
eks_access_principals:
  admin: arn:aws:iam::533267408704:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_AdministratorAccess_bc8f841762d141f5
  system-admin: arn:aws:iam::533267408704:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_SystemAdministrator_434e88f55ae46456
```

Access entries keep their existing structure in the environment file. Their
`principal_arns` list references names from that mapping:

```yaml
# Under eks[].access_entries in the environment file
system-admin:
  principal_arns: [system-admin]
  policy_arn: arn:aws:eks::aws:cluster-access-policy/AmazonEKSAdminPolicy
  namespaces: [infogrid, healthpath]
```

EKS access policy ARNs (`policy_arn`/`policy_arns`), local role references,
namespace scopes and Kubernetes groups remain environment-specific. Defining a principal reference
does not create an access entry or grant access by itself. Unknown references
and invalid principal ARNs fail configuration loading.

Existing literal IAM role/user ARNs remain supported, with or without a base
file; a `principal_arns` list may mix literals and references. Each account
can define the same reference names with its own SSO role ARNs. Environments
may override the shared mapping or use literal principal ARNs directly.
Dev's effective principals, policies and scopes are unchanged.

#### System controllers versus application nodes

Do not include managed node-group IAM roles in `access_entries`. Those entries
are `STANDARD` user/workload identities; EKS manages worker-node authentication
separately. A `STANDARD` entry for a node role takes precedence over its
`aws-auth` mapping and can prevent the instances from joining the cluster.
Synthesis rejects configured managed node roles used in these entries.

Core add-ons wait for the `NodeGroups` nested stack to finish. If add-ons are
absent, check the parent CloudFormation stack and node-group health, then
`kubectl get nodes`; running EC2 instances alone do not mean the nodes joined.
A later CDK run reporting "no changes" does not prove an earlier CloudFormation
update has completed.

The dev configuration reserves the managed node group for system workloads
using the label `workload-type: system` and taint
`workload-type=system:NoSchedule`. Controllers select that label and tolerate
the taint. The node-group API uses `NO_SCHEDULE`, while pod tolerations use
`NoSchedule`. A toleration permits a pod to run on those nodes; it does not
select them. The selector supplies that requirement.

| Placement | Components |
| --- | --- |
| Managed system nodes | CoreDNS, metrics-server, external-dns, cert-manager controller/CA injector/webhook, CSI controllers, CloudWatch operator/kube-state-metrics, Load Balancer Controller, Karpenter controller |
| Managed system nodes | Argo CD (non-HA example), NGINX ingress and Gateway Fabric control/data planes and certificate job, Kubecost services, AWX operator |
| Both eligible node types | VPC CNI, kube-proxy, Pod Identity agent, CSI node plugins, Secrets Store CSI driver/provider, CloudWatch/Fluent Bit and other enabled node-level collectors, Kubecost network costs/node-exporter if enabled |
| Karpenter nodes | Application pods, including AWX web/task/migration and its managed Postgres database |

Do not apply a system-only selector to a node-wide DaemonSet: application nodes
also need networking, identity, volume mounts, and monitoring. Retain existing
OS, hardware, and compute-type restrictions; "both node types" does not mean
installing every agent on incompatible nodes. The dev examples preserve native
DaemonSet defaults where appropriate and use broad taint tolerations on node
plugins that need them. Custom taints added later require another review.

Managed EKS add-ons take component-specific `configuration_values`; Helm charts
take chart-specific `values`. In particular, `aws_load_balancer_controller` is a
sibling of `addons` under the cluster's `eks_addons` entry, not a `- name:` item
inside the native add-on list. Its `enabled`, `chart_version`, and `values` fields
belong under that sibling key.
Toleration arrays replace, rather than append to,
defaults. The dev configuration explicitly tolerates the system taint for
controllers and all taints for the Pod Identity Agent; other retained tolerations
are component-specific.
Argo CD uses `global` placement for the non-HA installation; enabling Redis HA
requires separate Redis/HAProxy placement and adequate system-node capacity.
The AWX chart uses `operator-controller.spec.template.spec` for the operator,
but `AWX.spec.node_selector` and `postgres_selector` are YAML **strings** for
the operator-managed application pods.

Applications can target the existing Karpenter NodePool without a custom label:

```yaml
# In a Deployment's spec.template.spec:
nodeSelector:
  karpenter.sh/nodepool: default
```

Do not give applications the system toleration unless they intentionally need
system-node access. Argo CD placement affects its own controllers, not the
applications it deploys; those applications need their own scheduling settings.
Likewise, AWX execution pods created separately through Kubernetes container
groups require scheduling settings in their own pod specifications.

Dev enables two `t3.large` system nodes and the core add-ons; Karpenter and the
optional add-ons/applications remain commented out. The table above describes
placement when those optional components are enabled, not what is currently
deployed. Size the system node group for the enabled controllers before rollout;
two nodes are not a capacity guarantee for the full optional suite. Provision
system nodes and core networking/DNS/Pod Identity before expecting Karpenter
to provision application nodes. Adding a `NoSchedule` taint does not evict
already-running pods.

Scheduling fields were checked against AWS's Kubernetes 1.36 managed add-on
configuration schemas and the referenced chart versions. Native add-on schemas
are version-dependent; verify the chosen version with
`aws eks describe-addon-configuration` before enabling or upgrading.
The Terraform guide's general label/taint examples do not supply this full
controller/DaemonSet split; copying its older add-on versions or using one
blanket selector is not sufficient.

#### EBS CSI controller versus node-plugin DaemonSet

The EBS CSI driver has two components with separate pod placement settings:

| Component | Kubernetes workload | Responsibility |
| --- | --- | --- |
| Controller | Deployment | Coordinates EBS volume creation/deletion and attachment/detachment through AWS APIs |
| Node plugin (`ebs-csi-node`) | DaemonSet | Prepares the filesystem when needed and mounts/unmounts volumes on the worker node so application pods can use them |

A DaemonSet normally places one copy of its pod on each eligible node, not one
copy inside every application pod. Attaching an EBS volume to an EC2 instance
does not by itself make the filesystem available at an application's mount path.
For a dynamically provisioned volume, the flow is:

```text
Application pod requests storage through a PersistentVolumeClaim
  -> Controller coordinates EBS volume creation and attachment
  -> Node plugin mounts the volume on the application's worker node
  -> Application accesses files at its configured mount path
```

The dev configuration separates placement for these components:

```yaml
- name: aws-ebs-csi-driver
  configuration_values:
    controller:
      nodeSelector: {workload-type: system}
      tolerations:
      - {operator: Exists, effect: NoExecute, tolerationSeconds: 300}
      - {key: workload-type, operator: Equal, value: system, effect: NoSchedule}
    node:
      tolerateAllTaints: true
```

- `controller.nodeSelector` requires the controller pods to use system-labeled
  nodes. Its system toleration permits placement despite their
  `workload-type=system:NoSchedule` taint.
- The controller's `NoExecute` toleration allows it to remain for up to 300 seconds
  after a matching `NoExecute` taint appears; it does not replace the system
  `NoSchedule` toleration.
- `node.tolerateAllTaints: true` gives the node-plugin DaemonSet broad tolerations,
  effectively including `operator: Exists` without a key or effect restriction.
  No system-only selector is set for this component, so it can serve both system
  and future application nodes, subject to its other eligibility rules.

Settings under `node` do not apply to `controller`, or vice versa. The broad
node-plugin toleration does not let application pods bypass node taints, create
worker nodes, or make EBS available on unsupported compute such as Fargate.
Being a DaemonSet alone does not bypass arbitrary custom taints.

The Pod Identity Agent is a separate DaemonSet. Dev explicitly configures it
with `configuration_values.tolerations: [{operator: Exists}]` and no system-only
selector so identity services are available across eligible worker nodes too.

After deployment, inspect the EBS node plugin and its placement:

```bash
kubectl get daemonset ebs-csi-node -n kube-system
kubectl get pods -n kube-system -l app=ebs-csi-node -o wide
```

#### cert-manager and Route 53 certificates

Dev keeps the native EKS cert-manager add-on and configures a Let's Encrypt
production `ClusterIssuer`, equivalent to the Terraform Route 53 issuer:

```yaml
- name: cert-manager
  pod_identity: true
  cluster_issuer:
    name: "[[environment]]"
    dns_zone: "[[domain_name]]"
    staging: false
```

The issuer name resolves to the environment folder (`dev` here); quote
`"[[environment]]"` so YAML treats it as a string, not a nested list.
The ACME email defaults to `common.tags.Owner`, which must be an email address,
or can be overridden with `cluster_issuer.email`. The solver uses the deployment
region. A deploy-time lookup finds the single matching **public** Route 53 zone
in the deployment account, so synthesis still needs no AWS credentials.
The created Pod Identity role permits TXT changes in that zone and checking
Route 53 changes. No static AWS credentials are stored in YAML. If supplying an
existing add-on `role`, that role must already grant the needed permissions.
`cluster_issuer` requires cert-manager, `pod_identity: true`, the Pod Identity
agent and the cluster's kubectl provider. It cannot be combined with
`hosted_zone_ids`; its zone is resolved from `dns_zone`.

The managed add-on installs the controllers and CRDs; the issuer manifest waits
for it. This does not install a second Helm cert-manager or pin the old Terraform
chart version. Set `staging: true` and use a staging issuer name while testing
to avoid Let's Encrypt production rate limits.

Workloads request their own certificates, for example:

```yaml
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: nova-tls
  namespace: nova
spec:
  secretName: nova-tls
  dnsNames: [nova.dev.titancoretech.net]
  issuerRef:
    name: dev
    kind: ClusterIssuer
    group: cert-manager.io
```

cert-manager creates/renews the TLS Secret in that namespace. The workload or
Ingress must explicitly consume it. These Secrets do not replace the ACM
certificates used by the existing ALB or NGINX NLB TLS listeners.
Only trusted workloads should be allowed to request certificates from this
shared issuer. Verify after deployment with
`kubectl get clusterissuer dev` and
`kubectl get certificates -A`.

Kubecost is explicitly exposed without authentication on the shared public ALB.
A Kubernetes Secret alone does not enable UI authentication, and Grafana
credentials or billing credentials do not protect the Kubecost UI. Anyone who
can reach its hostname can access it. Add authentication or restrict exposure
before using it with sensitive cost data.

#### Secrets Store CSI, AWS provider and SecretProviderClass

`SecretProviderClass` is a namespaced Kubernetes custom resource, not a Helm
chart. The Secrets Store CSI driver mounts external secrets into pods, and the
AWS provider retrieves them from Secrets Manager or SSM Parameter Store using
the consuming pod's service-account identity.

Dev enables the native `aws-secrets-store-csi-driver-provider` EKS add-on and
disables `secrets_store_csi`. Do not enable both installations. If the Helm
installation is already deployed, migrate in reviewed stages: remove that release
before enabling the native add-on, and account for the temporary interruption
to new secret mounts. A single update does not guarantee Helm deletion precedes
native add-on creation.

Alternatively, the AWS provider Helm chart **3.1.4** includes its CSI driver
dependency (disable the native add-on before using this example):

```yaml
eks_addons:
- cluster: main
  secrets_store_csi:
    chart_version: 3.1.4
    values:
      tolerations: [{operator: Exists}]
      secrets-store-csi-driver:
        install: true
        linux:
          tolerations: [{operator: Exists}]
```

Both components are node-wide DaemonSets, so they tolerate system-node taints
without a system-only selector. Existing OS/compute restrictions still apply;
this is not support for Fargate. Helm waits for readiness, and configured
SecretProviderClasses depend on the chart and configured namespace manifests.
The alternative native `aws-secrets-store-csi-driver-provider` add-on must not
be enabled alongside this Helm installation; duplicate installation is rejected.

Configure classes under the same `eks_addons` entry:

```yaml
  secret_provider_classes:
  - name: healthpath-secrets
    namespace: healthpath
    parameters:
      region: us-east-1
      usePodIdentity: "true"
      objects: |
        - objectName: "arn:aws:secretsmanager:us-east-1:111122223333:secret:example-ABCDEF"
          objectType: secretsmanager
```

Replace the example ARN with a real secret ARN. `parameters` are serialized as
strings; `objects` is a YAML string describing the requested AWS objects.
Use `usePodIdentity: "true"` with Pod Identity, or `"false"` with IRSA.
The class and consuming pod must be in the same namespace. Creating a class
does not create an AWS secret, grant permissions, or mount it into a pod.
Dev enables the `healthpath-secrets` service account and Pod Identity association
described below. SecretProviderClass examples remain commented until specific
secrets and mount configuration are supplied.

#### Service accounts: Pod Identity versus OIDC/IRSA

Configure service accounts under `eks[].service_accounts`. Without `identity`,
this creates only a Kubernetes ServiceAccount, preserving the existing labels
and annotations support. Selecting `identity` creates a dedicated IAM role:

| Identity | Role trust | How the pod selects the IAM role |
| --- | --- | --- |
| `pod_identity` | `pods.eks.amazonaws.com`, with `sts:AssumeRole` and `sts:TagSession` | EKS Pod Identity association for the cluster, namespace and service-account name |
| `irsa` | Cluster OIDC provider, with `sts:AssumeRoleWithWebIdentity` and exact `aud`/`sub` conditions | Generated `eks.amazonaws.com/role-arn` ServiceAccount annotation |

Example Pod Identity service account:

```yaml
eks:
- name: main
  # Other cluster settings...
  service_accounts:
  - name: healthpath-secrets
    namespace: healthpath
    identity: pod_identity
    policy:
      Version: "2012-10-17"
      Statement:
      - Effect: Allow
        Action: [secretsmanager:GetSecretValue, secretsmanager:DescribeSecret]
        Resource: arn:aws:secretsmanager:us-east-1:111122223333:secret:example-ABCDEF
```

The namespace must exist (or be declared in `eks[].namespaces`). Pod Identity
requires the `eks-pod-identity-agent` add-on and node-role permissions such as
`eks-auth:AssumeRoleForPodIdentity` provided by `AmazonEKSWorkerNodePolicy`.
The generated association depends on the service-account manifest.

Dev creates `healthpath/healthpath-secrets`, a dedicated IAM role, and its Pod
Identity association. Its policy is loaded using
`policy: policies/healthpath-secrets.yaml` from
[the external policy file](policies/healthpath-secrets.yaml).
The role allows only `secretsmanager:GetSecretValue` and
`secretsmanager:DescribeSecret` for
`arn:aws:secretsmanager:us-east-1:533267408704:secret:md-preproduction-use1-dev-*`.
This includes all secrets matching that prefix, not only Healthpath secrets;
narrow the resource pattern if the application needs fewer secrets. No S3 or
secret-write permissions are granted.

Select the account in the Healthpath workload's pod template:

```yaml
spec:
  template:
    spec:
      serviceAccountName: healthpath-secrets
```

The workload must run in the `healthpath` namespace. Pod Identity supplies AWS
credentials to supported AWS SDKs; it does not create secrets, mount them, or
inject their values as environment variables. Secrets encrypted with a
customer-managed KMS key also require appropriately scoped `kms:Decrypt`
permissions and a compatible key policy.

To use OIDC federation instead, change that account to:

```yaml
  oidc_provider: true
  service_accounts:
  - name: healthpath-secrets
    namespace: healthpath
    identity: irsa
    policy:
      Version: "2012-10-17"
      Statement:
      - Effect: Allow
        Action: [secretsmanager:GetSecretValue, secretsmanager:DescribeSecret]
        Resource: arn:aws:secretsmanager:us-east-1:111122223333:secret:example-ABCDEF
```

The role trust is restricted to audience `sts.amazonaws.com` and subject
`system:serviceaccount:healthpath:healthpath-secrets` on this cluster's provider.
IRSA does not use the Pod Identity Agent. Set the SecretProviderClass parameter
`usePodIdentity` to `"false"` for this account. Choose one identity method per
account; do not also supply a manual role-ARN annotation or a separate
`pod_identity_associations` entry for an account with generated identity.
The existing standalone associations remain supported for externally managed
roles and service accounts.

`policy` accepts an inline IAM policy document or a repository-relative YAML/JSON
file. Dev also creates `infogrid/infogrid-s3` using OIDC/IRSA with an external
policy:

```yaml
  oidc_provider: true
  service_accounts:
  - name: infogrid-s3
    namespace: infogrid
    identity: irsa
    policy: policies/infogrid-s3.yaml
```

The path is relative to the repository root, not the deployment directory.
[The S3 policy](policies/infogrid-s3.yaml) allows `s3:ListBucket` on
`md-preproduction-use1-dev-app-bucket` and `s3:GetObject`/`s3:PutObject` on its
objects. No object prefix restriction or delete permission is configured.
Use `serviceAccountName: infogrid-s3` in pod templates in the `infogrid`
namespace. Its role trust is limited to that service account and the cluster's
OIDC provider; no Pod Identity association is created for this account.
Customer-managed KMS encryption may require additional key permissions and a
compatible key policy.

`managed_policies` optionally accepts AWS-managed policy names (including
paths such as `service-role/...`). Generated roles receive no application
permissions unless configured. Scope permissions to real resource ARNs; add
`ssm:GetParameters` for Parameter Store or `kms:Decrypt` on the appropriate key
for secrets encrypted with a customer-managed KMS key, as needed.

The **AWS Load Balancer Controller remains on EKS Pod Identity**, not OIDC/IRSA.
Its generated role trusts `pods.eks.amazonaws.com`; the Helm-created service
account is linked through an EKS association. Enabling the cluster OIDC provider
does not automatically change the controller's authentication method.

An application must select the service account and explicitly mount the CSI
volume in its pod specification:

```yaml
spec:
  serviceAccountName: healthpath-secrets
  # Needed only while running this application on dev's tainted system nodes.
  tolerations:
  - {key: workload-type, operator: Equal, value: system, effect: NoSchedule}
  containers:
  - name: app
    image: your-application-image
    volumeMounts:
    - name: secrets
      mountPath: /mnt/secrets
      readOnly: true
  volumes:
  - name: secrets
    csi:
      driver: secrets-store.csi.k8s.io
      readOnly: true
      volumeAttributes:
        secretProviderClass: healthpath-secrets
```

For a Deployment, this is `spec.template.spec`. The example mounts files only;
it does not enable synchronization into Kubernetes Secrets or automatic
rotation. Do not put secret values in the environment YAML or IAM policies.

After deployment:

```bash
kubectl get daemonsets -n kube-system
kubectl get secretproviderclasses -A
kubectl get serviceaccount healthpath-secrets -n healthpath -o yaml
aws eks list-pod-identity-associations \
  --cluster-name md-preproduction-use1-dev-main-cluster \
  --profile admin-mdpp --region us-east-1
```

### Tenant-account stacks

The rest of the Terraform `formations/Tenant-account` formation is ported as one
config-driven stack per family. A stack is built only when its key is present in
`env.yaml`, so environments opt in section by section. Each construct module's
docstring has a complete YAML example and the validation rules.

| YAML key | Stack suffix | Terraform modules | Uses |
| --- | --- | --- | --- |
| `transit_gateway` | `transit-gateway` | Transit-gateway, -attachments, -route-table, -association, -propagation, -routes, -subnet-route | network |
| `s3_buckets` | `storage` | S3-Private-bucket | IAM roles (replication) |
| `key_pairs` | `key-pairs` | EC2-key-pair | |
| `secrets` | `secrets` | Secrets-manager | |
| `ssm` (`parameters`, `documents`) | `ssm` | SSM-Parameter-store, SSM-Documents | secrets, buckets |
| `certificates` | `certificates` | ACM-Public-Certs | |
| `backups` | `backup` | AWSBackup | |
| `load_balancing` | `load-balancing` | Load-Balancers, Target-groups, alb-listeners, alb-listener-rule, nlb-listener | network, security groups, certificates, buckets |
| `waf` | `waf` | Waf-ipsets, WAF-rulegroup, WAF | load balancers |
| `ecr_repositories` | `ecr` | ECR | |
| `eks` | `eks` | Deploy-eks (cluster, nodes, access, namespaces, RBAC) | network, security groups, IAM roles |
| `eks_addons` | nested in `eks` | Deploy-eks (add-ons, Helm controllers) | EKS clusters, certificates |
| `ecs_clusters` | `ecs` | Deploy-ecs | network, security groups, IAM, target groups, ECR, secrets |
| `rds_instances` | `rds` | RDS | network, security groups, secrets |
| `opensearch_domains` | `opensearch` | AWS-OpenSearch | network, security groups |
| `firehose_streams` | `firehose` | AWS-Firehose | buckets, OpenSearch, IAM roles |
| `lambdas`, `lambda_invocations` | `lambda` | Lambdas/Template, Lambda-invocations | network, IAM roles, buckets |
| `events` | `events` | Event-Bridge | Lambda functions |
| `cognito` | `cognito` | AWS-Cognito | certificates, Lambda functions |

IAM policies and users (`iam.policies`, `iam.users`) extend the existing `iam`
stack. Stacks receive each other's resources as objects, so CDK creates the
exports/imports and deploys producers first.

**Dev mirrors Terraform md-preproduction Dev**: the `ec2`, `default` and
`source-replication` roles/policies and `ec2` instance profile; the app, audit
and software buckets; the `key-pair` key pair; and the `*.dev.kahbrigthllc.com`
certificate. It also adds an EKS 1.36 cluster (`main`, two `t3.large` system nodes in
public subnets, with a maximum of three) and its core add-ons. Names keep this repo's `dev`
segment, so nothing collides with Terraform's `development` resources in the
same account.

**EKS add-ons.** Native `AWS::EKS::Addon` resources, each configured separately:
`vpc-cni`, `coredns`, `kube-proxy`, `eks-pod-identity-agent`, `aws-ebs-csi-driver`,
`aws-efs-csi-driver`, `aws-fsx-csi-driver`, `aws-secrets-store-csi-driver-provider`,
`metrics-server`, `external-dns`, `cert-manager` and
`amazon-cloudwatch-observability`. Add-ons that call AWS get least-privilege EKS
Pod Identity roles.

Helm-based add-ons have typed settings in `eks_addons`:

| Key | Chart | AWS resources created |
| --- | --- | --- |
| `aws_load_balancer_controller` | aws-load-balancer-controller 3.6.0 | Pod Identity role with [AWS's policy](policies/aws-load-balancer-controller-v3.6.0.json) |
| `karpenter` | karpenter 1.15.0 (`oci://public.ecr.aws`) | controller role ([controller policy](policies/karpenter/karpenter-controller-v1.15.0.json)), interruption SQS queue, 5 EventBridge rules, `EC2NodeClass` + `NodePool` |
| `argocd` | argo-cd 10.10.5 | ALB ingress; optional Identity Center SAML via Dex |
| `nginx_ingress` | F5 NGINX Ingress Controller 2.8.0 | NLB with TLS at the load balancer |
| `gateway_api` | NGINX Gateway Fabric 2.8.0 | Gateway API v1.6.3 CRDs from [charts/gateway-api-crds](charts/gateway-api-crds) |
| `kubecost` | cost-analyzer 2.9.7 | optional ALB ingress |
| `awx_operator` | awx-operator 3.2.1 | optional AWX instance with ALB ingress |
| `storage_class` | — | default encrypted gp3 `StorageClass` |
| `helm_charts` | any | none (generic escape hatch) |

`load_balancer_defaults` sets the scheme, subnets, certificate, security groups
and ALB group shared by those ingresses/NLBs; dev puts ArgoCD, AWX and Kubecost on one
ALB. The community `ingress-nginx` project was retired in March 2026, so the
maintained F5 NGINX Ingress Controller replaces it.

Dev's public NGINX entry overrides `service` with public subnets,
`scheme: internet-facing`, `security_groups: [nginx-nlb]` and the environment
certificate. Its Kubernetes LoadBalancer Service provisions a dedicated NLB,
separate from the Argo CD/AWX/Kubecost ALB. The dedicated `nginx-nlb` security group
allows inbound TCP 80/443; the Load Balancer Controller manages backend
security-group rules for the IP targets. TLS terminates at the NLB and forwards
to NGINX's HTTP port. Additional NGINX entries need unique names and ingress
classes and can set their own `service` configuration.

Install order matters on a small node group: the core add-ons go first, then
Karpenter and its NodePool, then every other add-on (Karpenter adds nodes for
them). Charts that create Ingresses or LoadBalancer Services wait for the Load
Balancer Controller's webhook.

**Load balancers in dev** are created by Kubernetes (Ingress/Service objects
through the Load Balancer Controller), not by the `load_balancing` stack. That
stack remains available for load balancers outside the cluster.

**Deliberate differences from Terraform:**

- Synth needs no AWS credentials. Hosted zone IDs and SSO role ARNs
  (`[[admin_role]]`, `[[network_role]]`) are resolved at deploy time by a small
  read-only custom resource ([lookups.py](src/cognitech_cdk/constructs/lookups.py)).
- Secrets, private keys and passwords never appear in templates or outputs. Key
  pairs are generated by EC2 and copied into Secrets Manager inside AWS; RDS and
  OpenSearch master passwords are generated by Secrets Manager.
- Public resource policies are rejected. Terraform's
  `secrets_manager_policy.json` (`Principal: "*"`) is not used; the key-pair
  secret is readable only through IAM in this account.
- Buckets block all public access and enforce TLS; stateful resources are
  retained on stack deletion unless the YAML chooses `destroy`.
- EKS clusters are an exception: `removal_policy` defaults to `destroy`, so
  deleting their stack also deletes the cluster. Explicit `retain` remains
  available when needed. Deploy a policy change before destroying an existing
  stack; local changes cannot alter a deletion already in progress.
- WAF managed rule groups use `override_action` and `managed_rule_group_name`,
  and rule files may use the `{"rules": [...]}` shape.
- Firehose creates a scoped delivery role when no role is given (Terraform
  created an unused one).

**Before deploying dev, note:**

- The `ec2` role mirrors Terraform and attaches `AdministratorAccess`.
- The certificate's DNS validation records are shared with any Terraform
  certificate for the same domain; deleting the CDK stack can remove them.
- EKS grants cluster-admin only to the deploying role. Add `access_entries` for
  people who need `kubectl`.
- Dev ArgoCD SSO is enabled using the configured Identity Center SAML application
  and `policies/argocd-identity-center-signing-cert.pem` public signing certificate.
  Configure both the application's ACS URL and audience as
  `https://argocd.dev.titancoretech.net/api/dex/callback`, map Subject and `email`
  to `${user:email}` (Subject format: emailAddress), and assign the intended users.
  Dex maps its username, email and groups claims from that email attribute;
  `policies/argocd-rbac-policy.csv` grants roles by exact login email. Other
  assigned users default to read-only. The Identity Center region is independent
  of the deployment region, so use the application's actual sign-in/issuer URLs.
  Replace these application-specific settings and certificate when copying to
  another account. Rotate the public signing certificate before its November
  2031 expiry (or when Identity Center rotates it). Keep the initial admin
  credentials available until SSO has been verified.
- Dev AWX SSO uses a second Identity Center SAML application (`AWX-mdpp-2`) with
  ACS URL `https://awx.dev.titancoretech.net/sso/complete/saml/`, audience
  `https://awx.dev.titancoretech.net`, relay state `idc`, and attribute mappings
  `User.Email`, `User.FirstName`, `User.LastName` and Subject. Users sign in from
  the Identity Center portal tile; starting at the AWX URL is refused by Identity
  Center. The IdP values live in `policies/awx-identity-center-idp.yaml`. See
  `docs/argocd-awx-identity-center-sso.md` for setup, adding users, app-team
  access and troubleshooting.
- Kubecost is public without login at `kubecost.dev.titancoretech.net` by explicit
  choice. Remove `kubecost.host` to keep it private and use
  `kubectl -n kubecost port-forward svc/kubecost-cost-analyzer 9090` instead.
- Public ALBs/NLBs, Karpenter nodes, EKS, CloudWatch observability and Pod
  Identity have hourly costs. Nothing is created until you deploy a stack.

## Naming convention

`Common.name(*parts)` builds `{account_name}-{region_prefix}-{parts...}`.
Deployment stacks pass the actual environment folder name as the first part:
`{account_name}-{region_prefix}-{environment}-{resource...}`. Grouped selection
`md-preprod/dev` uses `dev`; prod uses `prod` even when `network.name` is `prd`.

| Resource         | Pattern                                                   | Example                                            |
| ---------------- | --------------------------------------------------------- | -------------------------------------------------- |
| VPC              | `{account}-{region}-{environment}-vpc`                          | `int-production-use1-dev-vpc`                    |
| Internet gateway | `{account}-{region}-{environment}-igw`                          | `int-production-use1-dev-igw`                    |
| Subnet           | `{account}-{region}-{environment}-{subnet}-{type}-{ordinal}`    | `int-production-use1-dev-edge-public-primary`    |
| Route table      | `{account}-{region}-{environment}-{subnet}-{ordinal}-{type}-rt` | `int-production-use1-dev-edge-primary-public-rt` |
| NAT gateway      | `{account}-{region}-{environment}-{subnet}-ngw-{ordinal}`       | `int-production-use1-dev-edge-ngw-primary`       |
| Elastic IP       | `{account}-{region}-{environment}-{subnet}-eip-{ordinal}`       | `int-production-use1-dev-edge-eip-primary`       |
| Security group   | `{account}-{region}-{environment}-{name}-sg`                    | `int-production-use1-dev-eks-nodes-sg`           |
| IAM role         | `{account}-{region}-{environment}-{name}-role`         | `int-production-use1-dev-eks-nodes-role`         |
| Instance profile | `{account}-{region}-{environment}-{name}-profile`      | `int-production-use1-dev-eks-nodes-profile`      |

When a subnet group keeps its default name, the repeated word is dropped:
`public_subnet_name: public` gives `int-production-use1-dev-public-primary`, not
`...-public-public-primary`.

This convention applies to generated AWS names and network `Name` tags.
Abbreviated account names are still used where AWS has short name limits.
Explicit name/path overrides and imported resources keep their configured
identifiers. Kubernetes names and AWS-managed identifiers (such as the VPC's
default security group name) are not rewritten.

This intentionally changes generated names where `network.name` differs from
the environment folder and adds the missing environment to configured security
groups. Existing deployments would require a rename/replacement migration;
review the diff before deploying.

Tags are applied once in the stack with `Tags.of(self)`, which CDK propagates to
every taggable resource. `Name` is set per resource and overrides the inherited
value.

---

## Deploying manually

### Selecting the environment

The deployment selector is a legacy environment name or `<account>/<environment>`
under `deployments/` - `md-preprod/dev` or `prod` today. The unique short name
`dev` continues to work.
It is resolved in this order, first match wins:

| Priority | Source                  | Example                         |
| -------- | ----------------------- | ------------------------------- |
| 1        | `--context env=<name>`  | `cdk deploy --context env=prod` |
| 2        | the `ENV` variable      | `export ENV=prod`               |
| 3        | `DEFAULT_ENV` in `app.py` | `dev`                         |

**Setting `ENV` is the recommended way.** Set it once and every later `cdk`
command in that terminal uses it, so there is no flag to forget and no risk of
running `diff` against one environment and `deploy` against another.

```bash
# WSL / Linux / macOS — set this before any cdk command
export ENV=dev
```

```powershell
# Windows PowerShell
$env:ENV = "dev"
```

Confirm it took effect before deploying — `cdk ls` prints the stack name for the
selected environment and needs no AWS credentials:

```bash
$ echo $ENV
dev
$ cdk ls
md-preproduction-use1-dev-network
```

Then run the rest with no environment flag at all:

```bash
cdk synth
cdk diff   --profile admin-dev
cdk deploy --profile admin-dev
```

Managing the variable:

| Task                       | Bash / WSL              | PowerShell                       |
| -------------------------- | ----------------------- | -------------------------------- |
| Set it                     | `export ENV=prod`       | `$env:ENV = "prod"`              |
| Check what is set          | `echo $ENV`             | `$env:ENV`                       |
| Clear it                   | `unset ENV`             | `Remove-Item Env:\ENV`           |
| Use it for one command     | `ENV=prod cdk deploy`   | `$env:ENV="prod"; cdk deploy`    |

It lasts until you clear it or close the terminal — a new terminal starts
without it and falls back to `dev`.

**Overriding for a one-off.** `--context` beats `ENV`, so you can check another
environment without disturbing your session:

```bash
export ENV=prod
cdk diff --context env=dev     # inspects dev; ENV is still prod afterwards
```

**A wrong name fails immediately**, before anything reaches AWS:

```
Unknown environment 'staging'. Expected deployments/staging/env.yaml. Known environments: md-preprod/dev, prod.
Set it with --context env=<name> or ENV=<name>.
```

> `ENV` is a generic variable name. If `cdk` ever targets an environment you did
> not expect, run `echo $ENV` first — something else in your shell may be setting it.

### A full deploy, start to finish

**dev:**

```bash
source .venv-linux/bin/activate   # 1. activate the venv (every new terminal)
export ENV=dev                    # 2. choose the environment
aws sso login --profile admin-dev # 3. sign in to the matching account

pytest -q                         # 4. does it still build?
cdk ls                            #    -> int-production-use1-dev-network
cdk diff   --profile admin-dev    #    what changes in AWS?
cdk deploy --profile admin-dev    # 5. apply it
```

**prod** is the same with two words changed:

```bash
export ENV=prod
aws sso login --profile admin-prod

cdk diff   --profile admin-prod   #    -> int-production-use1-prod-network
cdk deploy --profile admin-prod
```

Steps 1–3 are once per terminal; steps 4–5 are the loop you repeat as you work.

### Prerequisites

**An activated venv.** `cdk.json` runs `python app.py`, so you **must** be inside
one — that is what puts a plain `python` on `PATH`. Without it you get
`/bin/sh: 1: python: not found` (exit code 127), because Ubuntu only ships
`python3`. A venv built on Windows cannot be used from WSL and vice versa; keep
one per platform, both gitignored.

**AWS credentials for the right account.** Your profile must resolve to the same
`account_id` as the environment you selected, or CDK stops with:

```
Need to perform AWS calls for account X, but the current credentials are for Y
```

That check is deliberate — it stops dev config reaching the prod account.

```bash
aws sso login --profile admin-dev
aws sts get-caller-identity --profile admin-dev
```

**A bootstrapped account**, once per account *and* region:

```bash
cdk bootstrap aws://<account-id>/<region> --profile <your-profile>
```

This creates the `CDKToolkit` stack: an S3 asset bucket, an ECR repo and five IAM
roles. The important one is `cdk-hnb659fds-cfn-exec-role-...`, which
CloudFormation uses to create your resources — `AdministratorAccess` by default.
For a HIPAA account, narrow it:

```bash
cdk bootstrap aws://<account-id>/<region> \
  --cloudformation-execution-policies arn:aws:iam::aws:policy/PowerUserAccess,arn:aws:iam::aws:policy/IAMFullAccess
```

### The cdk commands

| Command      | What it does                                                                                 | Needs AWS? |
| ------------ | -------------------------------------------------------------------------------------------- | ---------- |
| `pytest -q`  | Runs the unit tests against the synthesized template.                                        | no         |
| `cdk ls`     | Lists the stack names for that environment. Confirms the config parses.                      | no         |
| `cdk synth`  | Writes the CloudFormation template to `cdk.out/`. Prints it unless you pass `--quiet`.       | no         |
| `cdk diff`   | Compares the synthesized template against what is **actually deployed**, and prints changes. | yes        |
| `cdk deploy` | Creates a change set and executes it, streaming the result.                                  | yes        |

The first three run offline because the availability zones come from the config
rather than an AWS lookup — which is also why CI can run them before assuming a
role.

`cdk diff` is the one that matters. It is read-only and safe to run as often as
you like; run it before every deploy. A `+` means a resource is being created,
`-` destroyed, and `[~]` modified — watch for `(requires replacement)`, which
means the resource is deleted and recreated.

`cdk deploy` prompts before making IAM or security-group changes. Add
`--require-approval never` to skip that (CI does), and `--progress events` to
stream CloudFormation events as they happen.

Tear down with `cdk destroy`, which honours `ENV` the same way.

### Useful flags

| Flag                         | Purpose                                          |
| ---------------------------- | ------------------------------------------------ |
| `--require-approval never` | skip the IAM/security prompt (used in CI)        |
| `--progress events`        | stream CloudFormation events                     |
| `--outputs-file out.json`  | write the VPC ID and subnet IDs to a file        |
| `--hotswap`                | non-production fast path; never use against prod |

---

## Deploying with GitHub Actions

No static AWS keys are stored anywhere: each run exchanges a short-lived GitHub
OIDC token for an IAM role.

### Prerequisites

Work through these once per AWS account before the first pipeline run. Steps 1
and 2 are the same ones you already did for local deploys.

| # | Prerequisite | How to check |
| - | ------------ | ------------ |
| 1 | An `env.yaml` with the right `account_id` | `ENV=dev cdk ls` |
| 2 | The account is bootstrapped | `aws cloudformation describe-stacks --stack-name CDKToolkit --profile <p>` |
| 3 | GitHub OIDC provider exists | `aws iam list-open-id-connect-providers --profile <p>` |
| 4 | Deploy role exists | `aws iam get-role --role-name github-oidc-cdk-deploy-dev --profile <p>` |
| 5 | A GitHub Environment named exactly like the folder | Settings → Environments |
| 6 | The role ARN written into the workflow | `grep role-to-assume .github/workflows/*.yml` |

**No GitHub secrets or variables are required.** The role ARN and region are
written directly into each workflow — see Step 4.

> **Always pass `--profile`.** Your default AWS credentials may point at a
> different account, in which case these checks report "does not exist" for
> things that are present. Confirm which account you are querying first:
>
> ```bash
> aws sts get-caller-identity --profile <your-profile> --query Account --output text
> ```
>
> It must match `account_id` in `deployments/<env>/env.yaml`.

You also need admin rights on the AWS account (to create IAM roles) and admin on
the GitHub repo (to create Environments).

#### Step 1 — Bootstrap the account

Skip if you already deployed locally; it is the same `CDKToolkit` stack.

```bash
cdk bootstrap aws://533267408704/us-east-1 --profile admin-mdpp
```

Verify:

```bash
aws cloudformation describe-stacks --stack-name CDKToolkit \
  --profile admin-mdpp --query 'Stacks[0].StackStatus' --output text
# CREATE_COMPLETE
```

#### Step 2 — Create the OIDC provider and roles

`cdk bootstrap` does **not** create these. The helper script does, and it is
idempotent — re-running updates policies in place and deletes nothing.

```bash
./scripts/create_github_oidc_roles.sh --yes \
  --account-id 533267408704 \
  --environment dev \
  --repo KahBrightTech/cognitech-AWS-CDK-repo \
  --region us-east-1 \
  --profile admin-mdpp
```

Run it with no arguments to be prompted for each value, pre-filled from your AWS
profile, the git remote and the `deployments/` folder.

It refuses to run if your credentials are for a different account, or if the
account is not bootstrapped yet. Repeat it per account — for prod, pass
`--environment prod` with that account's ID and profile.

It creates:

| Resource | Purpose |
| -------- | ------- |
| OIDC provider for `token.actions.githubusercontent.com` | lets GitHub tokens be exchanged for AWS credentials |
| `github-oidc-cdk-deploy-<env>` | assumed by the deploy job; may only `sts:AssumeRole` the `cdk-hnb659fds-*` roles |
| `github-oidc-cdk-preview-<env>` | trusted from `main` without a GitHub environment; AWS `ReadOnlyAccess` plus permission to assume only the bootstrap lookup role |

### Preview and final deployment approval

The deployment workflow has two jobs:

1. `preview` runs tests, synth and `cdk diff --no-change-set` without an
   environment approval. It uses `AWS_PREVIEW_ROLE_ARN`, not the deployment role.
2. `apply` runs only for manual `deploy` or `destroy`, after preview succeeds.
   It references the GitHub environment selected by `ENV` and applies the
   synthesized assembly uploaded by preview, rather than synthesizing again.

Configure **Settings → Environments → dev → Required reviewers** to gate the
second job. Without required reviewers, merely referencing the environment does
not require approval. Optionally prevent self-review and administrator bypass,
and restrict deployment branches to `main`. Native required reviewers for
private repositories require GitHub Enterprise; see
[GitHub's protection-rule availability](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments#required-reviewers).

Set `ENV`, `GITHUB_ENVIRONMENT`, `AWS_ROLE_ARN` and `AWS_PREVIEW_ROLE_ARN` at the top of
the deployment workflow. `AWS_REGION` is read from the merged deployment YAML.
The YAML alias connects `GITHUB_ENVIRONMENT` to the apply job's
GitHub environment, independently of the qualified deployment selector.
Re-run the role-setup script above to provision the preview
role before using this split; the existing deployment trust remains
environment-bound. Preview trust permits only `refs/heads/main`, so dispatches
from other branches cannot authenticate for preview. Its AWS-managed
`ReadOnlyAccess` is broad account read access, not a resource-scoped custom
policy; it cannot assume deployment, publishing or execution roles.

The preview artifact is retained for seven days. Approve within that period;
if it expires, start a new run to generate and review a fresh diff.

### Automatic stack-dropdown updates

The sync workflow edits files under `.github/workflows`. The built-in
`GITHUB_TOKEN` cannot push those edits, even with `contents: write`.

Create a fine-grained PAT with access to **only this repository**, granting
**Contents: read and write** and **Workflows: read and write**. Store it as
repository Actions secret **`WORKFLOW_SYNC_TOKEN`** under
**Settings → Secrets and variables → Actions**. The token's owner must have
repository write access; organizational approval policies and branch rules
still apply. Set an expiry and rotate the secret before it expires. Do not put
the token in workflow YAML.

PAT-authenticated pushes trigger other matching workflows. Sync only edits
deploy workflow files, which are outside its own push-path filters, preventing
a sync loop. If direct pushes to `main` are blocked, run
`python scripts/sync_stack_choices.py` locally and submit the generated changes
through your normal pull-request process.

Verify:

```bash
aws iam get-role --role-name github-oidc-cdk-deploy-dev \
  --profile admin-mdpp --query 'Role.Arn' --output text
# arn:aws:iam::533267408704:role/github-oidc-cdk-deploy-dev
```

Copy that ARN — it goes straight into the workflow in Step 4.

> **Pull requests need no AWS access.** `pr.yml` only runs tests and `cdk synth`,
> which work offline, and it does not request `id-token: write`. So the script
> creates no PR-time role. If you later add a credentialed `cdk diff` to the PR
> workflow, create a read-only role for it then — with the trust policy pinned
> to the `pull_request` subject.

#### Step 3 — Create the GitHub Environment

Settings → Environments → **New environment**, named **exactly** like the folder
under `deployments/`: `dev`.

The name must match. The workflow sets `environment: dev`, and the OIDC trust
policy expects the claim
`repo:KahBrightTech/cognitech-AWS-CDK-repo:environment:dev`. A mismatch fails
with `Not authorized to perform sts:AssumeRoleWithWebIdentity`.

GitHub is migrating to **immutable subject claims**, which splice the numeric
owner and repository IDs into that string:

```
repo:KahBrightTech@202037050/cognitech-AWS-CDK-repo@1383489754:environment:dev
```

Names can be recycled, IDs cannot, so the ID form is the one AWS should pin to.
`create_github_oidc_roles.sh` looks both IDs up from the GitHub API and trusts
the two forms, so the roles keep working before and after the switch. Pass
`--owner-id` / `--repo-id` if the lookup cannot reach the API.

This is also where **Required reviewers** live — add them on any environment
that should pause for approval before deploying.

The deployment environment needs no AWS secrets because authentication uses OIDC.
Configure its required reviewers to enforce approval on apply; separately add
the repository secret `WORKFLOW_SYNC_TOKEN` for automatic dropdown updates.

#### Step 4 — Put the IAM role ARN in the workflow

**This is where the IAM role goes** — written directly into the workflow, not
stored as a secret:

```yaml
- name: Configure AWS credentials
  uses: aws-actions/configure-aws-credentials@v4
  with:
    role-to-assume: arn:aws:iam::533267408704:role/github-oidc-cdk-deploy-dev
    aws-region: us-east-1
    role-session-name: cdk-deploy-dev-${{ github.run_id }}
```

Get the exact ARN with:

```bash
aws iam get-role --role-name github-oidc-cdk-deploy-dev \
  --profile admin-mdpp --query 'Role.Arn' --output text
```

**Why this is safe.** A role ARN is not a credential — it is an identifier. What
actually stops anyone else assuming the role is its **trust policy**, which only
accepts an OIDC token from this repository carrying the claim
`environment:dev`. Publishing the ARN does not weaken that.

The account ID inside the ARN is likewise already in
`deployments/md-preprod/base.yaml`, so putting it in the workflow exposes nothing new.

The workflow reads the effective `region` and `account_id` from the merged
deployment configuration. Both credential steps use that region and check the
assumed account against the configuration. If you override the account, update
the deploy and preview role ARNs to match it.

> If you would rather keep the ARN out of the repo, use a GitHub Environment
> secret instead:
> `role-to-assume: ${{ secrets.AWS_DEPLOY_ROLE_ARN }}`, with the secret defined
> on each Environment. GitHub scopes secrets per environment, so the same name
> resolves to the right ARN in each workflow.

### Running a deploy

There is **one workflow per environment**, so there is nothing to pick and no
way to run against the wrong account by mistake:

| Workflow file | Shows in Actions as | Deploys | Into |
| ------------- | ------------------- | ------- | ---- |
| `deploy-primary-mdpp-dev.yml` | Deploy primary mdpp dev | `deployments/md-preprod/dev/` plus account defaults | md-preproduction `533267408704`, us-east-1 |

The naming pattern is `deploy-<region role>-<account>-<environment>`, so a second
region would be `deploy-secondary-mdpp-dev.yml` and another account
`deploy-primary-intprod-prod.yml`.

#### How it runs: review first, then act

Nothing is ever created or deleted automatically. A push shows you the diff; you
then choose what to do with it.

**1. Push to `main` → `cdk diff` only.**

```yaml
on:
  push:
    branches: [main]
    paths:
      - "deployments/md-preprod/dev/**" # this environment's config
      - "deployments/md-preprod/base.yaml" # inherited account defaults
      - "src/**"                  # shared constructs and stacks
      - "app.py"
      - "cdk.json"
      - "requirements*.txt"
      - ".github/workflows/deploy-primary-mdpp-dev.yml"
```

The run stops after the diff, which is written to the **run summary** — open the
run and read it at the top, no log digging. The deploy and destroy steps are
guarded by `if: inputs.action == ...`, and a push supplies no inputs, so they
cannot fire.

The `paths` filter keeps environments independent. Editing
`deployments/prod/env.yaml` does **not** match this list, so it will not trigger
a dev run. Editing `src/` matches *every* environment's workflow, which is
correct — shared construct code changes them all.

**2. Reviewed it? → Actions → the workflow → Run workflow**, and pick:

| `action` | What happens |
| -------- | ------------ |
| `diff` (default) | Re-runs the diff. Changes nothing. |
| `deploy` | Diff, then `cdk deploy` — creates or updates the stack. |
| `destroy` | Diff, then `cdk destroy` — **deletes the stack and everything in it.** |

`cdk diff` runs first in all three cases, so the log always records what the run
was about to do.

To deploy everything except EKS, select **action: deploy**, **stacks: all**,
and choose **exclude: md-preproduction-use1-dev-eks** from the dropdown.
This also skips the cluster's nested access entries,
node groups, add-ons, Karpenter and Helm applications. All configuration and
synthesized stacks remain available for a later run.

`exclude` is a single-choice dropdown: **none** (the default) or one stack.
GitHub Actions does not support multi-select dropdowns. The existing sync workflow
updates both the stack and exclusion dropdowns from `cdk list`, including future
stacks, without maintaining another list. Choose **none** to preserve
the existing `all` behavior; exclusions are only accepted with `stacks: all`.
Unknown/ambiguous names and excluding every stack fail before AWS authentication.
The run summary lists selected and excluded stacks, and apply uses exactly the
targets reviewed by preview.

With exclusions, CDK runs `--exclusively` so it cannot silently add excluded
stacks. Deploy/diff rejects a selection that needs an excluded prerequisite;
destroy rejects deleting a prerequisite of an excluded stack. Adjust the exclusion
list to keep these dependencies together. Exclusions do not delete existing
stacks and apply only to that workflow run, not local `cdk deploy --all` commands.

> **Destroy needs explicit confirmation.** Type `dev` into the confirm box or the
> job fails before it reaches AWS:
>
> ```
> Error: Destroy requires the confirm box to contain exactly: dev
> ```
>
> There is no retention policy on the VPC, so destroy really does delete it.

To gate this further, add **Required reviewers** to the `dev` GitHub Environment
— the run then pauses before *any* step until someone approves. That is how you
would protect a production environment.

Add the same `on:` block to each new environment's workflow, changing only the
environment configuration path, account base path (when grouped), and the
workflow's own filename.

Each workflow explicitly selects its deployment and GitHub/OIDC environment:

```yaml
env:
  ENV: md-preprod/dev
  GITHUB_ENVIRONMENT: &deployment_environment dev
...
    environment: *deployment_environment # required reviewers live here
    role-to-assume: arn:aws:iam::533267408704:role/github-oidc-cdk-deploy-dev
    aws-region: ${{ env.AWS_REGION }} # read from merged deployment config
```

> **The job's `environment:` must match the GitHub Environment name**, because the OIDC trust policy
> expects the claim `repo:<org>/<repo>:environment:dev` (or its immutable
> `repo:<org>@<id>/<repo>@<id>:environment:dev` form). The *file name* and the
> `name:` field can be anything you like. It is separate from the deployment
> selector: `ENV=md-preprod/dev` continues to use GitHub Environment `dev`,
> preserving its approvals and OIDC trust. Destroy confirmation also remains `dev`.

What runs, in order:

| Step | Needs AWS? | When |
| ---- | ---------- | ---- |
| Confirm check (destroy only) | no | `action: destroy` |
| Install Python, Node and the CDK CLI | no | always |
| `pytest -q` | no | always |
| `cdk synth --quiet` | no | always |
| Assume the deploy role via OIDC | — | always |
| `cdk diff` | yes | always |
| `cdk deploy` | yes | `action: deploy` |
| `cdk destroy --force` | yes | `action: destroy` |

### On every pull request

`pr.yml` discovers legacy and account-grouped environments, then runs `pytest`
plus `cdk synth` for every discovered environment in parallel. No static matrix
needs updating when adding an environment. It needs no AWS credentials and no secrets, because the availability
zones come from the config rather than an AWS lookup.

### Adding an environment

1. Add `deployments/<account>/base.yaml` for shared defaults and
   `deployments/<account>/<name>/env.yaml` for environment overrides and resources.
   Alternatively, keep the legacy self-contained `deployments/<name>/env.yaml`.
2. Bootstrap that account and region (Step 1).
3. Run the OIDC script with `--environment <name>` (Step 2).
4. Create the GitHub Environment with that name (Step 3).
5. Copy `.github/workflows/deploy-primary-mdpp-dev.yml` to a new file, then
   change `name:`, the `concurrency.group`, `GITHUB_ENVIRONMENT`, `ENV`,
   the preview/deploy role ARNs, and the environment-specific paths under
   `on.push.paths`. For grouped deployments, watch both the environment folder
   and its account `base.yaml`. Keep the workflow's own filename in the filter.
6. Run `python scripts/sync_stack_choices.py` to refresh the stack dropdown.
   PR discovery includes the new deployment automatically.

### Which role does what

The deploy role never creates a VPC. It only creates and executes a change set;
CloudFormation does the work using the execution role from `cdk bootstrap`.

```
GitHub job
  └─ OIDC token → github-oidc-cdk-deploy-<env>   (no resource permissions)
       └─ sts:AssumeRole → cdk-hnb659fds-deploy-role   (CreateChangeSet)
            └─ iam:PassRole → cdk-hnb659fds-cfn-exec-role
                 └─ CloudFormation assumes it and calls ec2:CreateVpc, ...
```

So a compromised runner cannot call `ec2:*` or `iam:*` directly — it has to go
through a template and visible stack events. The exec role's policy is the real
blast radius, which is why narrowing `--cloudformation-execution-policies` at
bootstrap time matters for a HIPAA account.

| Symptom | Role at fault |
| ------- | ------------- |
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | GitHub Environment name does not match the OIDC trust policy |
| `not authorized to perform: iam:PassRole on .../cfn-exec-role` | deploy role, or a bootstrap/qualifier mismatch |
| Fails before any stack events appear | deploy or file-publishing role |
| Stack rolls back with `AccessDenied` on `ec2:CreateVpc` | cfn-exec role — re-bootstrap with broader policies |

---

## Adding constructs and stacks

1. **Construct** — new file in `src/cognitech_cdk/constructs/`, subclassing
   `Construct`, taking `common: Common` plus its own frozen props dataclass as
   keyword-only arguments. Pass the actual environment name as a naming
   prefix: `common.name(environment_name, ...)` (or
   `common.abbreviated_name(environment_name, ...)` where a short name cap applies).
   Never substitute `network.name`, `environment_abr` or the account folder for
   the environment folder name. Do not
   re-apply the common tags — the stack already tags the whole tree.
2. **Config** — add a `from_dict` to the props dataclass and a field on
   `Environment` in `src/cognitech_cdk/common/environment.py`, then add the key
   to every `deployments/<env>/env.yaml`.
3. **Stack** — add the construct to an existing stack, or add a module under
   `src/cognitech_cdk/stacks/` and register it in `app.py`. New deployment stacks
   must inherit `EnvironmentStack` and use `self.resource_name(...)` for
   generated AWS names and `self.output(...)` for exports. This automatically
   applies `{account_name}-{region_prefix}-{environment}-{resource...}` and
   common tags. When a construct generates names itself, pass
   `environment.name` explicitly. Preserve explicit name overrides, imported
   resources and AWS service-specific name limits.
4. **Test** — add focused assertions in `tests/unit/` for generated names,
   including a case where the environment folder differs from `network.name`.
   Verify the environment prefix is present exactly once.

Nothing has to be added to the deploy workflows: they ask `cdk list` what the
environment builds, and the `sync-stack-choices` workflow rewrites their stack
dropdown from the same source once the change is on `main`. `pytest` fails if a
committed dropdown no longer matches the app, so the fix is to run
`python scripts/sync_stack_choices.py` and commit the result.

Suggested stack grouping, roughly one per lifecycle:

| Stack                 | Holds                                                    |
| --------------------- | -------------------------------------------------------- |
| `network_stack.py`  | VPC, subnets, VPC endpoints, transit gateway attachments |
| `security_stack.py` | security groups, WAF                                     |
| `iam_stack.py`      | IAM service roles and EC2 instance profiles              |
| `platform_stack.py` | SSM parameters, secrets, ECR                             |
| `edge_stack.py`     | ALB/NLB, target groups, ACM certificates, Route 53       |
| `data_stack.py`     | RDS, DynamoDB, EFS, OpenSearch                           |
| `compute_stack.py`  | EC2, launch templates, ASGs, ECS, EKS, Lambda            |

The VPC is a normal `ec2.IVpc`, so anything downstream can use it directly:

```python
stack.network.vpc                          # ec2.IVpc
stack.network.public_subnets               # list[ec2.ISubnet]
stack.network.private_subnets              # list[ec2.ISubnet]
stack.network.subnet_selection("private")  # for vpc_subnets=
```

Between stacks, pass the construct object into the second stack's constructor —
CDK creates the export/import and orders the deployments. Avoid circular
references; if two stacks need each other, the shared piece belongs in a third
stack or in SSM Parameter Store.

---

## Troubleshooting

| Symptom                                                                            | Cause and fix                                                            |
| ---------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| `/bin/sh: 1: python: not found` / `Subprocess exited with error 127`           | No activated venv, or a Windows venv used from WSL.                      |
| `ModuleNotFoundError: No module named 'yaml'`                                    | `pip install -r requirements-dev.txt`                                  |
| Pylance says`Import "aws_cdk" could not be resolved`                             | VS Code has an interpreter with no packages, or the wrong workspace root. See **Editor setup** below. |
| Pylance says`Import "cognitech_cdk..." could not be resolved`                    | `src/` is not on the analysis path. See **Editor setup** below.          |
| `azs must be between 1 and 4`                                                    | `azs` in `env.yaml` is outside 1–4.                                 |
| `lists N CIDRs but azs is M`                                                     | Give one CIDR per AZ, in zone order.                                     |
| `subnet CIDR ... is outside the VPC range`                                       | The range is not inside `cidr_block`.                                  |
| `subnet CIDRs ... overlap`                                                       | Two explicit ranges collide.                                             |
| `no free /N block left`                                                          | `cidr_mask` is too large for the VPC; widen `cidr_block` or lower the mask. |
| `private subnets need at least one NAT gateway`                                  | Set`private_subnets: false`, or raise `nat_gateways`.                |
| `points at '...', which is not a group in this environment`                      | A rule's`source`/`destination` is a typo. Use a group name from the same list, a CIDR, an `sg-` id or a `pl-` id. |
| `'...' is defined twice` / `duplicate ingress rule`                            | Two groups share a name, or a group repeats the same peer and ports.     |
| `allow_all_outbound is true`                                                     | A group lists`egress` rules and leaves outbound open; drop one.        |
| `ports must be a number` / `outside 0-65535` / `runs backwards`              | Use`443` or `30000-32767`, low end first.                            |
| `common.tags is missing ...`                                                     | Add the required tag keys.                                               |
| `Need to perform AWS calls for account X, but the current credentials are for Y` | `account_id` does not match your profile.                              |
| `ExpiredToken` / `InvalidClientTokenId`                                        | `aws sso login --profile <your-profile>`                               |
| `Not authorized to perform sts:AssumeRoleWithWebIdentity`                        | The `sub` in the token does not match the role's trust policy. Re-run `scripts/create_github_oidc_roles.sh` — it trusts both the name-based and the immutable ID-based claim. Otherwise check the GitHub Environment name matches the folder under `deployments/`. |
| `This CDK deployment requires bootstrap stack version X`                         | Re-run`cdk bootstrap`.                                                 |

### Editor setup

The repo lives on the WSL filesystem, so there are two virtual environments:

| Venv          | Used by                                  |
| ------------- | ---------------------------------------- |
| `.venv-linux` | running `pytest` and `cdk` from WSL/bash |
| `.venv-win`   | Pylance when VS Code runs on Windows     |

Both are gitignored. Recreate either with:

```bash
# WSL / Linux
python3 -m venv .venv-linux && source .venv-linux/bin/activate
pip install -r requirements-dev.txt
```

```powershell
# Windows
python -m venv .venv-win
.\.venv-win\Scripts\python.exe -m pip install -r requirements-dev.txt
```

**VS Code reads `.vscode/settings.json` from the workspace root.** If you open a
*parent* folder instead of this repo, the repo's own settings are ignored and every
import looks unresolved — including `aws_cdk`. Two ways to fix it:

- Open this repo directly: **File → Open Folder** → `cognitech-AWS-CDK-repo`, or
- keep a `.vscode/settings.json` in the parent folder with each path prefixed by
  `cognitech-AWS-CDK-repo/`.

Then run **Python: Select Interpreter** and pick the one matching how the folder
was opened — `.venv-win\Scripts\python.exe` on Windows, or `.venv-linux/bin/python`
after **WSL: Reopen Folder in WSL**.

The settings that matter either way:

```jsonc
{
  "python.defaultInterpreterPath": "${workspaceFolder}/.venv-win/Scripts/python.exe",
  // without this, cognitech_cdk.* imports never resolve
  "python.analysis.extraPaths": ["${workspaceFolder}/src"]
}
```
