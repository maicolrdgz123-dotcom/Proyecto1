$ErrorActionPreference = "Stop"

$projectPath = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonPath = Join-Path $projectPath ".venv\Scripts\python.exe"
$batchPath = Join-Path $projectPath "archivar_ventas.bat"

if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw "No se encontró .venv\Scripts\python.exe. Crea el entorno e instala requirements.txt primero."
}

if (-not (Test-Path -LiteralPath $batchPath)) {
    throw "No se encontró archivar_ventas.bat en la carpeta del proyecto."
}

$taskName = "Proyecto Padre - Archivado diario de ventas"
$action = New-ScheduledTaskAction `
    -Execute $env:ComSpec `
    -Argument "/c `"$batchPath`"" `
    -WorkingDirectory $projectPath
$trigger = New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours(3))
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Archiva en ZIP las ventas que cumplieron 30 días." `
    -Force | Out-Null

Write-Host "Tarea creada: $taskName. Se ejecutará diariamente a las 3:00 a. m. cuando la sesión esté disponible."
