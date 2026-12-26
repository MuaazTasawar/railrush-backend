<#
  Creates .env from .env.example: every placeholder becomes its own random value, and the observability images are
  pinned to the tested digests. An existing .env is never changed. No secret is printed.
  Usage:  .\scripts\init-env.ps1
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $root ".env"
if (Test-Path $target) {
    Write-Host ".env already exists, so nothing was changed." -ForegroundColor Yellow
    exit 1
}

function New-Secret {
    $bytes = New-Object byte[] 48
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    -join ($bytes | ForEach-Object { $_.ToString("x2") })
}

$images = @{}
foreach ($line in Get-Content (Join-Path (Join-Path $root "deploy") "observability-images.env")) {
    if ($line -match '^(\w+_IMAGE)=') { $images[$Matches[1]] = $line }
}

$lines = foreach ($line in Get-Content (Join-Path $root ".env.example")) {
    if ($line -match '^(\w+)=change-me') { "$($Matches[1])=$(New-Secret)" }
    elseif ($line -match '^(\w+_IMAGE)=' -and $images.ContainsKey($Matches[1])) { $images[$Matches[1]] }
    else { $line }
}
# Without a byte-order mark: Docker Compose would read it as part of the first line.
[IO.File]::WriteAllText($target, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding $false))
Write-Host "Created .env with random secrets. Keep it private; git ignores it." -ForegroundColor Green
