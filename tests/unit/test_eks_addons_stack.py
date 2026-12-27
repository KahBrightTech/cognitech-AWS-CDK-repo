"""EKS add-ons, Karpenter and Helm apps, built as nested stacks of the EKS stack."""

import base64
import json

import aws_cdk as cdk
import pytest
import yaml
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_iam as iam
from aws_cdk.assertions import Match, Template

from cognitech_cdk.common.environment import load_environment, load_environment_config
from cognitech_cdk.constructs.eks import EksProps
from cognitech_cdk.constructs.eks_addons import NATIVE_ADDONS, EksAddonsProps, KarpenterProps
from cognitech_cdk.stacks.eks_stack import EksStack
from cognitech_cdk.stacks.network_stack import NetworkStack

NETWORK = "name: test\ncidr_block: 10.20.0.0/16\nazs: 2"
EKS = """
- name: main
  role: eks-cluster
  subnet_tier: public
  node_groups:
  - {name: general, role: eks-nodes, subnet_tier: public, instance_types: [t3.medium], min_size: 1, desired_size: 1, max_size: 2}
"""
ADDONS = """
- cluster: main
  addons:
  - name: vpc-cni
  - name: coredns
  - name: kube-proxy
  - name: eks-pod-identity-agent
  - name: aws-ebs-csi-driver
  - name: aws-efs-csi-driver
  - name: aws-fsx-csi-driver
  - name: aws-secrets-store-csi-driver-provider
  - name: metrics-server
  - name: external-dns
    hosted_zone_ids: [Z0123456789ABC]
  - name: cert-manager
  - name: amazon-cloudwatch-observability
    configuration_values: {containerLogs: {enabled: true}}
  aws_load_balancer_controller: {enabled: true}
  helm_charts:
  - name: ingress-nginx
    chart: ingress-nginx
    repository: https://kubernetes.github.io/ingress-nginx
    version: 4.11.2
"""
TYPED = """
- cluster: main
  addons:
  - name: vpc-cni
  - name: coredns
  - name: kube-proxy
  - name: eks-pod-identity-agent
  - name: aws-ebs-csi-driver
  aws_load_balancer_controller: {enabled: true}
  storage_class: {name: gp3}
  load_balancer_defaults:
    certificate: dev
    security_groups: [alb]
    group_name: shared
  karpenter:
    node_role: eks-nodes
    replicas: 1
    security_groups: [alb]
    node_pool: {instance_categories: [t, m], cpu_limit: 8}
  argocd:
    host: argocd.dev.example.com
  nginx_ingress:
  - name: public
    replica_count: 1
  gateway_api:
    service: {}
  kubecost: {}
  awx_operator:
    create_instance: true
    host: awx.dev.example.com
"""


def _stacks(write_env, addons=ADDONS, eks=EKS, *, key_pair_name="key-pair"):
    environment = load_environment("test", root=write_env(NETWORK))
    env = cdk.Environment(account=environment.account_id, region=environment.region)
    app = cdk.App()
    network = NetworkStack(app, "test-network", environment=environment, env=env)
    deps = cdk.Stack(app, "deps", env=env)
    roles = {
        "eks-cluster": iam.Role(deps, "Cluster", assumed_by=iam.ServicePrincipal("eks.amazonaws.com")),
        "eks-nodes": iam.Role(deps, "Nodes", assumed_by=iam.ServicePrincipal("ec2.amazonaws.com")),
    }
    groups = {"alb": ec2.SecurityGroup(deps, "Alb", vpc=network.network.vpc)}
    certificate = acm.Certificate(deps, "Cert", domain_name="*.dev.example.com")
    groups["x"] = ec2.SecurityGroup(deps, "Sg", vpc=network.network.vpc)
    groups["eks-nodes"] = ec2.SecurityGroup(deps, "NodesSg", vpc=network.network.vpc)
    groups["nginx-nlb"] = ec2.SecurityGroup(deps, "NginxNlbSg", vpc=network.network.vpc)
    eks_stack = EksStack(
        app, "test-eks", environment=environment, env=env,
        props=EksProps.from_dict(yaml.safe_load(eks), base_dir=_repo_root()), network=network.network,
        security_groups=groups, roles=roles,
        key_pairs={key_pair_name: ec2.KeyPair.from_key_pair_name(deps, "KeyPair", "test-key-pair")},
        addons=EksAddonsProps.from_dict(yaml.safe_load(addons), base_dir=_repo_root()),
        certificates={"dev": certificate},
    )
    return eks_stack, _addons(eks_stack)


def _addons(eks_stack, cluster="main"):
    """All add-on nested stacks of one cluster, read as a single template."""
    resources = {}
    for group, nested in eks_stack.nested_stacks[cluster].items():
        if group in ("CoreAddons", "Karpenter", "Addons", "Apps"):
            resources.update(Template.from_stack(nested).to_json()["Resources"])
    return Template.from_json({"Resources": resources})


def _nested_order(eks_stack, cluster="main"):
    """Nested stack group -> the groups it depends on, from the parent template."""
    template = Template.from_stack(eks_stack).to_json()["Resources"]
    ids = {eks_stack.get_logical_id(stack.nested_stack_resource): group
           for group, stack in eks_stack.nested_stacks[cluster].items()}
    return {
        ids[key]: {ids[d] for d in resource.get("DependsOn", []) if d in ids}
        for key, resource in template.items() if key in ids
    }


