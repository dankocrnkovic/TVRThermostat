# Creates .venv with the Home Assistant test harness.
# On Windows it also puts tools\windows_stubs on the path: Home Assistant imports the
# Linux-only modules fcntl and resource while the test harness loads.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path .venv)) { py -3.14 -m venv .venv }
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements_test.txt

$site = .venv\Scripts\python -c "import sysconfig; print(sysconfig.get_paths()['purelib'])"
Set-Content -Path (Join-Path $site 'windows_stubs.pth') -Value (Join-Path $root 'tools\windows_stubs') -Encoding ascii
Write-Host "Ready. Run tests with: .venv\Scripts\python -m pytest"
