Option Explicit

Dim sh, fso, baseDir, pyw, py, mariaExe, mariaData, i, url

Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = baseDir
url = "http://127.0.0.1:5050/"

Function PortOpen(port)
    Dim cmd, rc
    cmd = "powershell -NoProfile -WindowStyle Hidden -Command ""if (Test-NetConnection -ComputerName 127.0.0.1 -Port " & port & " -InformationLevel Quiet -WarningAction SilentlyContinue) { exit 0 } else { exit 1 }"""
    rc = sh.Run(cmd, 0, True)
    PortOpen = (rc = 0)
End Function

Function AppReady()
    Dim cmd, rc
    cmd = "powershell -NoProfile -WindowStyle Hidden -Command ""try { $r=Invoke-WebRequest -Uri 'http://127.0.0.1:5050/api/status' -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop; if ($r.StatusCode -eq 200) { exit 0 } } catch {}; exit 1"""
    rc = sh.Run(cmd, 0, True)
    AppReady = (rc = 0)
End Function

' 1. Ensure MariaDB is running (silently, no window)
If Not PortOpen(3306) Then
    mariaExe = "C:\Program Files\MariaDB 13.1\bin\mysqld.exe"
    mariaData = "C:\Program Files\MariaDB 13.1\data"
    If fso.FileExists(mariaExe) Then
        sh.Run """" & mariaExe & """ --datadir=""" & mariaData & """ --port=3306", 0, False
        For i = 1 To 30
            If PortOpen(3306) Then Exit For
            WScript.Sleep 1000
        Next
    End If
End If

If Not PortOpen(3306) Then
    MsgBox "MariaDB is not responding on port 3306. Please verify your MariaDB installation or start it via Docker.", vbCritical, "Stock Market Tracker"
    WScript.Quit 1
End If

' 2. Start Python app silently via pythonw.exe if port 5050 is not already listening
If Not PortOpen(5050) Then
    pyw = "C:\Users\ostro\AppData\Local\Programs\Python\Python313\pythonw.exe"
    py = "pythonw"
    If fso.FileExists(pyw) Then
        sh.Run """" & pyw & """ -B """ & baseDir & "\app.py""", 0, False
    Else
        sh.Run py & " -B """ & baseDir & "\app.py""", 0, False
    End If

    For i = 1 To 30
        If AppReady() Then Exit For
        WScript.Sleep 1000
    Next
End If

' 3. Open browser (all logs live inside the browser top ticker bar!)
sh.Run url, 1, False