def _repo_root():
    from pathlib import Path
    return Path(__file__).resolve().parents[2]


def test_dev_system_and_optional_application_scheduling(write_env):
    text = (_repo_root() / "deployments/md-preprod/dev/env.yaml").read_text()
    active = load_environment_config("md-preprod/dev")
    assert active["eks"][0]["compute"]["node_groups"][0]["desired_size"] == 2
    assert active["eks"][0]["compute"]["karpenter"]["node_role"] == "eks-nodes"
    compute = active["eks"][0]["compute"]
    addons_text = text.split("\neks_addons:\n", 1)[1]
    assert "CriticalAddonsOnly" not in addons_text
    addons = active["eks_addons"]
    optional_settings = yaml.safe_load("\n".join(
        line.removeprefix("    #   ")
        for line in addons_text.splitlines() if line.startswith("    #   ")
    ))
    addons[0]["gateway_api"] = optional_settings["gateway_api"]
    eks = yaml.safe_load(EKS)
    del eks[0]["node_groups"]
    eks[0]["compute"] = compute
    stack, template = _stacks(
        write_env, yaml.safe_dump(addons), yaml.safe_dump(eks),
        key_pair_name=active["key_pairs"][0]["name"],
    )
    system_selector = {"workload-type": "system"}
    system_toleration = {
        "key": "workload-type", "operator": "Equal", "value": "system", "effect": "NoSchedule",
    }
    nodes = Template.from_stack(stack.nested_stacks["main"]["NodeGroups"])
    nodes.has_resource_properties("AWS::EKS::Nodegroup", {
        "Labels": system_selector,
        "Taints": [{"Key": "workload-type", "Value": "system", "Effect": "NO_SCHEDULE"}],
    })
    native = {
        resource["Properties"]["AddonName"]: json.loads(resource["Properties"].get("ConfigurationValues", "{}"))
        for resource in template.find_resources("AWS::EKS::Addon").values()
    }

    def assert_system(settings):
        assert settings["nodeSelector"] == system_selector
        assert system_toleration in settings["tolerations"]

    for name in ("coredns", "metrics-server", "external-dns", "cert-manager"):
        assert_system(native[name])
    for name in ("aws-ebs-csi-driver", "aws-efs-csi-driver", "aws-fsx-csi-driver"):
        assert_system(native[name]["controller"])
        assert "nodeSelector" not in native[name]["node"]
    assert native["aws-ebs-csi-driver"]["node"]["tolerateAllTaints"] is True
    for name in ("aws-efs-csi-driver", "aws-fsx-csi-driver"):
        assert native[name]["node"]["tolerations"] == [{"operator": "Exists"}]
    for name in ("vpc-cni", "kube-proxy"):
        assert native[name] == {}
    assert native["eks-pod-identity-agent"] == {"tolerations": [{"operator": "Exists"}]}
    for component in ("cainjector", "webhook"):
        assert_system(native["cert-manager"][component])
    cloudwatch = native["amazon-cloudwatch-observability"]
    for component in ("manager", "kubeStateMetrics"):
        assert_system(cloudwatch[component])
    assert cloudwatch["tolerations"] == [{"operator": "Exists"}]
    assert "nodeSelector" not in cloudwatch
    charts = {
        name: json.loads(_values(chart)) for name, chart in _charts(template).items()
        if "Values" in chart["Properties"]
    }
    assert "secrets-store-csi-driver-provider-aws" not in charts
    secrets = native["aws-secrets-store-csi-driver-provider"]
    assert secrets["tolerations"] == [{"operator": "Exists"}]
    assert secrets["secrets-store-csi-driver"]["linux"]["tolerations"] == [{"operator": "Exists"}]
    assert "nodeSelector" not in secrets
    for name in ("karpenter", "aws-load-balancer-controller"):
        assert_system(charts[name])
    assert_system(charts["argocd"]["global"])
    assert charts["argocd"]["redis-ha"]["enabled"] is False
    assert "nginx-ingress-public" not in charts
    gateway = charts["nginx-gateway-fabric"]
    assert_system(gateway["nginxGateway"])
    assert_system(gateway["nginx"]["pod"])
    assert_system(gateway["certGenerator"])
    awx = charts["awx-operator"]
    assert_system(awx["operator-controller"]["spec"]["template"]["spec"])
    assert awx["AWX"] == {"enabled": False}
    spec = _awx_instance(template)["spec"]
    for key in ("node_selector", "postgres_selector"):
        assert yaml.safe_load(spec[key]) == {"karpenter.sh/nodepool": "int-production-test-nodepool"}


