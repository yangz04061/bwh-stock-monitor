<#
  搬瓦工 (BandwagonHost) 限量/低价套餐库存监控
  原理: 访问 cart.php?a=add&pid=N
        - 跳转到 confproduct          => 有货 (AVAIL); 页面写明需邀请码则为 INVITE, 不提醒
        - 页面含 "Out of Stock"        => 缺货 (OOS)
        - 跳回 cart.php 首页           => 不存在 (NONE)
  用法:
    双击 start_monitor.bat           持续监控
    .\bwh_monitor.ps1 -Once          只检查一次并打印状态
    .\bwh_monitor.ps1 -NoBrowser     有货时不自动打开浏览器
    .\bwh_monitor.ps1 -PushUrl "https://api.day.app/你的KEY/{title}/{body}"   同时推送到手机(Bark)
#>
param(
    # 重点盯防的 pid (每轮都查)
    [int[]]$WatchPids = @(87, 145, 156, 157, 162, 163, 164, 179),
    # 永不提醒的 pid (需要邀请码才能买: 151 MINIBOX, 152 BIGGERBOX, 159 The Amsterdam Plan)
    [int[]]$ExcludePids = @(151, 152, 159),
    # 重点列表检查间隔(秒)
    [int]$IntervalSec = 60,
    # 全量扫描间隔(分钟): 扫 1..(最大已知pid+20), 用来发现任何补货或新上架的限量版
    [int]$FullScanMin = 30,
    # 手机推送 URL, 支持 {title} {body} 占位符 (Bark / Server酱 / PushPlus 等), 留空不推送
    [string]$PushUrl = "",
    # 有货时是否自动打开浏览器到购买页
    [switch]$NoBrowser,
    [switch]$Once
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Base    = 'https://bandwagonhost.com/cart.php?a=add&pid='
$LogFile = Join-Path $PSScriptRoot 'bwh_monitor.log'
$UA      = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'

function Write-Log([string]$msg) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
    Write-Host $line
    # 日志文件偶尔被杀毒/索引占用, 重试几次, 写不进也不影响监控
    for ($i = 0; $i -lt 3; $i++) {
        try { [IO.File]::AppendAllText($LogFile, $line + "`r`n", [Text.Encoding]::UTF8); break }
        catch { Start-Sleep -Milliseconds 200 }
    }
}

function Get-PlanStatus([int]$id) {
    $url = "$Base$id"
    try {
        # 每次独立会话, 避免购物车累积
        $r = Invoke-WebRequest -UseBasicParsing -Uri $url -UserAgent $UA -TimeoutSec 30 -SessionVariable sess
    } catch {
        return [pscustomobject]@{ Pid = $id; Status = 'ERR'; Name = $_.Exception.Message; Price = ''; Url = $url }
    }
    $final = "$($r.BaseResponse.ResponseUri)"
    $html  = $r.Content
    $status = if ($html -match 'Out of Stock') { 'OOS' }
              elseif ($final -match 'confproduct') { if ($html -match 'Invite code required') { 'INVITE' } else { 'AVAIL' } }
              else { 'NONE' }
    $name = ''; $price = ''
    if ($status -eq 'AVAIL') {
        $text = $html -replace '(?s)<script.*?</script>', '' -replace '<[^>]+>', ' ' -replace '&nbsp;', ' ' -replace '\s+', ' '
        $m = [regex]::Match($text, 'Self-managed - (.+?)\s*(\*\*|SSD:|RAM:)')
        if ($m.Success) { $name = $m.Groups[1].Value.Trim() }
        $price = ([regex]::Matches($html, '\$[\d\.]+ USD [A-Za-z\-]+') | ForEach-Object Value | Select-Object -Unique) -join ' / '
    }
    [pscustomobject]@{ Pid = $id; Status = $status; Name = $name; Price = $price; Url = $url }
}

