$ErrorActionPreference = "Stop"
$taskName = "Proyecto Padre - Archivado diario de ventas"

$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}
