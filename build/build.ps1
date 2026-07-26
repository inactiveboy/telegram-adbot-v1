<#
    Build AdBot.exe.

        powershell -ExecutionPolicy Bypass -File build\build.ps1

    Run it from the repo root. Produces dist\AdBot.exe - one file, no installer,
    no Python needed on the machine that runs it.
#>

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$secrets = Join-Path $root "adbot\licensing\_secrets.py"
if (-not (Test-Path $secrets)) {
    Write-Host "WARNING: adbot\licensing\_secrets.py is missing." -ForegroundColor Yellow
    Write-Host "         The build will use placeholder secrets and the licence server" -ForegroundColor Yellow
    Write-Host "         will reject every check-in from it." -ForegroundColor Yellow
    Write-Host "         Copy _secrets.example.py to _secrets.py and fill it in." -ForegroundColor Yellow
    Write-Host ""
}

Write-Host "==> Installing build + runtime dependencies" -ForegroundColor Cyan
python -m pip install --upgrade pip --quiet
python -m pip install --upgrade pyinstaller --quiet
python -m pip install -r requirements.txt --quiet

Write-Host "==> Clearing previous build" -ForegroundColor Cyan
Remove-Item -Recurse -Force "$root\dist", "$root\build\AdBot" -ErrorAction SilentlyContinue

Write-Host "==> Freezing" -ForegroundColor Cyan
python -m PyInstaller "build\AdBot.spec" --noconfirm --distpath "$root\dist" --workpath "$root\build\AdBot"

$exe = Join-Path $root "dist\AdBot.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Build failed - dist\AdBot.exe was not produced." -ForegroundColor Red
    exit 1
}

$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host ""
Write-Host "Built dist\AdBot.exe  ($size MB)" -ForegroundColor Green
Write-Host "Licence server: " -NoNewline
python -c "import sys; sys.path.insert(0, '.'); from adbot.licensing.config import LICENSE_SERVER; print(LICENSE_SERVER)"
