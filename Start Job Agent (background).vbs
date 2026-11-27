' Starts Job Agent in the background with no window. It keeps checking for new jobs
' and sends your notifications (Windows, Telegram, WhatsApp) until you stop it.
' Open the app any time with "Start Job Agent.bat" or http://127.0.0.1:4321
' Stop it with "Stop Job Agent.bat".
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
' pythonw runs Python without a console window. Bundled copy first, otherwise the installed one (via the py launcher).
pyExe = dir & "\runtime\python\pythonw.exe"
If Not fso.FileExists(pyExe) Then pyExe = "pyw"
' Output goes to background.log, since there is no window to show errors.
sh.Run "cmd /c """"" & pyExe & """ server.py --no-open >> background.log 2>&1""", 0, False
