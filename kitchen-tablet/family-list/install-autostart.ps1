# Per-user logon task plus a 5-minute watchdog. Does not change the firewall.
$TaskName = "Family Walmart List"
$Script = Join-Path $PSScriptRoot "start-walmart-list.ps1"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Script`""
$Logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Repeat = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger @($Logon, $Repeat) -Settings $Settings -Principal $Principal -Description "Starts the family Walmart shopping list on port 8770 and restarts it if it stops." | Out-Null
Start-ScheduledTask -TaskName $TaskName
"Registered and started scheduled task: $TaskName"
