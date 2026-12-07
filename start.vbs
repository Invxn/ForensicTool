Option Explicit
Dim shell, fs, root, runtime, launcher
Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
root = fs.GetParentFolderName(WScript.ScriptFullName)
runtime = fs.BuildPath(root, ".venv\Scripts\pythonw.exe")
launcher = fs.BuildPath(root, "tools\start_source.py")
shell.CurrentDirectory = root
shell.Run Chr(34) & runtime & Chr(34) & " " & Chr(34) & launcher & Chr(34), 0, False
