param([switch]$InstallAffWSL)
$ErrorActionPreference='Stop'
$base=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$qemu=Join-Path $base 'vendor/qemu-img/qemu-img.exe'
if (-not (Test-Path -LiteralPath $qemu)) { throw '缺少随工程包提供的qemu-img组件，请恢复vendor/qemu-img目录。' }
& $qemu --version
if ($LASTEXITCODE -ne 0) { throw 'qemu-img不能启动，请检查依赖DLL。' }
if ($InstallAffWSL) {
 & "$env:SystemRoot/System32/wsl.exe" -d Ubuntu -u root -- sh -c 'apt-get update && apt-get install -y afflib-tools'
 if ($LASTEXITCODE -ne 0) { throw 'AFF读取器安装失败。须先安装WSL及Ubuntu；其他格式不依赖此组件。' }
}
Write-Output 'RAW/E01/ISO及虚拟盘适配器已检查。Windows AFF读取另需Ubuntu中的affcat（或PATH中的原生affcat）。运行时不需下载镜像或联网。'
