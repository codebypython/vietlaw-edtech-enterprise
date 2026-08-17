$ErrorActionPreference = "Stop"
Write-Output "Starting WSL2 PostgreSQL (port 5433) and Redis (port 6380)..."

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$envFile = Join-Path $repoRoot ".env"
$redisPass = "VietLawLocalRedis_2026_Strong"
if (Test-Path $envFile) {
    foreach ($line in Get-Content -Path $envFile -Encoding UTF8) {
        if ($line -match '^\s*REDIS_PASSWORD\s*=\s*(.+?)\s*$') {
            $redisPass = $Matches[1].Trim('"', "'")
            break
        }
    }
}

$escapedPass = $redisPass -replace "'", "'""'""'"
$cmd = @"
set -e
service postgresql start >/dev/null 2>&1 || true
if ! ss -tln | grep -q ":6380 "; then
    mkdir -p /var/lib/redis_6380
    redis-server --bind 0.0.0.0 --port 6380 --requirepass '$escapedPass' --dir /var/lib/redis_6380 --daemonize yes
fi
"@ -replace "`r`n", "`n"

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$b64 = [Convert]::ToBase64String($utf8NoBom.GetBytes($cmd))
wsl -u root -d Ubuntu -- bash -c "echo '$b64' | base64 -d | bash"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to start WSL2 services (exit code $LASTEXITCODE)."
}

$wslIp = (wsl -d Ubuntu -- hostname -I).Trim().Split(" ")[0]
Write-Output "WSL2 IP: $wslIp"
Write-Output "PostgreSQL: postgresql+asyncpg://vietlaw_app:***@${wslIp}:5433/vietlaw_edtech"
Write-Output "Redis:      redis://:***@${wslIp}:6380/0"
