# Applies deployments/awx/awx-config.yml to AWX from Windows.
# Ansible does not run natively on Windows, so this runs run.sh inside WSL
# (which needs python3, kubectl and aws configured in the WSL distro).
#   .\run.ps1 [-AwxHost awx.dev.example.com] [-VarsFile vars/mdpp-dev.yml] [-Profile admin-mdpp] [-Region us-east-1] [-Namespace awx]
param(
  [string]$AwxHost,
  [string]$VarsFile,
  [string]$Profile,
  [string]$Region,
  [string]$Namespace
)
$ErrorActionPreference = "Stop"
if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) {
  throw "WSL is required: Ansible does not run natively on Windows. Install it with 'wsl --install'."
}

$dir = (wsl wslpath -a ($PSScriptRoot -replace '\\', '/')).Trim()
$flags = @()
if ($AwxHost)   { $flags += "-h", $AwxHost }
if ($VarsFile)  { $flags += "-v", $VarsFile }
if ($Profile)   { $flags += "-p", $Profile }
if ($Region)    { $flags += "-r", $Region }
if ($Namespace) { $flags += "-n", $Namespace }

# GIT_TOKEN and similar variables pass through WSL via WSLENV.
$env:WSLENV = (@($env:WSLENV, "GIT_TOKEN", "CONTROLLER_OAUTH_TOKEN") | Where-Object { $_ }) -join ":"
wsl bash "$dir/run.sh" @flags
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
