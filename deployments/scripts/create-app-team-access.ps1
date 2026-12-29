# Creates an app-team access role in IAM Identity Center, like App-team-Cluster-ns-access (nova):
# a permission set with read access to EKS, plus an Identity Center group assigned to it in
# every account of the organization. Run it with credentials for the management account
# (or the Identity Center delegated admin). Every value is prompted with a default;
# parameters skip the prompts.
#   .\create-app-team-access.ps1 [-Team nova] [-Group nova-team] [-PermissionSet name] [-Accounts a,b] [-Duration PT8H] [-Profile p] [-Region r]
param(
  [string]$Team, [string]$Group, [string]$PermissionSet, [string[]]$Accounts,
  [string]$Duration, [string]$Profile, [string]$Region
)
$ErrorActionPreference = "Stop"
$env:AWS_PAGER = ""

function Ask($prompt, $default) {
  $v = Read-Host "$prompt [$default]"
  if ([string]::IsNullOrWhiteSpace($v)) { $default } else { $v }
}

if (-not $Profile) { $Profile = if ($env:AWS_PROFILE) { $env:AWS_PROFILE } else { Ask "AWS profile (blank = default credentials)" "" } }
if ($Profile) { $env:AWS_PROFILE = $Profile }
if (-not $Region) { $Region = Ask "Identity Center region" "us-east-1" }
$env:AWS_DEFAULT_REGION = $Region

while (-not $Team) { $Team = Read-Host "Team name (for example nova)" }
$teamLc = $Team.ToLower()
if (-not $PermissionSet) { $PermissionSet = Ask "Permission set name" "$Team-Cluster-ns-access" }
if (-not $Group) { $Group = Ask "Identity Center group" "$teamLc-team" }
if (-not $Duration) { $Duration = Ask "Session duration" "PT8H" }

$inst = aws sso-admin list-instances --query "Instances[0].[InstanceArn,IdentityStoreId]" --output text
$instanceArn, $storeId = $inst -split "\s+"

if (-not $Accounts) {
  $all = (aws organizations list-accounts --query "Accounts[?Status=='ACTIVE'].Id" --output text) -split "\s+" -join ","
  $Accounts = (Ask "Accounts (comma separated; default = every active account)" $all) -split "[,\s]+" | Where-Object { $_ }
}

$psArn = $null
foreach ($arn in (aws sso-admin list-permission-sets --instance-arn $instanceArn --query "PermissionSets[]" --output text) -split "\s+") {
  $name = aws sso-admin describe-permission-set --instance-arn $instanceArn --permission-set-arn $arn --query "PermissionSet.Name" --output text
  if ($name -eq $PermissionSet) { $psArn = $arn; break }
}
if (-not $psArn) {
  $psArn = aws sso-admin create-permission-set --instance-arn $instanceArn --name $PermissionSet `
    --description "Cluster access for the $Team team (namespace access is set in EKS RBAC)" `
    --session-duration $Duration --query "PermissionSet.PermissionSetArn" --output text
  Write-Host "Created permission set $PermissionSet"
} else {
  Write-Host "Permission set $PermissionSet already exists; updating its policy."
}

$policy = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["eks:List*","eks:Describe*","eks:AccessKubernetesApi"],"Resource":"*"}]}'
$policyFile = New-TemporaryFile
Set-Content -Path $policyFile -Value $policy -NoNewline
aws sso-admin put-inline-policy-to-permission-set --instance-arn $instanceArn --permission-set-arn $psArn --inline-policy "file://$policyFile"
Remove-Item $policyFile

$groupId = aws identitystore get-group-id --identity-store-id $storeId `
  --alternate-identifier "UniqueAttribute={AttributePath=displayName,AttributeValue=$Group}" `
  --query GroupId --output text 2>$null
if ($LASTEXITCODE -ne 0 -or -not $groupId -or $groupId -eq "None") {
  $groupId = aws identitystore create-group --identity-store-id $storeId --display-name $Group `
    --description "$Team team" --query GroupId --output text
  Write-Host "Created group $Group (add its members in Identity Center)"
}

foreach ($acct in $Accounts) {
  $req = aws sso-admin create-account-assignment --instance-arn $instanceArn --target-id $acct --target-type AWS_ACCOUNT `
    --permission-set-arn $psArn --principal-type GROUP --principal-id $groupId `
    --query "AccountAssignmentCreationStatus.RequestId" --output text
  $status = "IN_PROGRESS"
  for ($i = 0; $i -lt 30 -and $status -eq "IN_PROGRESS"; $i++) {
    $status = aws sso-admin describe-account-assignment-creation-status --instance-arn $instanceArn `
      --account-assignment-creation-request-id $req --query "AccountAssignmentCreationStatus.Status" --output text
    if ($status -eq "IN_PROGRESS") { Start-Sleep -Seconds 2 }
  }
  Write-Host "  ${acct}: $status"
}

Write-Host @"

Done. In each account, the role is named AWSReservedSSO_${PermissionSet}_<suffix> (the suffix is generated
per account once it is provisioned). To give $Team access in a cluster:
  1. Add the role ARN (arn:aws:iam::<account>:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_${PermissionSet}_<suffix>)
     to eks_access_principals in deployments/<account>/base.yaml.
  2. Add an access entry for it with kubernetes_groups: [$teamLc-team], and a Role/RoleBinding for that
     group in the namespaces the team owns (see nova-team and nova-admin in env.yaml).
"@
