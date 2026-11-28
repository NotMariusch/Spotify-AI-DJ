param([string]$Directory = 'F:\Backups\Spotify-AI-DJ')
$ErrorActionPreference = 'Stop'
$djRoot = Split-Path $PSScriptRoot -Parent
$djIdentity = [Security.Principal.WindowsIdentity]::GetCurrent()
$djBackup = [IO.Path]::GetFullPath($Directory)
try {
    New-Item -ItemType Directory -Path $djBackup -Force | Out-Null
    # No inherited access for other Windows accounts. SYSTEM is needed for administration.
    $djAcl = New-Object Security.AccessControl.DirectorySecurity
    $djAcl.SetAccessRuleProtection($true, $false)
    foreach ($djSid in @($djIdentity.User, [Security.Principal.SecurityIdentifier]'S-1-5-18')) {
        $djRule = New-Object Security.AccessControl.FileSystemAccessRule($djSid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $djAcl.AddAccessRule($djRule)
    }
    Set-Acl -LiteralPath $djBackup -AclObject $djAcl
    @{directory=$djBackup} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $djRoot 'data/backup_config.json') -Encoding utf8
    $djAction = New-ScheduledTaskAction -Execute (Join-Path $djRoot '.venv\Scripts\pythonw.exe') `
        -Argument ('"' + (Join-Path $djRoot 'scripts\dj_backup.py') + '"') -WorkingDirectory $djRoot
    $djTriggers = @(
        (New-ScheduledTaskTrigger -AtLogOn -User $djIdentity.Name),
        (New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Hours 1))
    )
    $djPrincipal = New-ScheduledTaskPrincipal -UserId $djIdentity.Name -LogonType Interactive -RunLevel Limited
    $djSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
        -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)
    Register-ScheduledTask -TaskName 'Spotify DJ Backup' -Action $djAction -Trigger $djTriggers `
        -Principal $djPrincipal -Settings $djSettings -Description 'Encrypted daily NUC backup; hourly due check and catch-up at login.' -Force | Out-Null
    'SUCCESS' | Set-Content -LiteralPath (Join-Path $djRoot 'data/backup_setup.log')
} catch {
    ('FAILED: ' + $_.Exception.GetType().Name) | Set-Content -LiteralPath (Join-Path $djRoot 'data/backup_setup.log')
    throw
}
