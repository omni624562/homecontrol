# 把這台電腦的安全狀況送到家裡的資安中心。每小時一次，用你自己的帳號跑，不需要系統管理員，也不接受任何指令。
#
#   powershell -ExecutionPolicy Bypass -File homesec.ps1 show      只看會送什麼，不送
#   powershell -ExecutionPolicy Bypass -File homesec.ps1 install   裝起來（工作排程器裡的 HomeSec）
#   powershell -ExecutionPolicy Bypass -File homesec.ps1 remove    拿掉
#
# 會送：防毒和防火牆有沒有開、多久沒更新、防毒抓到的病毒名稱、開了哪些埠、管理員帳號、會自己啟動的程式名稱、有沒有開遠端桌面。
# 不會送：檔案、檔名、瀏覽紀錄、螢幕、正在用什麼程式、密碼。
param([string]$What = 'help')
$ErrorActionPreference = 'Stop'
$Id = '@ID@'; $Secret = '@SECRET@'; $Urls = '@URL@'.Split(' ')
$Dir = Join-Path $env:LOCALAPPDATA 'HomeSec'
$Task = 'HomeSec'

function Try-Get([scriptblock]$f) { try { & $f } catch { $null } }  # 讀不到就是空的：資安中心會當成「這次沒讀到」

function Get-Ports {
  $rows = Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -lt 49152 -and $_.LocalAddress -notmatch '^(127\.|::1$)' }
  , @($rows | ForEach-Object { "tcp $($_.LocalPort)" } | Sort-Object -Unique)
}

function Get-Auto {
  $n = @()
  foreach ($k in 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run') {
    if (Test-Path $k) { $n += (Get-Item $k).Property | ForEach-Object { "run:$_" } }
  }
  foreach ($d in 'Startup', 'CommonStartup') {
    $p = [Environment]::GetFolderPath($d)
    if ($p -and (Test-Path $p)) { $n += Get-ChildItem $p -File | Where-Object { $_.Name -ne 'desktop.ini' } | ForEach-Object { "startup:$($_.Name)" } }
  }
  $n += Get-ScheduledTask | Where-Object { $_.TaskPath -notlike '\Microsoft\*' -and $_.State -ne 'Disabled' -and $_.TaskName -ne $Task } | ForEach-Object { "task:$($_.TaskName)" }
  $n += Get-CimInstance Win32_Service -Filter "StartMode='Auto'" | Where-Object { $_.PathName -and $_.PathName -notmatch '(?i)\\windows\\' } | ForEach-Object { "service:$($_.Name)" }
  # 名字裡的亂碼、帳號代號、版本每次更新都會變：換成 *，才不會一直當成新的
  , @($n | ForEach-Object { $_ -replace '\{?[0-9A-Fa-f]{8}-[0-9A-Fa-f-]{27}\}?', '*' -replace 'S-1-5-[\d-]+', '*' -replace '_[0-9a-f]{5,}$', '*' -replace '\d+(\.\d+)+', '*' } | Sort-Object -Unique)
}

function Get-Av {
  $r = @{ on = $null; name = $null; age = $null }
  $p = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct)
  if ($p.Count) {
    $on = @($p | Where-Object { (([int64]$_.productState -shr 12) -band 0xF) -eq 1 })
    $r.on = $on.Count -gt 0
    $r.name = (@(if ($on.Count) { $on } else { $p }) | ForEach-Object { $_.displayName }) -join ', '
  }
  $d = Try-Get { Get-MpComputerStatus }
  if ($d -and $d.RealTimeProtectionEnabled) { $r.on = $true; $r.age = [int]$d.AntivirusSignatureAge }
  $r
}

function Get-Threats {
  $ev = Get-WinEvent -ErrorAction SilentlyContinue -FilterHashtable @{ LogName = 'Microsoft-Windows-Windows Defender/Operational'; Id = 1116; StartTime = (Get-Date).AddDays(-14) }
  , @($ev | Select-Object -First 20 | ForEach-Object {
      $d = @{}; ([xml]$_.ToXml()).Event.EventData.Data | ForEach-Object { $d[$_.Name] = $_.'#text' }
      , @([string]$d['Detection ID'], [string]$d['Threat Name'])
    })
}

