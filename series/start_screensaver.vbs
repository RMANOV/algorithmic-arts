Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName) & "\"
exeName = "ScreenSaver.exe"
exePath = scriptDir & exeName

' Copy pythonw.exe if not exists
If Not fso.FileExists(exePath) Then
    pythonPath = WshShell.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\Python314\pythonw.exe")
    If Not fso.FileExists(pythonPath) Then
        ' Try to find via where command
        Set exec = WshShell.Exec("cmd /c where pythonw.exe")
        pythonPath = Trim(exec.StdOut.ReadLine())
    End If
    If fso.FileExists(pythonPath) Then
        fso.CopyFile pythonPath, exePath
    End If
End If

' Replace the running saver from this installation.
Set wmi = GetObject("winmgmts:\\.\root\cimv2")
For Each process In wmi.ExecQuery("SELECT ExecutablePath FROM Win32_Process WHERE Name = 'ScreenSaver.exe'")
    If Not IsNull(process.ExecutablePath) Then
        If StrComp(process.ExecutablePath, exePath, vbTextCompare) = 0 Then process.Terminate
    End If
Next

' Start screensaver
WshShell.Run """" & exePath & """ """ & scriptDir & "12_screensaver.py""", 0, False