def test_dev_enabled_applications_and_compute(write_env):
    active = load_environment_config("md-preprod/dev")
    eks = yaml.safe_load(EKS)
    del eks[0]["node_groups"]
    eks[0]["compute"] = active["eks"][0]["compute"]
    stack, template = _stacks(
        write_env, yaml.safe_dump(active["eks_addons"]), yaml.safe_dump(eks),
        key_pair_name=active["key_pairs"][0]["name"],
    )
    charts = _charts(template)
    assert set(charts) == {
        "karpenter", "aws-load-balancer-controller",
        "argocd", "awx-operator", "external-secrets",
    }
    argocd = json.loads(_values(charts["argocd"]))
    assert argocd["global"]["domain"] == "argocd.dev.titancoretech.net"
    assert argocd["server"]["ingress"]["annotations"]["alb.ingress.kubernetes.io/group.name"] == "dev-shared"
    connector = yaml.safe_load(argocd["configs"]["cm"]["dex.config"])["connectors"][0]
    assert connector["type"] == "saml"
    saml = connector["config"]
    assert saml["redirectURI"] == "https://argocd.dev.titancoretech.net/api/dex/callback"
    assert saml["entityIssuer"] == saml["redirectURI"]
    idp = yaml.safe_load(
        (_repo_root() / active["eks_addons"][0]["argocd"]["sso"]["idp_file"]).read_text()
    )
    assert saml["ssoURL"] == idp["sso_url"]
    assert saml["ssoIssuer"] == saml["ssoURL"]
    assert saml["emailAttr"] == saml["usernameAttr"] == saml["groupsAttr"] == "email"
    assert base64.b64decode(saml["caData"]).decode() == (
        _repo_root() / "policies/argocd-identity-center-signing-cert.pem"
    ).read_text().strip()
    awx_resource = _awx_instance(template)
    assert awx_resource["metadata"]["name"] == "awx" and awx_resource["metadata"]["namespace"] == "awx"
    awx = awx_resource["spec"]
    assert json.loads(_values(charts["awx-operator"]))["AWX"] == {"enabled": False}
    assert awx["ingress_type"] == "ingress"
    assert awx["hostname"] == "awx.dev.titancoretech.net"
    assert yaml.safe_load(awx["node_selector"]) == {"karpenter.sh/nodepool": "int-production-test-nodepool"}
    assert awx["postgres_data_volume_init"] is True
    settings = {item["setting"]: item["value"] for item in awx["extra_settings"]}
    assert settings["SOCIAL_AUTH_SAML_SP_ENTITY_ID"] == "'https://awx.dev.titancoretech.net'"
    assert settings["SOCIAL_AUTH_SAML_ORG_INFO"]["en-US"]["url"] == "https://awx.dev.titancoretech.net"
    assert settings["SOCIAL_AUTH_SAML_ENABLED_IDPS"]["idc"]["entity_id"].startswith("https://portal.sso.")
    assert settings["SOCIAL_AUTH_SAML_TECHNICAL_CONTACT"]["emailAddress"] == "someone@example.com"
    assert awx["extra_settings_files"] == {"secrets": [{"name": "awx-saml-sp", "key": "saml_sp.py"}]}
    awx_annotations = yaml.safe_load(awx["ingress_annotations"])
    assert awx_annotations["alb.ingress.kubernetes.io/group.name"] == "dev-shared"
    manifests = json.dumps(template.find_resources("Custom::AWSCDK-EKS-KubernetesResource"))
    assert "NodePool" in manifests
    assert "SecretProviderClass" not in manifests
    external = json.loads(_values(charts["external-secrets"]))
    assert external["serviceAccount"]["name"] == "external-secrets"
    assert "ClusterSecretStore" in manifests
    assert "/awx/saml-sp" in manifests
    assert "secretsmanager:GetSecretValue" in json.dumps(template.to_json())
    assert _nested_order(stack)["Apps"] >= {"Karpenter", "Addons"}


def test_every_requested_native_addon_is_separate(write_env):
    eks_stack, template = _stacks(write_env)
    found = {
        resource["Properties"]["AddonName"]
        for resource in template.find_resources("AWS::EKS::Addon").values()
    }
    assert found == set(NATIVE_ADDONS)
    Template.from_stack(eks_stack).resource_count_is("AWS::EKS::Addon", 0)
    core = Template.from_stack(eks_stack.nested_stacks["main"]["CoreAddons"]).find_resources("AWS::EKS::Addon")
    assert {r["Properties"]["AddonName"] for r in core.values()} == {
        "vpc-cni", "coredns", "kube-proxy", "eks-pod-identity-agent",
    }
    assert _nested_order(eks_stack)["CoreAddons"] == {"NodeGroups"}


def test_service_account_generated_pod_identity_role(write_env):
    raw = yaml.safe_load(EKS)
    raw[0]["namespaces"] = [{"name": "apps"}]
    raw[0]["service_accounts"] = [{
        "name": "reader", "namespace": "apps", "identity": "pod_identity",
        "policy": {
            "Version": "2012-10-17", "Statement": [{
                "Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
                "Resource": "arn:aws:secretsmanager:us-east-1:111122223333:secret:example-abcdef",
            }],
        },
    }]
    stack, _ = _stacks(write_env, eks=yaml.safe_dump(raw))
    access = Template.from_stack(stack.nested_stacks["main"]["Access"])
    access.has_resource_properties("AWS::EKS::PodIdentityAssociation", {
        "Namespace": "apps", "ServiceAccount": "reader", "RoleArn": Match.any_value(),
    })
    access.has_resource_properties("AWS::IAM::Role", {
        "AssumeRolePolicyDocument": {"Statement": [Match.object_like({
            "Action": ["sts:AssumeRole", "sts:TagSession"],
            "Principal": {"Service": "pods.eks.amazonaws.com"},
        })]},
    })
    association = next(iter(access.find_resources("AWS::EKS::PodIdentityAssociation").values()))
    assert association["DependsOn"]
    resources = json.dumps(access.find_resources("Custom::AWSCDK-EKS-KubernetesResource"))
    assert "eks.amazonaws.com/role-arn" not in resources


