Option Explicit
Dim shell, fso, baseDir, command
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = baseDir
shell.Environment("PROCESS")("PYTHONUTF8") = "1"
shell.Environment("PROCESS")("PYTHONIOENCODING") = "utf-8"
If Not fso.FolderExists(baseDir & "\data") Then fso.CreateFolder(baseDir & "\data")
command = Chr(34) & baseDir & "\.venv\Scripts\python.exe" & Chr(34) _
    & " -u " & Chr(34) & baseDir & "\scripts\dj_desktop.py" & Chr(34) _
    & " >> " & Chr(34) & baseDir & "\data\desktop_client.log" & Chr(34) & " 2>&1"
shell.Run Chr(34) & shell.ExpandEnvironmentStrings("%ComSpec%") & Chr(34) _
    & " /d /s /c " & Chr(34) & command & Chr(34), 0, False
