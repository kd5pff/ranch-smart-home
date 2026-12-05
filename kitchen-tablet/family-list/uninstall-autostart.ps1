$TaskName = "Family Walmart List"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    "Removed scheduled task: $TaskName"
} else {
    "No scheduled task named $TaskName"
}