def test_secrets_store_helm_and_secret_provider_class_ordering(write_env):
    raw = yaml.safe_load(TYPED)
    raw[0]["secrets_store_csi"] = {}
    raw[0]["secret_provider_classes"] = [{
        "name": "app-secrets", "namespace": "apps",
        "parameters": {"usePodIdentity": "true", "objects": '- objectName: example\n  objectType: secretsmanager\n'},
    }]
    cluster = yaml.safe_load(EKS)
    cluster[0]["oidc_provider"] = True
    cluster[0]["namespaces"] = [{"name": "apps"}]
    cluster[0]["service_accounts"] = [
        {"name": "reader", "namespace": "apps", "identity": "pod_identity"},
        {"name": "reader-irsa", "namespace": "apps", "identity": "irsa"},
    ]
    stack, template = _stacks(write_env, addons=yaml.safe_dump(raw), eks=yaml.safe_dump(cluster))
    chart = _charts(template)["secrets-store-csi-driver-provider-aws"]
    assert chart["Properties"]["Version"] == "3.1.4"
    assert chart["Properties"]["Wait"] is True
    values = json.loads(_values(chart))
    assert values["secrets-store-csi-driver"]["install"] is True
    assert values["tolerations"] == [{"operator": "Exists"}]
    assert values["secrets-store-csi-driver"]["linux"]["tolerations"] == [{"operator": "Exists"}]
    resources = Template.from_stack(stack.nested_stacks["main"]["Addons"]).find_resources(
        "Custom::AWSCDK-EKS-KubernetesResource"
    )
    spc = next(r for r in resources.values() if "SecretProviderClass" in r["Properties"]["Manifest"])
    obj = json.loads(spc["Properties"]["Manifest"])[0]
    assert obj["spec"]["provider"] == "aws"
    assert obj["spec"]["parameters"]["usePodIdentity"] == "true"
    assert any("SecretsStoreCsi" in dependency for dependency in spc["DependsOn"])
    assert "Access" in _nested_order(stack)["Addons"]
    assert obj["metadata"]["namespace"] == "apps"


@pytest.mark.parametrize("settings, message", [
    ({"secrets_store_csi": {}, "addons": [{"name": "aws-secrets-store-csi-driver-provider"}]},
     "not both"),
    ({"secret_provider_classes": [{"name": "example", "parameters": {"objects": "[]"}}]},
     "need secrets_store_csi"),
    ({"secrets_store_csi": {"values": {"secrets-store-csi-driver": {"install": False}}}},
     "must stay enabled"),
    ({"secrets_store_csi": {}, "secret_provider_classes": [{"name": "example", "parameters": {}}]},
     "parameters.objects"),
])
def test_invalid_secrets_store_configuration(settings, message):
    with pytest.raises(ValueError, match=message):
        EksAddonsProps.from_dict([{
            "cluster": "main", "aws_load_balancer_controller": {"enabled": False}, **settings,
        }])


def test_native_secrets_provider_can_create_irsa_class(write_env):
    raw = yaml.safe_load(ADDONS)
    raw[0]["secret_provider_classes"] = [{
        "name": "app-secrets",
        "parameters": {"usePodIdentity": "false", "objects": '- objectName: example\n  objectType: secretsmanager\n'},
    }]
    _, template = _stacks(write_env, addons=yaml.safe_dump(raw))
    manifests = template.find_resources("Custom::AWSCDK-EKS-KubernetesResource")
    spc = next(r for r in manifests.values() if "SecretProviderClass" in r["Properties"]["Manifest"])
    assert any("AwsSecretsStoreCsiDriverProviderAddon" in dependency for dependency in spc["DependsOn"])


def test_aws_addons_use_pod_identity_roles(write_env):
    eks_stack, template = _stacks(write_env)
    addons = {
        resource["Properties"]["AddonName"]: resource
        for resource in template.find_resources("AWS::EKS::Addon").values()
    }
    for name in ("aws-ebs-csi-driver", "external-dns", "amazon-cloudwatch-observability"):
        association = addons[name]["Properties"]["PodIdentityAssociations"][0]
        assert association["ServiceAccount"] == NATIVE_ADDONS[name].service_account
    assert "PodIdentityAssociations" not in addons["cert-manager"]["Properties"]
    assert json.loads(addons["amazon-cloudwatch-observability"]["Properties"]["ConfigurationValues"]) == {
        "containerLogs": {"enabled": True}
    }
    template.has_resource_properties("AWS::IAM::Role", {
        "AssumeRolePolicyDocument": {"Statement": [Match.object_like({
            "Action": ["sts:AssumeRole", "sts:TagSession"],
            "Principal": {"Service": "pods.eks.amazonaws.com"},
        })]},
    })
    policies = json.dumps(template.find_resources("AWS::IAM::Policy"))
    assert "hostedzone/Z0123456789ABC" in policies
    # Pod Identity add-ons wait for the agent, which is in the CoreAddons stack.
    assert "CoreAddons" in _nested_order(eks_stack)["Addons"]


