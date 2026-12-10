[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$ExpectedDatabase = "gnb"
)

$ErrorActionPreference = "Stop"
$resolvedBackup = (Resolve-Path -LiteralPath $BackupFile).Path
$checksumFile = "$resolvedBackup.sha256"
if (-not (Test-Path -LiteralPath $checksumFile)) {
    throw "Checksum file not found: $checksumFile. Refusing to restore an unverified backup."
}

$expectedHash = ((Get-Content -Raw -LiteralPath $checksumFile).Trim() -split '\s+')[0].ToLowerInvariant()
$actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $resolvedBackup).Hash.ToLowerInvariant()
if ($actualHash -ne $expectedHash) { throw "SHA256 mismatch. Restore aborted." }

$db = [Environment]::GetEnvironmentVariable("POSTGRES_DB")
if ([string]::IsNullOrWhiteSpace($db)) { $db = "gnb" }
$user = [Environment]::GetEnvironmentVariable("POSTGRES_USER")
if ([string]::IsNullOrWhiteSpace($user)) { $user = "gnb" }
if ($db -ne $ExpectedDatabase) {
    throw "Target database '$db' does not match expected database '$ExpectedDatabase'. Set POSTGRES_DB explicitly or pass the correct -ExpectedDatabase."
}

Write-Host "WARNING: This operation replaces objects in database '$db'."
Write-Host "Backup: $resolvedBackup"
$confirmation = Read-Host "Type RESTORE $db to continue"
if ($confirmation -cne "RESTORE $db") { throw "Confirmation did not match. No restore performed." }

docker compose ps postgres --status running --quiet | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL container is not running." }

$start = [System.Diagnostics.ProcessStartInfo]::new()
$start.FileName = "docker"
$start.UseShellExecute = $false
$start.RedirectStandardInput = $true
$start.RedirectStandardError = $true
foreach ($argument in @(
    "compose", "exec", "-T", "postgres", "pg_restore",
    "--clean", "--if-exists", "--no-owner", "--no-privileges",
    "--exit-on-error", "--single-transaction", "--username=$user", "--dbname=$db"
)) { [void]$start.ArgumentList.Add($argument) }

$process = [System.Diagnostics.Process]::new()
$process.StartInfo = $start
if (-not $process.Start()) { throw "Unable to start Docker CLI." }
$stderrTask = $process.StandardError.ReadToEndAsync()
try {
    $inputFile = [System.IO.File]::OpenRead($resolvedBackup)
    try { $inputFile.CopyTo($process.StandardInput.BaseStream) }
    finally { $inputFile.Dispose() }
}
finally {
    $process.StandardInput.Close()
}
$process.WaitForExit()
$stderr = $stderrTask.GetAwaiter().GetResult()
if ($process.ExitCode -ne 0) {
    throw "Docker/pg_restore failed with exit code $($process.ExitCode): $stderr"
}

Write-Host "Restore command completed. Run application health checks and business-level verification before reopening traffic."
