param(
    [string]$Python = 'C:\venv\python3_12_10\python.exe',
    [switch]$WithMcp,
    [switch]$WithBuild
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:TEMP = $env:TMP = Join-Path $PSScriptRoot '.tmp'
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
$env:VIRTUAL_ENV = Join-Path $PSScriptRoot '.venv'
$venvPython = Join-Path $env:VIRTUAL_ENV 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    & $Python -m venv $env:VIRTUAL_ENV
    if ($LASTEXITCODE -ne 0) {throw 'Cannot create project virtual environment'}
}
$env:Path = (Join-Path $env:VIRTUAL_ENV 'Scripts') + ';' + $env:Path
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
Write-Host "Using $env:VIRTUAL_ENV"
$packages = @('-r', 'requirements.txt')
if ($WithMcp) {$packages += @('-r', 'requirements-mcp.txt')}
if ($WithBuild) {$packages += 'pyinstaller>=6.20,<7'}
& $venvPython -B -m pip install --no-cache-dir --no-compile @packages
if ($LASTEXITCODE -ne 0) {throw 'Dependency installation failed'}
New-Item -ItemType Directory -Force -Path (Join-Path $env:TEMP 'tests') | Out-Null
Write-Host 'Run with .\run_shotrack.ps1'
