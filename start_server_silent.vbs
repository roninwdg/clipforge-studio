' Shorts Studio - Silent Background Launcher
' Launches start_server.bat completely hidden (no console window on boot)
Dim WshShell
Set WshShell = CreateObject("WScript.Shell")

Dim scriptDir
scriptDir = Left(WScript.ScriptFullName, InStrRev(WScript.ScriptFullName, "\"))
WshShell.Run "cmd /c """ & scriptDir & "start_server.bat""", 0, False
Set WshShell = Nothing