@pytest.mark.parametrize("staging, email", [(False, None), (True, "acme@example.com")])
def test_cert_manager_route53_cluster_issuer(write_env, staging, email):
    raw = yaml.safe_load(ADDONS)
    cert_manager = next(item for item in raw[0]["addons"] if item["name"] == "cert-manager")
    cert_manager.update({
        "pod_identity": True,
        "cluster_issuer": {
            "name": "letsencrypt-route53", "dns_zone": "example.com", "staging": staging,
            **({"email": email} if email is not None else {}),
        },
    })
    _, template = _stacks(write_env, addons=yaml.safe_dump(raw))
    template.has_resource_properties("AWS::EKS::PodIdentityAssociation", {
        "Namespace": "cert-manager", "ServiceAccount": "cert-manager",
        "RoleArn": Match.any_value(),
    })
    cert_manager_addon = next(
        resource for resource in template.find_resources("AWS::EKS::Addon").values()
        if resource["Properties"]["AddonName"] == "cert-manager"
    )
    assert "PodIdentityAssociations" not in cert_manager_addon["Properties"]
    lookups = template.find_resources("Custom::DeployTimeLookup")
    zone_id, lookup = next(
        (key, resource) for key, resource in lookups.items()
        if resource["Properties"].get("Kind") == "HostedZone"
    )
    assert lookup["Properties"]["ZoneName"] == "example.com"
    assert lookup["Properties"]["Private"] == "false"
    manifests = template.find_resources("Custom::AWSCDK-EKS-KubernetesResource")
    issuer = next(resource for key, resource in manifests.items() if "CertManagerClusterIssuer" in key)
    manifest_json = issuer["Properties"]["Manifest"]
    objects = json.loads("".join(
        part if isinstance(part, str) else "<token>"
        for part in manifest_json["Fn::Join"][1]
    ))
    acme = objects[0]["spec"]["acme"]
    assert objects[0]["kind"] == "ClusterIssuer"
    assert objects[0]["metadata"]["name"] == "letsencrypt-route53"
    assert acme["email"] == (email or "someone@example.com")
    assert acme["server"] == (
        "https://acme-staging-v02.api.letsencrypt.org/directory"
        if staging else "https://acme-v02.api.letsencrypt.org/directory"
    )
    assert acme["privateKeySecretRef"] == {"name": "letsencrypt-route53"}
    assert acme["solvers"] == [{
        "selector": {"dnsZones": ["example.com"]},
        "dns01": {"route53": {"region": "us-east-1", "hostedZoneID": "<token>"}},
    }]
    assert any("CertManagerAddon" in dependency for dependency in issuer["DependsOn"])
    policies = template.find_resources("AWS::IAM::Policy")
    policy = next(resource for key, resource in policies.items() if "CertManagerRoleDefaultPolicy" in key)
    changes = next(
        statement for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if "route53:ChangeResourceRecordSets" in statement["Action"]
    )
    assert zone_id in json.dumps(changes["Resource"])
    assert "hostedzone/*" not in json.dumps(changes["Resource"])
    assert changes["Condition"] == {
        "ForAllValues:StringEquals": {"route53:ChangeResourceRecordSetsRecordTypes": ["TXT"]},
    }


@pytest.mark.parametrize("addon, settings, message", [
    ("cert-manager", {}, "requires pod_identity"),
    ("external-dns", {"pod_identity": True}, "only supported for cert-manager"),
    ("cert-manager", {"pod_identity": True, "hosted_zone_ids": ["Z0123456789ABC"]},
     "remove hosted_zone_ids"),
])
def test_invalid_cert_manager_issuer_configuration(addon, settings, message):
    with pytest.raises(ValueError, match=message):
        EksAddonsProps.from_dict([{
            "cluster": "main",
            "addons": [
                {"name": "eks-pod-identity-agent"},
                {"name": addon, "cluster_issuer": {
                    "name": "letsencrypt", "dns_zone": "example.com",
                }, **settings},
            ],
        }])


def test_load_balancer_controller_uses_helm_and_pod_identity(write_env):
    template = _stacks(write_env)[1]
    template.has_resource_properties("AWS::EKS::PodIdentityAssociation", {
        "Namespace": "kube-system",
        "ServiceAccount": "aws-load-balancer-controller",
    })
    charts = {
        resource["Properties"]["Chart"]: resource["Properties"]
        for resource in template.find_resources("Custom::AWSCDK-EKS-HelmChart").values()
    }
    assert charts["aws-load-balancer-controller"]["Version"] == "3.6.0"
    assert charts["aws-load-balancer-controller"]["Repository"] == "https://aws.github.io/eks-charts"
    assert charts["ingress-nginx"]["Version"] == "4.11.2"
    assert "elasticloadbalancing:CreateLoadBalancer" in json.dumps(
        template.find_resources("AWS::IAM::Policy")
    )


@pytest.mark.parametrize("text,message", [
    ("- cluster: main\n  addons: [{name: aws-ebs-csi-driver}]\n", "eks-pod-identity-agent"),
    ("- cluster: main\n  addons: [{name: karpenter}]\n", "not a supported native add-on"),
    ("- cluster: main\n  addons: [{name: coredns, pod_identity: true}]\n", "does not use AWS credentials"),
    ("- cluster: main\n  helm_charts: [{name: x, chart: x, repository: http://x, version: 1.0.0}]\n",
     "https:// or oci://"),
    ("- cluster: main\n  addons: [{name: external-dns, hosted_zone_ids: [bad]}]\n", "hosted zone"),
])
def test_invalid_config_is_rejected(text, message):
    with pytest.raises(ValueError, match=message):
        EksAddonsProps.from_dict(yaml.safe_load(text), base_dir=_repo_root())


def test_unknown_cluster_fails(write_env):
    with pytest.raises(ValueError, match="unknown reference 'other'"):
        _stacks(write_env, ADDONS.replace("cluster: main", "cluster: other"))


def test_empty_config_builds_nothing():
    assert not EksAddonsProps.from_dict(None)