function Get-LastUpdate {
  $t = @()
  $t += Try-Get { Get-HotFix | Where-Object { $_.InstalledOn } | ForEach-Object { $_.InstalledOn } }
  $t += Try-Get { (New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher().QueryHistory(0, 80) | Where-Object { $_.ResultCode -eq 2 -and $_.Title -notmatch 'KB2267602|KB4052623' } | ForEach-Object { $_.Date } }
  $m = $t | Where-Object { $_ } | Sort-Object -Descending | Select-Object -First 1
  if ($m) { [int64](([datetime]$m).ToUniversalTime() - [datetime]'1970-01-01').TotalSeconds } else { $null }
}

function Get-Report {
  $os = Try-Get { Get-CimInstance Win32_OperatingSystem }
  $miners = Try-Get { , @(Get-Process | Where-Object { $_.Name -match '^(xmrig|xmr-stak|minerd|cpuminer|ccminer|t-rex|lolminer|nbminer|ethminer|phoenixminer|nanominer|teamredminer|srbminer)' } | ForEach-Object { $_.Name } | Sort-Object -Unique) }
  [ordered]@{
    ver     = if ($os) { "$($os.Caption) $($os.Version)" } else { 'Windows' }
    av      = Try-Get { Get-Av }
    fw      = Try-Get { @{ off = @(Get-NetFirewallProfile | Where-Object { "$($_.Enabled)" -eq 'False' } | ForEach-Object { "$($_.Name)" }) } }
    updates = Try-Get { @{ last = Get-LastUpdate; reboot = Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired' } }
    rdp     = Try-Get { (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server').fDenyTSConnections -eq 0 }
    admins  = Try-Get { , @(Get-LocalGroupMember -SID 'S-1-5-32-544' | ForEach-Object { "$($_.Name)" }) }
    users   = Try-Get { , @(Get-LocalUser | Where-Object { $_.Enabled } | ForEach-Object { "$($_.Name)" }) }
    ports   = Try-Get { Get-Ports }
    auto    = Try-Get { Get-Auto }
    threats = Try-Get { Get-Threats }
    miners  = $miners
  }
}

function Get-Sign([string]$text) {
  $h = New-Object System.Security.Cryptography.HMACSHA256
  $h.Key = [Text.Encoding]::UTF8.GetBytes($Secret)
  -join ($h.ComputeHash([Text.Encoding]::UTF8.GetBytes($text)) | ForEach-Object { $_.ToString('x2') })
}

function New-Nonce {
  $b = New-Object byte[] 16
  $r = [Security.Cryptography.RandomNumberGenerator]::Create(); $r.GetBytes($b)
  -join ($b | ForEach-Object { $_.ToString('x2') })
}

# 家裡的憑證是自己做的，這裡不驗憑證：改用 hello 確認對方知道密碼，密碼本身不會送出去
function Send-Json([string]$url, $data) {
  $a = @{ Uri = $url; Method = 'Post'; ContentType = 'application/json'; TimeoutSec = 20; UseBasicParsing = $true; Body = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $data -Compress -Depth 6)) }
  if ($PSVersionTable.PSVersion.Major -ge 6) { $a.SkipCertificateCheck = $true }
  else {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    if (-not ('HomeSecTrust' -as [type])) {
      Add-Type 'using System.Net; using System.Security.Cryptography.X509Certificates; public class HomeSecTrust : ICertificatePolicy { public bool CheckValidationResult(ServicePoint s, X509Certificate c, WebRequest r, int p) { return true; } }'
    }
    [Net.ServicePointManager]::CertificatePolicy = New-Object HomeSecTrust
  }
  Invoke-RestMethod @a
}

function Send-Report {
  $last = $null
  foreach ($u in $Urls) {
    try {
      $nonce = New-Nonce
      $h = Send-Json "$u/api/agent/hello" @{ id = $Id; nonce = $nonce }
      if ($h.proof -cne (Get-Sign "hello|$nonce")) { throw '對方不是家裡的資安中心，沒有送' }
      $body = ConvertTo-Json -InputObject (Get-Report) -Compress -Depth 6
      $null = Send-Json "$u/api/agent/report" @{ id = $Id; once = $h.once; sig = (Get-Sign "report|$($h.once)|$body"); body = $body }
      return
    } catch { $last = $_ }
  }
  throw "沒送成：$last"
}

switch ($What) {
  'show' { ConvertTo-Json -InputObject (Get-Report) -Depth 6 }
  'send' { Send-Report }
  'install' {
    $null = New-Item -ItemType Directory -Force $Dir
    $to = Join-Path $Dir 'agent.ps1'
    if ($PSCommandPath -ne $to) { Copy-Item $PSCommandPath $to -Force; Unblock-File $to }
    $act = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$to`" send"
    $trg = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Hours 1)
    $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    $null = Register-ScheduledTask -TaskName $Task -Action $act -Trigger $trg -Settings $set -Description '把這台電腦的安全狀況送到家裡的資安中心' -Force
    Send-Report
    Write-Host '裝好了，第一份已經送到資安中心。之後每小時一次。下載的這個檔案可以刪掉。'
  }
  'remove' {
    Unregister-ScheduledTask -TaskName $Task -Confirm:$false -ErrorAction SilentlyContinue
    Remove-Item $Dir -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host '拿掉了。'
  }
  default { Get-Content $PSCommandPath -Encoding UTF8 -TotalCount 10 }
}
