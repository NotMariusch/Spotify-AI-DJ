# Run elevated once to replace this installation's existing Windows DJ tasks.
$ErrorActionPreference = 'Stop'
$djRoot = Split-Path $PSScriptRoot -Parent
$djSetupLog = Join-Path $djRoot 'data/desktop_setup.log'
try {
    foreach ($djTaskName in @('Spotify AI DJ', 'Spotify DJ Hotkeys')) {
        $djBackup = Join-Path $djRoot ('data/desktop_task_backup_' + ($djTaskName -replace ' ', '_') + '.xml')
        if (-not (Test-Path -LiteralPath $djBackup)) {
            Export-ScheduledTask -TaskName $djTaskName | Set-Content -LiteralPath $djBackup -Encoding utf8
        }
    }
    $djAction = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\wscript.exe" `
        -Argument ('"' + (Join-Path $djRoot 'start_desktop_hidden.vbs') + '"') -WorkingDirectory $djRoot
    Set-ScheduledTask -TaskName 'Spotify AI DJ' -Action $djAction | Out-Null
    Disable-ScheduledTask -TaskName 'Spotify DJ Hotkeys' | Out-Null
    'SUCCESS: desktop autostart configured' | Set-Content -LiteralPath $djSetupLog
} catch {
    ('FAILED: ' + $_.Exception.Message) | Set-Content -LiteralPath $djSetupLog
    exit 1
}
