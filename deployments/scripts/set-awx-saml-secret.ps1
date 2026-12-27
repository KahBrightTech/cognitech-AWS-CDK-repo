# Generates the AWX SAML service-provider cert/key and stores it as the value of the
# Secrets Manager secret created by the `secrets` stack (deploy that stack first).
# Run with no arguments to be prompted (defaults in brackets; press Enter to accept),
# or pass parameters to skip prompts:
#   .\set-awx-saml-secret.ps1 [-Profile p] [-Region r] [-Name secret-name] [-AwxHost host] [-Force]
param(
  [string]$Name,
  [string]$AwxHost,
  [string]$Region,
  [string]$Profile,
  [switch]$Force
)
$ErrorActionPreference = 'Stop'
$env:AWS_PAGER = ''

function Ask($Prompt, $Default) {
  $suffix = if ($Default) { " [$Default]" } else { '' }
  $answer = Read-Host "$Prompt$suffix"
  if ($answer) { $answer } else { $Default }
}

if (-not $PSBoundParameters.ContainsKey('Profile')) { $Profile = Ask 'AWS profile (blank = default credentials)' $env:AWS_PROFILE }
if ($Profile) { $env:AWS_PROFILE = $Profile }

if (-not $Region) {
  $default = if ($env:AWS_REGION) { $env:AWS_REGION } else { (aws configure get region 2>$null) }
  if (-not $default) { $default = 'us-east-1' }
  $Region = Ask 'AWS region' $default
}
$awsArgs = @('--region', $Region)

if (-not $Name) {
  $found = @(aws secretsmanager list-secrets @awsArgs --query "SecretList[?ends_with(Name, '-awx-saml-sp')].Name" --output text) -split "\s+" | Where-Object { $_ }
  if ($found.Count -eq 0) { throw "No secret ending in -awx-saml-sp in $Region. Deploy the secrets stack first." }
  elseif ($found.Count -eq 1) { $Name = Ask 'Secret name' $found[0] }
  else { Write-Host 'Secrets found:'; $found | ForEach-Object { Write-Host "  $_" }; $Name = Ask 'Secret name' '' }
}
if (-not $Name) { throw 'Secret name is required.' }

if (-not $AwxHost) { $AwxHost = Ask 'AWX host (awx_operator.host in env.yaml)' $(if ($env:AWX_HOST) { $env:AWX_HOST } else { 'awx.dev.titancoretech.net' }) }
if (-not $AwxHost) { throw 'AWX host is required.' }

aws secretsmanager describe-secret --secret-id $Name @awsArgs *> $null
if ($LASTEXITCODE -ne 0) { throw "Secret $Name not found. Deploy the secrets stack first." }
if (-not $Force) {
  $current = aws secretsmanager get-secret-value --secret-id $Name @awsArgs --query SecretString --output text 2>$null
  if ($LASTEXITCODE -eq 0 -and $current -like '*"cert"*') {
    if ((Ask 'Secret already has a cert/key. Replace it? (yes/no)' 'no') -ne 'yes') { Write-Host 'Left unchanged.'; exit 1 }
  }
}

$rsa = [System.Security.Cryptography.RSA]::Create(4096)
$req = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new(
  "CN=$AwxHost", $rsa, [System.Security.Cryptography.HashAlgorithmName]::SHA256,
  [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
$cert = $req.CreateSelfSigned([DateTimeOffset]::UtcNow.AddMinutes(-5), [DateTimeOffset]::UtcNow.AddYears(10))
$wrap = { param($label, $bytes) "-----BEGIN $label-----`n" + ([Convert]::ToBase64String($bytes, 'InsertLineBreaks') -replace "`r") + "`n-----END $label-----" }
$certPem = & $wrap 'CERTIFICATE' $cert.RawData
$keyPem = & $wrap 'PRIVATE KEY' $rsa.ExportPkcs8PrivateKey()

$tmp = New-TemporaryFile
try {
  @{ cert = $certPem; key = $keyPem } | ConvertTo-Json -Compress | Set-Content -Path $tmp -Encoding ascii -NoNewline
  aws secretsmanager put-secret-value --secret-id $Name --secret-string "file://$($tmp.FullName)" @awsArgs | Out-Null
  if ($LASTEXITCODE -ne 0) { throw 'put-secret-value failed' }
} finally { Remove-Item $tmp -Force }
Set-Content -Path ".\$Name.crt" -Value $certPem -Encoding ascii
Write-Host "Stored cert/key in $Name. Public cert saved to .\$Name.crt (upload it to the IdC SAML app if it asks for one)."
