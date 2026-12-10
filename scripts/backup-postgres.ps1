[CmdletBinding()]
param(
    [string]$OutputDirectory = ".\backups"
)

$ErrorActionPreference = "Stop"

function Read-ComposeValue([string]$Name, [string]$Default) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if ([string]::IsNullOrWhiteSpace($value)) { return $Default }
    return $value
}

function Invoke-DockerBinaryOutput([string[]]$Arguments, [string]$Destination) {
    $start = [System.Diagnostics.ProcessStartInfo]::new()
    $start.FileName = "docker"
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($argument in $Arguments) { [void]$start.ArgumentList.Add($argument) }

    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $start
    if (-not $process.Start()) { throw "Unable to start Docker CLI." }
    $stderrTask = $process.StandardError.ReadToEndAsync()
    try {
        $file = [System.IO.File]::Create($Destination)
        try { $process.StandardOutput.BaseStream.CopyTo($file) }
        finally { $file.Dispose() }
    }
    catch {
        if (-not $process.HasExited) { $process.Kill() }
        throw
    }
    $process.WaitForExit()
    $stderr = $stderrTask.GetAwaiter().GetResult()
    if ($process.ExitCode -ne 0) {
        Remove-Item -Force -ErrorAction SilentlyContinue $Destination
        throw "Docker/pg_dump failed with exit code $($process.ExitCode): $stderr"
    }
}

$db = Read-ComposeValue "POSTGRES_DB" "gnb"
$user = Read-ComposeValue "POSTGRES_USER" "gnb"
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$resolvedDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Force -Path $resolvedDirectory | Out-Null

$backupPath = Join-Path $resolvedDirectory "$db-$timestamp.dump"
$checksumPath = "$backupPath.sha256"

docker compose ps postgres --status running --quiet | Out-Null
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL container is not running. Start it with 'docker compose up -d postgres'." }

Write-Host "Creating PostgreSQL custom-format backup: $backupPath"
Invoke-DockerBinaryOutput @("compose", "exec", "-T", "postgres", "pg_dump", "--format=custom", "--no-owner", "--no-acl", "--username=$user", "--dbname=$db") $backupPath
if ((Get-Item -LiteralPath $backupPath).Length -eq 0) {
    Remove-Item -Force $backupPath
    throw "pg_dump produced an empty backup."
}

$hash = (Get-FileHash -Algorithm SHA256 -Path $backupPath).Hash.ToLowerInvariant()
"$hash  $(Split-Path -Leaf $backupPath)" | Set-Content -Encoding ascii -Path $checksumPath
Write-Host "Backup complete."
Write-Host "SHA256: $hash"
Write-Host "Store the dump and checksum outside this server. This backup does not include uploaded files or object storage."
