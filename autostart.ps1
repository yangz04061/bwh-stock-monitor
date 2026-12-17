<#
  设置/取消开机自启 (当前用户登录后在后台静默运行监控, 无需管理员权限)
    .\autostart.ps1            启用开机自启并立即在后台启动
    .\autostart.ps1 -Remove    取消开机自启
    .\autostart.ps1 -Stop      停止正在后台运行的监控
#>
param([switch]$Remove, [switch]$Stop)

$script  = Join-Path $PSScriptRoot 'bwh_monitor.ps1'
$lnkPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'BWH Stock Monitor.lnk'
$psExe   = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$psArgs  = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""

function Stop-Monitor {
    $procs = Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
             Where-Object { $_.CommandLine -like '*bwh_monitor.ps1*' -and $_.ProcessId -ne $PID }
    $procs | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host "已停止 $(@($procs).Count) 个监控进程"
}

if ($Stop)   { Stop-Monitor; return }
if ($Remove) {
    if (Test-Path $lnkPath) { Remove-Item $lnkPath; Write-Host "已取消开机自启: $lnkPath" } else { Write-Host '未设置开机自启' }
    return
}

$sh  = New-Object -ComObject WScript.Shell
$lnk = $sh.CreateShortcut($lnkPath)
$lnk.TargetPath       = $psExe
$lnk.Arguments        = $psArgs
$lnk.WorkingDirectory = $PSScriptRoot
$lnk.WindowStyle      = 7   # 最小化 (配合 -WindowStyle Hidden 基本不可见)
$lnk.Description      = 'BandwagonHost 库存监控'
$lnk.Save()
Write-Host "已设置开机自启: $lnkPath"

# 立即在后台启动一份 (脚本自带单实例锁, 已在运行则自动退出)
Start-Process $psExe -ArgumentList $psArgs -WindowStyle Hidden -WorkingDirectory $PSScriptRoot
Write-Host '监控已在后台启动, 日志: ' (Join-Path $PSScriptRoot 'bwh_monitor.log')
