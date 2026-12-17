param(
    [Parameter(Mandatory=$true)][ipaddress]$GuestIP,
    [switch]$AllowWrite
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:VIRTUAL_ENV = Join-Path $PSScriptRoot '.venv'
$env:Path = (Join-Path $env:VIRTUAL_ENV 'Scripts') + ';' + $env:Path
$env:TMP = $env:TEMP = Join-Path $PSScriptRoot '.tmp'
$env:PYTHONDONTWRITEBYTECODE = '1'
$python = Join-Path $env:VIRTUAL_ENV 'Scripts\python.exe'
$kit = Join-Path $PSScriptRoot '.local\vm'
if (-not (Test-Path -LiteralPath $kit)) {
    & $python -B -m shotrack.demo
    if ($LASTEXITCODE -ne 0) {throw 'Cannot prepare demo'}
}
$options = @()
if ($AllowWrite) {$options += '--allow-write'}
& $python -B .\shotrack_tool.py mcp --https --host 192.168.250.1 --client-ip $GuestIP.IPAddressToString --config "$kit\projects.json" --key "$kit\server.key" --cert "$kit\server.pem" --token-file "$kit\token.txt" @options
exit $LASTEXITCODE
