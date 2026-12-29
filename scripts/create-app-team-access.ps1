# Creates an app-team access role in IAM Identity Center, like App-team-Cluster-ns-access (nova):
# a permission set with read access to EKS, plus an Identity Center group assigned to it in
# every account of the organization. Run it with credentials for the management account
# (or the Identity Center delegated admin). Every value is prompted with a default;
# parameters skip the prompts.
#   .\create-app-team-access.ps1 [-Team nova] [-Group nova-team] [-PermissionSet name] [-Accounts a,b] [-Duration PT8H] [-Users a,b] [-ExtraGroups g1,g2] [-Profile p] [-Region r]
param(
  [string]$Team, [string]$Group, [string]$PermissionSet, [string[]]$Accounts,
  [string]$Duration, [string[]]$Users, [string[]]$ExtraGroups, [string]$Profile, [string]$Region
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
  Write-Host "Created group $Group"
}

if (-not $Users) {
  Write-Host "Identity Center users:"
  (aws identitystore list-users --identity-store-id $storeId --query "Users[].UserName" --output text) -split "\s+" | ForEach-Object { Write-Host "  $_" }
  $Users = (Ask "Users to add to $Group (Identity Center user names, comma separated; type none to skip)" "none") -split "[,\s]+" | Where-Object { $_ -and $_ -ne "none" } }
foreach ($u in $Users) {
  $uid = aws identitystore get-user-id --identity-store-id $storeId `
    --alternate-identifier "UniqueAttribute={AttributePath=userName,AttributeValue=$u}" --query UserId --output text 2>$null
  if ($LASTEXITCODE -ne 0 -or -not $uid -or $uid -eq "None") { Write-Host "  user $u not found, skipped"; continue }
  aws identitystore create-group-membership --identity-store-id $storeId --group-id $groupId --member-id "UserId=$uid" *>$null
  if ($LASTEXITCODE -eq 0) { Write-Host "  added $u to $Group" } else { Write-Host "  $u is already in $Group (or could not be added)" }
}

# Groups that get the permission set: the team group plus any extra existing groups.
$principals = @($groupId)
if (-not $ExtraGroups) { $ExtraGroups = (Ask "Other existing groups to assign too (comma separated; type none to skip)" "none") -split "\s*,\s*" | Where-Object { $_ -and $_ -ne "none" } }
foreach ($g in $ExtraGroups) {
  $gid = aws identitystore get-group-id --identity-store-id $storeId `
    --alternate-identifier "UniqueAttribute={AttributePath=displayName,AttributeValue=$g}" --query GroupId --output text 2>$null
  if ($LASTEXITCODE -ne 0 -or -not $gid -or $gid -eq "None") { Write-Host "  group $g not found, skipped" } else { $principals += $gid }
}

foreach ($acct in $Accounts) {
  foreach ($pid_ in $principals) {
    $req = aws sso-admin create-account-assignment --instance-arn $instanceArn --target-id $acct --target-type AWS_ACCOUNT `
      --permission-set-arn $psArn --principal-type GROUP --principal-id $pid_ `
      --query "AccountAssignmentCreationStatus.RequestId" --output text
    $status = "IN_PROGRESS"
    for ($i = 0; $i -lt 30 -and $status -eq "IN_PROGRESS"; $i++) {
      $status = aws sso-admin describe-account-assignment-creation-status --instance-arn $instanceArn `
        --account-assignment-creation-request-id $req --query "AccountAssignmentCreationStatus.Status" --output text
      if ($status -eq "IN_PROGRESS") { Start-Sleep -Seconds 2 }
    }
    Write-Host "  ${acct} ($pid_): $status"
  }
}

Write-Host @"

Done. In each account, the role is named AWSReservedSSO_${PermissionSet}_<suffix> (the suffix is generated
per account once it is provisioned). To give $Team access in a cluster:
  1. Add the role ARN (arn:aws:iam::<account>:role/aws-reserved/sso.amazonaws.com/AWSReservedSSO_${PermissionSet}_<suffix>)
     to eks_access_principals in deployments/<account>/base.yaml.
  2. Add an access entry for it with kubernetes_groups: [$teamLc-team], and a Role/RoleBinding for that
     group in the namespaces the team owns (see nova-team and nova-admin in env.yaml).
"@