def _charts(template):
    return {
        resource["Properties"].get("Release"): resource
        for resource in template.find_resources("Custom::AWSCDK-EKS-HelmChart").values()
    }


def _values(chart):
    """Chart values JSON with CloudFormation tokens replaced by '<token>'."""
    values = chart["Properties"]["Values"]
    if isinstance(values, str):
        return values
    return "".join(part if isinstance(part, str) else "<token>" for part in values["Fn::Join"][1])


def _awx_instance(template):
    for resource in template.find_resources("Custom::AWSCDK-EKS-KubernetesResource").values():
        manifest = resource["Properties"]["Manifest"]
        if not isinstance(manifest, str):
            manifest = "".join(part if isinstance(part, str) else "<token>" for part in manifest["Fn::Join"][1])
        if "awx.ansible.com" in manifest:
            return json.loads(manifest)[0]
    raise AssertionError("no AWX instance manifest")


@pytest.mark.parametrize("nested_compute", [False, True])
def test_karpenter_queue_rules_policy_and_ordering(write_env, nested_compute):
    addons = yaml.safe_load(TYPED)
    eks = yaml.safe_load(EKS)
    if nested_compute:
        eks[0]["compute"] = {
            "node_groups": eks[0].pop("node_groups"),
            "karpenter": addons[0].pop("karpenter"),
        }
    eks_stack, template = _stacks(write_env, yaml.safe_dump(addons), yaml.safe_dump(eks))
    template.has_resource_properties("AWS::SQS::Queue", {
        "MessageRetentionPeriod": 300, "SqsManagedSseEnabled": True,
    })
    template.resource_count_is("AWS::Events::Rule", 5)
    template.has_resource_properties("AWS::EKS::PodIdentityAssociation", {
        "Namespace": "kube-system", "ServiceAccount": "karpenter",
    })
    policy = next(
        r for r in template.find_resources("AWS::IAM::Policy").values()
        if r["Properties"].get("PolicyName") == "KarpenterController"
    )
    document = json.dumps(policy["Properties"]["PolicyDocument"])
    assert "Fn::Sub" in document and "kubernetes.io/cluster/${ClusterName}" in document
    charts = _charts(template)
    karpenter = charts["karpenter"]["Properties"]
    assert karpenter["Repository"] == "oci://public.ecr.aws/karpenter/karpenter"
    assert karpenter["Version"] == "1.15.0" and karpenter["Wait"] is True
    manifests = json.dumps(template.find_resources("Custom::AWSCDK-EKS-KubernetesResource"))
    assert "EC2NodeClass" in manifests and "al2023@latest" in manifests and "WhenEmptyOrUnderutilized" in manifests
    order = _nested_order(eks_stack)
    assert order == {
        "NodeGroups": set(), "CoreAddons": {"NodeGroups"}, "Karpenter": {"CoreAddons"},
        "Addons": {"CoreAddons", "Karpenter"}, "Apps": {"CoreAddons", "Karpenter", "Addons"},
    }


def _native_karpenter():
    folder = "policies/karpenter"
    return {
        "node_role": "eks-nodes", "replicas": 1, "security_groups": ["alb"],
        "node_class_manifest": f"{folder}/md-preproduction-dev-nodeclass.yaml",
        "node_pool_manifest": f"{folder}/md-preproduction-dev-nodepool.yaml",
        "variables": {},
    }


def _karpenter_objects(template):
    value = next(
        resource["Properties"]["Manifest"]
        for resource in template.find_resources("Custom::AWSCDK-EKS-KubernetesResource").values()
        if "EC2NodeClass" in str(resource["Properties"]["Manifest"])
    )
    if not isinstance(value, str):
        separator, parts = value["Fn::Join"]
        value = separator.join(part if isinstance(part, str) else "<token>" for part in parts)
    return json.loads(value)


def test_native_karpenter_files_apply_named_selectors_and_preserve_order(write_env):
    legacy_stack, legacy = _stacks(write_env, TYPED)
    addons = yaml.safe_load(TYPED)
    addons[0]["karpenter"] = _native_karpenter()
    native_stack, native = _stacks(write_env, yaml.safe_dump(addons))
    expected = _karpenter_objects(legacy)
    expected[0]["metadata"]["name"] = "int-production-test-nodeclass"
    expected[0]["spec"]["subnetSelectorTerms"] = [
        {"tags": {"Name": "int-production-use1-test-public-*"}},
    ]
    expected[0]["spec"]["securityGroupSelectorTerms"] = [
        {"id": "<token>"},
        {"name": "int-production-use1-test-eks-nodes-sg"},
    ]
    expected[1]["metadata"]["name"] = "int-production-test-nodepool"
    expected[1]["spec"]["template"]["spec"]["nodeClassRef"]["name"] = (
        "int-production-test-nodeclass"
    )
    expected[1]["spec"]["template"]["spec"]["requirements"][0]["values"] = ["t", "m", "c"]
    expected[1]["spec"]["template"]["spec"]["requirements"].insert(1, {
        "key": "karpenter.k8s.aws/instance-size", "operator": "NotIn", "values": ["nano", "micro", "small"],
    })
    expected[1]["spec"]["limits"]["cpu"] = "16"
    assert _karpenter_objects(native) == expected
    assert _nested_order(native_stack) == _nested_order(legacy_stack)


