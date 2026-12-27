# Generates the AWX SAML service-provider cert/key and stores it as the value of the
# Secrets Manager secret created by the `secrets` stack (deploy that stack first).
# Usage: .\set-awx-saml-secret.ps1 -Name md-preproduction-use1-dev-awx-saml-sp -AwxHost awx.dev.example.com [-Region us-east-1] [-Profile p] [-Force]
#   Name = <account_name>-<region_prefix>-<environment>-awx-saml-sp
param(
  [Parameter(Mandatory)][string]$Name,
  [Parameter(Mandatory)][string]$AwxHost,
  [string]$Region = $(if ($env:AWS_REGION) { $env:AWS_REGION } else { 'us-east-1' }),
  [string]$Profile,
  [switch]$Force
)
$ErrorActionPreference = 'Stop'
$awsArgs = @('--region', $Region)
if ($Profile) { $awsArgs += @('--profile', $Profile) }
$env:AWS_PAGER = ''

aws secretsmanager describe-secret --secret-id $Name @awsArgs *> $null
if ($LASTEXITCODE -ne 0) { throw "Secret $Name not found. Deploy the secrets stack first." }
if (-not $Force) {
  $current = aws secretsmanager get-secret-value --secret-id $Name @awsArgs --query SecretString --output text 2>$null
  if ($LASTEXITCODE -eq 0 -and $current -like '*"cert"*') { throw "Secret $Name already has a cert/key. Use -Force to replace it." }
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
