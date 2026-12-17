$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    throw "No venv found. Run .\setup_shotrack.ps1 first."
}

$env:VIRTUAL_ENV = Join-Path $root '.venv'
$env:Path = (Join-Path $env:VIRTUAL_ENV 'Scripts') + ';' + $env:Path
$env:TMP = $env:TEMP = Join-Path $root '.tmp'
.\.venv\Scripts\python.exe -B -m shotrack @args
exit $LASTEXITCODE