def test_native_selectors_variables_profile_and_extra_options(write_env):
    config = _native_karpenter()
    node_class = yaml.safe_load((_repo_root() / config["node_class_manifest"]).read_text())
    node_pool = yaml.safe_load((_repo_root() / config["node_pool_manifest"]).read_text())
    spec = node_class["spec"]
    del spec["role"]
    spec["instanceProfile"] = "[[profile_name]]"
    spec["subnetSelectorTerms"] = "[[subnet_terms]]"
    spec["securityGroupSelectorTerms"] = "[[group_terms]]"
    spec["blockDeviceMappings"] = [{
        "deviceName": "/dev/xvda", "ebs": {"volumeSize": "40Gi", "encrypted": True},
    }]
    node_pool["spec"]["weight"] = 20
    node_pool["spec"]["limits"]["memory"] = "32Gi"
    node_pool["spec"]["template"]["spec"]["taints"] = [{
        "key": "workload", "value": "apps", "effect": "NoSchedule",
    }]
    config.update({
        "node_class_manifest": node_class, "node_pool_manifest": node_pool,
        # Unused generated selectors must not require local private subnets or groups.
        "subnet_tier": "private", "security_groups": ["not-a-local-group"],
    })
    config["variables"].update({
        "profile_name": "existing-node-profile",
        "subnet_terms": [{"tags": {"karpenter.sh/discovery": "[[cluster_name]]"}}, {"id": "subnet-12345678"}],
        "group_terms": [{"name": "apps-*"}, {"tags": {"Environment": "[[environment]]"}}],
    })
    addons = yaml.safe_load(TYPED)
    addons[0]["karpenter"] = config
    _, template = _stacks(write_env, yaml.safe_dump(addons))
    node_class, node_pool = _karpenter_objects(template)
    assert node_class["metadata"]["name"] == "int-production-test-nodeclass"
    assert node_pool["metadata"]["name"] == "int-production-test-nodepool"
    assert node_class["spec"]["instanceProfile"] == "existing-node-profile"
    assert "role" not in node_class["spec"]
    assert node_class["spec"]["subnetSelectorTerms"] == [
        {"tags": {"karpenter.sh/discovery": "<token>"}}, {"id": "subnet-12345678"},
    ]
    assert node_class["spec"]["securityGroupSelectorTerms"] == [
        {"name": "apps-*"}, {"tags": {"Environment": "test"}},
    ]
    assert node_class["spec"]["blockDeviceMappings"] == spec["blockDeviceMappings"]
    assert node_pool["spec"]["template"]["spec"]["nodeClassRef"]["name"] == "int-production-test-nodeclass"
    assert node_pool["spec"]["weight"] == 20
    assert node_pool["spec"]["limits"] == {"cpu": "16", "memory": "32Gi"}
    assert node_pool["spec"]["template"]["spec"]["taints"][0]["effect"] == "NoSchedule"


@pytest.mark.parametrize("updates, message", [
    ({"node_pool_manifest": None}, "provide both"),
    ({"node_pool": {"cpu_limit": 8}}, "not both"),
    ({"variables": {"node_role_name": "different-role"}}, "built-in placeholder"),
    ({"variables": {"custom": "[[missing]]"}}, "unresolved placeholders"),
    ({"node_class_manifest": {"spec": "[[missing]]"}}, "unresolved placeholders"),
    ({"node_class_manifest": "missing-nodeclass.yaml"}, "cannot read file"),
    ({"node_pool_manifest": "../outside.yaml"}, "remain under the repository root"),
])
def test_invalid_karpenter_templates_fail_explicitly(updates, message):
    with pytest.raises(ValueError, match=message):
        KarpenterProps.from_dict({**_native_karpenter(), **updates}, "main", base_dir=_repo_root())


@pytest.mark.parametrize("change, message", [
    ("wrong-kind", "expected kind EC2NodeClass"),
    ("both-identities", "exactly one of role or instanceProfile"),
    ("different-role", "must match the configured node_role"),
    ("missing-selectors", "subnetSelectorTerms must be a nonempty list"),
    ("wrong-reference", "must reference this EC2NodeClass"),
    ("namespace", "cluster-scoped"),
])
def test_invalid_rendered_nodeclass_and_nodepool_are_rejected(change, message):
    config = _native_karpenter()
    node_class = yaml.safe_load((_repo_root() / config["node_class_manifest"]).read_text())
    node_pool = yaml.safe_load((_repo_root() / config["node_pool_manifest"]).read_text())
    if change == "wrong-kind":
        node_class["kind"] = "NodePool"
    elif change == "both-identities":
        node_class["spec"]["instanceProfile"] = "existing-profile"
    elif change == "different-role":
        node_class["spec"]["role"] = "different-role"
    elif change == "missing-selectors":
        node_class["spec"]["subnetSelectorTerms"] = []
    elif change == "wrong-reference":
        node_pool["spec"]["template"]["spec"]["nodeClassRef"]["name"] = "other-class"
    elif change == "namespace":
        node_class["metadata"]["namespace"] = "default"
    config.update({"node_class_manifest": node_class, "node_pool_manifest": node_pool})
    props = KarpenterProps.from_dict(config, "main", base_dir=_repo_root())
    with pytest.raises(ValueError, match=message):
        props.render_manifests({
            "account_name": "int-production", "region_prefix": "use1", "environment": "test",
            "cluster_security_group_id": "sg-12345678",
            "node_role_name": "int-production-use1-test-eks-nodes-role",
            "subnet_selector_terms": [{"id": "subnet-12345678"}],
            "security_group_selector_terms": [{"id": "sg-12345678"}],
            "tags": {"Environment": "test"},
        }, "karpenter")


