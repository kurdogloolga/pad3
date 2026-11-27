# Generates k8s/secrets/secret.yaml (Kubernetes Secret "learn-secrets") from the values in .env.
# The generated file is in .gitignore. Values are base64-encoded by kubectl, not stored in plain text in Git.
# Works in Windows PowerShell 5.1 and in PowerShell 7 on Linux (GitHub Actions).
param([string]$EnvFile = (Join-Path $PSScriptRoot "../.env"))

$ErrorActionPreference = "Stop"
if (-not (Test-Path $EnvFile)) { throw "File $EnvFile not found. Copy .env.example to .env and fill it in." }

$values = @{}
foreach ($line in Get-Content $EnvFile) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { $values[$Matches[1]] = $Matches[2].Trim() }
}

$keys = "JWT_SECRET", "ADMIN_PASSWORD", "RABBITMQ_USER", "RABBITMQ_PASSWORD"
$arguments = @("create", "secret", "generic", "learn-secrets", "--namespace", "learn-platform",
               "--dry-run=client", "--output", "yaml")
foreach ($key in $keys) {
    if (-not $values[$key]) { throw "$key is missing in $EnvFile" }
    $arguments += "--from-literal=$key=$($values[$key])"
}
if ($values["JWT_SECRET"].Length -lt 16) { throw "JWT_SECRET must contain at least 16 characters" }

$secretsDir = (Resolve-Path (Join-Path $PSScriptRoot "../k8s/secrets")).Path
$output = Join-Path $secretsDir "secret.yaml"
$yaml = & kubectl @arguments
if ($LASTEXITCODE -ne 0) { throw "kubectl failed to render the Secret" }
# Without BOM: Windows PowerShell's ">" would write UTF-16, which kubectl cannot parse.
[System.IO.File]::WriteAllLines($output, [string[]]$yaml)
Write-Host "Created k8s/secrets/secret.yaml (not tracked by Git)."
