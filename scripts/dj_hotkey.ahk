#Requires AutoHotkey v2.0
#SingleInstance Force

RControl::F13

DJ_PYTHON := A_ScriptDir "\..\.venv\Scripts\pythonw.exe"
DJ_COMMAND := A_ScriptDir "\dj_command.py"

SendDJ(value)
{
    Run('"' DJ_PYTHON '" "' DJ_COMMAND '" "' value '"', , "Hide")
}

; Standard-Mix; Musikwünsche direkt über Dashboard oder F13 + V.
F13 & 1::SendDJ(5)
F13 & 2::SendDJ("skip")
F13 & 3::SendDJ("ban-artist")
F13 & 4::SendDJ("ban")
F13 & 5::SendDJ("quit")
F13 & 6::SendDJ("start-dj")
