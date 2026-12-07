$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$runtime = Join-Path $PSScriptRoot '.venv/Scripts/pythonw.exe'
$launcher = Join-Path $PSScriptRoot 'tools/start_source.py'
if (-not (Test-Path -LiteralPath $runtime)) {
    throw 'Runtime is missing. Run setup.ps1 first.'
}
Start-Process -FilePath $runtime -ArgumentList ('"'+$launcher+'"') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
