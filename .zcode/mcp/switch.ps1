param(
    [Parameter(Mandatory = $true)]
    [string]$Profile
)

# Project root: this script lives in <root>\.zcode\mcp
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$configPath = Join-Path $root '.zcode\config.json'

if ($Profile -ne 'off') {
    $profilePath = Join-Path $PSScriptRoot ($Profile + '.json')
    if (-not (Test-Path -LiteralPath $profilePath)) {
        Write-Host "Unknown profile '$Profile'. Available: docs, web, dev, off."
        exit 1
    }
}

$config = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json

if ($Profile -eq 'off') {
    $config.mcp = [pscustomobject]@{ servers = [pscustomobject]@{} }
}
else {
    $profileConfig = Get-Content -LiteralPath $profilePath -Raw -Encoding UTF8 | ConvertFrom-Json
    $config.mcp = $profileConfig.mcp
}

$json = $config | ConvertTo-Json -Depth 20
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[IO.File]::WriteAllText($configPath, $json, $utf8NoBom)

Write-Host "MCP profile '$Profile' applied. Start a new session: servers are read at session start."
