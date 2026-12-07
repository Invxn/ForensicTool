param([switch]$WithLedgerGateway,[switch]$WithMediaInference,[string]$Wheelhouse='')
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8='1'
$env:PYTHONIOENCODING='utf-8'
Set-Location -LiteralPath $PSScriptRoot
$runtime=Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $runtime)) {
 $pythonExec=$null
 if (Get-Command py -ErrorAction SilentlyContinue) {
  $candidate=& py -3.12 -c 'import sys; print(sys.executable)' 2>$null
  if ($LASTEXITCODE -eq 0) {$pythonExec=([string]$candidate).Trim()}
 }
 if (-not $pythonExec -and (Get-Command python -ErrorAction SilentlyContinue)) {$pythonExec=(Get-Command python).Source}
 if (-not $pythonExec) {throw 'Install Python 3.12 x64 first: https://www.python.org/downloads/windows/'}
 & $pythonExec -c 'import sys,struct; assert sys.version_info[:2]==(3,12) and struct.calcsize("P")==8, "Python 3.12 x64 is required"'
 if ($LASTEXITCODE -ne 0) {throw 'Python 3.12 x64 is required.'}
 & $pythonExec -m venv .venv
 if ($LASTEXITCODE -ne 0) {throw 'Failed to create the isolated virtual environment.'}
}
$pipArgs=@('-m','pip','install','--disable-pip-version-check')
if ($Wheelhouse) {$pipArgs+=@('--no-index','--find-links',(Resolve-Path -LiteralPath $Wheelhouse).Path)}
& $runtime @pipArgs -r requirements-lock.txt
if ($LASTEXITCODE -ne 0) { throw 'Python 依赖安装失败' }
if ($WithMediaInference) {
 $mediaArgs=$pipArgs
 if (-not $Wheelhouse) {$mediaArgs+=@('--extra-index-url','https://download.pytorch.org/whl/cpu')}
 & $runtime @mediaArgs -r requirements-media-lock.txt
 if ($LASTEXITCODE -ne 0) { throw '可选CPU音频推理依赖安装失败；核心取证依赖已安装' }
 & $runtime -B tools/restore_whisper_weights.py
 if ($LASTEXITCODE -ne 0) {throw 'Whisper weights could not be verified or restored.'}
}
if ($WithLedgerGateway) {
 Push-Location integrations/gateway
 try { npm.cmd ci --ignore-scripts --no-audit --no-fund; if ($LASTEXITCODE -ne 0) { throw '网关依赖安装失败' } } finally { Pop-Location }
}
$checkArgs=@('-B','tools/source_environment.py','--output','data/setup-check.json')
if ($WithMediaInference) {$checkArgs+='--full'}
& $runtime @checkArgs
if ($LASTEXITCODE -ne 0) {throw 'Environment check failed. See data/setup-check.json.'}
Write-Output 'Ready. Double-click start.bat. No personal accounts, cases or API keys have been imported.'