def test_duplicate_karpenter_configuration_is_rejected(write_env):
    eks = yaml.safe_load(EKS)
    eks[0]["compute"] = {"karpenter": yaml.safe_load(TYPED)[0]["karpenter"]}
    with pytest.raises(ValueError, match="configure karpenter under compute or eks_addons, not both"):
        _stacks(write_env, TYPED, yaml.safe_dump(eks))


def test_compute_karpenter_requires_pod_identity_agent(write_env):
    eks = yaml.safe_load(EKS)
    eks[0]["compute"] = {"karpenter": yaml.safe_load(TYPED)[0]["karpenter"]}
    with pytest.raises(ValueError, match="eks-pod-identity-agent"):
        _stacks(write_env, "- cluster: main", yaml.safe_dump(eks))


def test_argocd_alb_ingress_and_dependent_ordering(write_env):
    eks_stack, template = _stacks(write_env, TYPED)
    charts = _charts(template)
    argocd = charts["argocd"]
    values = _values(argocd)
    for expected in (
        '"server.insecure":true', '"hostname":"argocd.dev.example.com"',
        '"alb.ingress.kubernetes.io/certificate-arn":"<token>"',
        '"alb.ingress.kubernetes.io/group.name":"shared"',
        '"alb.ingress.kubernetes.io/healthcheck-path":"/healthz"',
        '"alb.ingress.kubernetes.io/manage-backend-security-group-rules":"true"',
    ):
        assert expected in values, expected
    controller = next(k for k, r in template.find_resources("Custom::AWSCDK-EKS-HelmChart").items()
                      if r["Properties"]["Release"] == "aws-load-balancer-controller")
    assert controller in argocd["DependsOn"]
    assert "dex.config" not in values


def test_nginx_gateway_kubecost_awx_and_storage_class(write_env):
    eks_stack, template = _stacks(write_env, TYPED)
    charts = _charts(template)
    nginx = charts["nginx-ingress-public"]["Properties"]
    assert nginx["Repository"] == "oci://ghcr.io/nginx/charts/nginx-ingress"
    nginx_values = _values(charts["nginx-ingress-public"])
    assert "aws-load-balancer-nlb-target-type" in nginx_values and "aws-load-balancer-ssl-cert" in nginx_values
    assert '"httpsPort":{"enable":true,"port":443,"targetPort":80}' in nginx_values
    assert charts["gateway-api-crds"]["Properties"].get("ChartAssetURL")
    gateway = charts["nginx-gateway-fabric"]
    assert next(k for k, r in template.find_resources("Custom::AWSCDK-EKS-HelmChart").items()
                if r["Properties"]["Release"] == "gateway-api-crds") in gateway["DependsOn"]
    assert "StrategicMerge" in _values(gateway)
    assert "ingress" not in _values(charts["kubecost"])
    awx = json.dumps(_awx_instance(template)["spec"])
    assert "awx.dev.example.com" in awx and "ingress_annotations" in awx
    manifests = json.dumps(template.find_resources("Custom::AWSCDK-EKS-KubernetesResource"))
    assert "is-default-class" in manifests and "ebs.csi.aws.com" in manifests


def test_argocd_sso_renders_dex_saml_connector(tmp_path):
    from cognitech_cdk.constructs.eks_addons import ArgoCdSsoProps
    (tmp_path / "cert.pem").write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n")
    (tmp_path / "rbac.csv").write_text("# comment\ng, admin@example.com, role:admin\n")
    sso = ArgoCdSsoProps.from_dict(
        {"enabled": True, "sso_url": "https://portal.sso.us-east-1.amazonaws.com/saml/assertion/x",
         "ca_pem_file": "cert.pem", "rbac_policies_file": "rbac.csv"},
        "sso", base_dir=tmp_path,
    )
    assert sso.ca_data and sso.rbac_policies == "g, admin@example.com, role:admin"
    with pytest.raises(ValueError, match="sso_url"):
        ArgoCdSsoProps.from_dict({"enabled": True, "ca_pem_file": "cert.pem"}, "sso", base_dir=tmp_path)
    (tmp_path / "key.pem").write_text("-----BEGIN CERTIFICATE-----\n-----BEGIN PRIVATE KEY-----\n")
    with pytest.raises(ValueError, match="public certificate"):
        ArgoCdSsoProps.from_dict({"ca_pem_file": "key.pem"}, "sso", base_dir=tmp_path)


@pytest.mark.parametrize("text,message", [
    ("- cluster: main\n  argocd: {host: a.example.com}\n", "aws_load_balancer_controller"),
    ("- cluster: main\n  storage_class: {}\n", "aws-ebs-csi-driver"),
    ("- cluster: main\n  addons: [{name: eks-pod-identity-agent}]\n  karpenter: {}\n", "node_role"),
    ("- cluster: main\n  kubecost: {ingress: {}}\n", "ingress needs host"),
    ("- cluster: main\n  addons: [{name: eks-pod-identity-agent}]\n  aws_load_balancer_controller: {enabled: true}\n"
     "  nginx_ingress: [{name: a, ingress_class_name: x}, {name: b, ingress_class_name: x}]\n", "unique"),
])
def test_typed_addon_validation(text, message):
    with pytest.raises(ValueError, match=message):
        EksAddonsProps.from_dict(yaml.safe_load(text), base_dir=_repo_root())
