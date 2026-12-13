Set files = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = files.GetParentFolderName(WScript.ScriptFullName)
python = files.BuildPath(root, ".venv\Scripts\pythonw.exe")
If Not files.FileExists(python) Then python = "pythonw.exe"
application = files.BuildPath(root, "review_web.py")
shell.CurrentDirectory = root
On Error Resume Next
shell.Run Chr(34) & python & Chr(34) & " " & Chr(34) & application & Chr(34), 0, False
If Err.Number <> 0 Then MsgBox "The review desk could not start. Check that Python is installed.", 48, "Review desk"