function Send-Alert($plan) {
    $title = "搬瓦工有货: pid=$($plan.Pid)"
    $body  = "$($plan.Name)  $($plan.Price)  $($plan.Url)"
    Write-Log "*** 有货 *** $body"

    # 1) 蜂鸣
    try { 1..3 | ForEach-Object { [console]::Beep(1200, 300); Start-Sleep -Milliseconds 150 } } catch {}

    # 2) Windows 通知 (WinRT toast, 失败则用托盘气泡)
    try {
        [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
        [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
        $esc = { param($s) [Security.SecurityElement]::Escape($s) }
        $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
        $xml.LoadXml("<toast scenario='reminder' launch='$(& $esc $plan.Url)' activationType='protocol'><visual><binding template='ToastGeneric'><text>$(& $esc $title)</text><text>$(& $esc $body)</text></binding></visual><actions><action content='去购买' activationType='protocol' arguments='$(& $esc $plan.Url)'/></actions></toast>")
        $appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
        [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
    } catch {
        try {
            Add-Type -AssemblyName System.Windows.Forms, System.Drawing
            $n = New-Object System.Windows.Forms.NotifyIcon
            $n.Icon = [System.Drawing.SystemIcons]::Information; $n.Visible = $true
            $n.ShowBalloonTip(30000, $title, $body, 'Info')
        } catch { Write-Log "桌面通知失败: $($_.Exception.Message)" }
    }

    # 3) 打开购买页
    if (-not $NoBrowser) { Start-Process $plan.Url }

    # 4) 手机推送
    if ($PushUrl) {
        try {
            $u = $PushUrl.Replace('{title}', [uri]::EscapeDataString($title)).Replace('{body}', [uri]::EscapeDataString($body))
            Invoke-WebRequest -UseBasicParsing -Uri $u -TimeoutSec 15 | Out-Null
        } catch { Write-Log "手机推送失败: $($_.Exception.Message)" }
    }
}

$state = @{}   # pid -> 上次状态

function Check-Pids([int[]]$ids, [string]$label) {
    $avail = @()
    foreach ($id in $ids) {
        $p = Get-PlanStatus $id
        $prev = $state[$id]
        # 提醒条件: 重点 pid 有货, 或非重点 pid 从缺货/不存在变为有货 (首次全量扫描只建立基线, 不提醒常规在售套餐)
        # 排除列表和需要邀请码 (INVITE) 的套餐不提醒
        if ($p.Status -eq 'AVAIL' -and $prev -ne 'AVAIL' -and $ExcludePids -notcontains $id -and
            (($script:WatchPids -contains $id) -or $prev)) { Send-Alert $p }
        elseif ($prev -and $prev -ne $p.Status -and $p.Status -ne 'ERR') {
            Write-Log "pid=$id 状态变化: $prev -> $($p.Status)"
            # 新出现的 pid (NONE -> OOS) 通常是新限量版预告, 也提醒一下
            if ($prev -eq 'NONE' -and $p.Status -eq 'OOS') { Write-Log "pid=$id 新出现(暂缺货), 已加入重点监控"; $script:WatchPids += $id }
        }
        if ($p.Status -ne 'ERR') { $state[$id] = $p.Status } else { Write-Log "pid=$id 请求失败: $($p.Name)" }
        if ($p.Status -eq 'AVAIL') { $avail += $p }
        Start-Sleep -Milliseconds (300 + (Get-Random -Maximum 400))
    }
    return , $avail
}

if ($Once) {
    $WatchPids | ForEach-Object { Get-PlanStatus $_; Start-Sleep -Milliseconds 300 } | Format-Table -AutoSize | Out-String -Width 250
    return
}

# 单实例: 开机自启后再双击 bat, 不会重复提醒
$mutex = New-Object Threading.Mutex($false, 'Global\BwhStockMonitor')
if (-not $mutex.WaitOne(0)) { Write-Host '监控已在运行 (可能是开机自启的后台实例), 本窗口退出.'; return }

Write-Log "开始监控. 重点 pid: $($WatchPids -join ','); 间隔 ${IntervalSec}s; 全量扫描每 ${FullScanMin} 分钟"
$lastFull = [datetime]::MinValue
while ($true) {
    try {
        if (((Get-Date) - $lastFull).TotalMinutes -ge $FullScanMin) {
            $known = @($state.Keys | Where-Object { $state[$_] -ne 'NONE' })
            $maxPid = if ($known) { ($known | Measure-Object -Maximum).Maximum } else { 180 }
            Write-Log "全量扫描 1..$($maxPid + 20) ..."
            $a = Check-Pids (1..($maxPid + 20)) 'full'
            Write-Log ("全量扫描完成, 当前有货 {0} 个 pid" -f $a.Count)
            $lastFull = Get-Date
        } else {
            $a = Check-Pids ($WatchPids | Select-Object -Unique) 'watch'
            $s = ($WatchPids | Select-Object -Unique | ForEach-Object { "$_=$($state[$_])" }) -join ' '
            Write-Log "重点检查: $s"
        }
    } catch { Write-Log "本轮异常: $($_.Exception.Message)" }
    Start-Sleep -Seconds ($IntervalSec + (Get-Random -Maximum 15))
}
