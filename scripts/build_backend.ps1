$ErrorActionPreference = "Stop"

$projectPath = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectPath ".venv\Scripts\python.exe"
$outputPath = Join-Path $projectPath "dist-backend"
$workPath = Join-Path $projectPath "build-backend"

if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw "No se encontró .venv\Scripts\python.exe."
}

& $pythonPath -m pip install --disable-pip-version-check -r (Join-Path $projectPath "requirements.txt") "pyinstaller==6.22.3"
if ($LASTEXITCODE -ne 0) { throw "No se pudieron instalar las dependencias de empaquetado Python." }

$dataArguments = @(
    "--add-data", "$(Join-Path $projectPath 'database');database",
    "--add-data", "$(Join-Path $projectPath 'templates');templates",
    "--add-data", "$(Join-Path $projectPath 'static');static",
    "--add-data", "$(Join-Path $projectPath 'modulo_inventario\templates');modulo_inventario\templates",
    "--add-data", "$(Join-Path $projectPath 'modulo_temperatura_humedad\templates');modulo_temperatura_humedad\templates"
)

& $pythonPath -m PyInstaller `
    --clean `
    --noconfirm `
    --onefile `
    --windowed `
    --name desktop_backend `
    --distpath $outputPath `
    --workpath $workPath `
    --specpath $workPath `
    --hidden-import config `
    --hidden-import psycopg2._psycopg `
    @dataArguments `
    (Join-Path $projectPath "desktop_backend.py")

if ($LASTEXITCODE -ne 0) { throw "PyInstaller no pudo generar desktop_backend.exe." }
Write-Host "Backend compilado: $(Join-Path $outputPath 'desktop_backend.exe')"
