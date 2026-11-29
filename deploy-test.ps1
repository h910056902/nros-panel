<#
.SYNOPSIS
  部署 ocspeed 纯净度方案 Step 0-6 到路由器并做基础测试。
  从环境变量 ROUTER_PW 读取密码（不硬编码）。
.EXAMPLE
  $env:ROUTER_PW = '<路由器 root 密码>'
  .\deploy-test.ps1
.NOTES
  需要 PuTTY plink/pscp。设备无 SFTP，pscp 使用旧 SCP 协议（dropbear 支持）。
#>
param(
  [string]$HostAddr = '192.168.66.1',
  [string]$User = 'root',
  [string]$Port = '22',
  [switch]$NoUCI,
  [switch]$Enable,
  [string]$HostKey = 'SHA256:yKhW1Q5wJjVZzBGJ8w2AmAJ1whrQ3i5q89FlkZKBPOw'
)

$ErrorActionPreference = 'Stop'
if ($env:ROUTER_HOST) { $HostAddr = $env:ROUTER_HOST }
if ($env:ROUTER_USER) { $User = $env:ROUTER_USER }
if ($env:ROUTER_PORT) { $Port = $env:ROUTER_PORT }

$PW = $env:ROUTER_PW
if (-not $PW) { throw "请设置环境变量 ROUTER_PW（路由器 SSH 密码）后重试" }

$plink = (Get-Command plink -ErrorAction SilentlyContinue).Source
if (-not $plink) { $plink = 'C:\Program Files\PuTTY\plink.exe' }
$pscp  = (Get-Command pscp -ErrorAction SilentlyContinue).Source
if (-not $pscp) { $pscp = 'C:\Program Files\PuTTY\pscp.exe' }
if (-not (Test-Path $plink) -or -not (Test-Path $pscp)) { throw "找不到 plink/pscp" }

$repo = Split-Path -Parent $MyInvocation.MyCommand.Path
$sshArgs = @('-ssh','-pw',$PW,'-P',$Port,'-hostkey',$HostKey,'-batch')
$scpArgs = @('-scp','-pw',$PW,'-P',$Port,'-hostkey',$HostKey,'-batch')

function Invoke-Router([string]$cmd) {
  Write-Host ("`n>>> " + $cmd) -ForegroundColor Cyan
  & $plink @sshArgs ($User + '@' + $HostAddr) $cmd
  if ($LASTEXITCODE -ne 0) { throw ("远端命令失败 rc=" + $LASTEXITCODE + " : " + $cmd) }
}

function Send-File([string]$local, [string]$remote) {
  Write-Host (">>> upload " + (Split-Path $local -Leaf) + " -> " + $remote) -ForegroundColor Cyan
  & $pscp @scpArgs $local ($User + '@' + $HostAddr + ':' + $remote)
  if ($LASTEXITCODE -ne 0) { throw ("上传失败 rc=" + $LASTEXITCODE + " : " + $local) }
}

# 1. 备份
Invoke-Router 'mkdir -p /etc/openclash-helper/backup-purity; cp -f /usr/libexec/openclash-helper/speedswitch.sh /etc/openclash-helper/backup-purity/speedswitch.sh.bak 2>/dev/null; cp -f /usr/lib/lua/luci/view/ocspeed.htm /etc/openclash-helper/backup-purity/ocspeed.htm.bak 2>/dev/null; cp -f /usr/lib/lua/luci/controller/ocspeed.lua /etc/openclash-helper/backup-purity/ocspeed.lua.bak 2>/dev/null; echo backup-ok'

# 1.5 规范化换行符（LuCI tparser.so 不接受 CRLF 的 \r，会报"未完成的字符串"）
$normalize = @('ocspeed\speedswitch.sh','ocspeed\ocspeed.lua','ocspeed\ocspeed.htm')
foreach ($rel in $normalize) {
  $p = Join-Path $repo $rel
  $bytes = [IO.File]::ReadAllBytes($p)
  $out = New-Object byte[] $bytes.Length
  $j = 0
  for ($i = 0; $i -lt $bytes.Length; $i++) { if ($bytes[$i] -ne 13) { $out[$j] = $bytes[$i]; $j++ } }
  if ($j -ne $bytes.Length) {
    $trimmed = New-Object byte[] $j
    [Array]::Copy($out, $trimmed, $j)
    [IO.File]::WriteAllBytes($p, $trimmed)
    Write-Host ("normalized CR: " + $rel) -ForegroundColor Yellow
  }
}
# 2. 上传核心文件
Send-File (Join-Path $repo 'ocspeed\speedswitch.sh') '/usr/libexec/openclash-helper/speedswitch.sh'
Invoke-Router 'chmod 0755 /usr/libexec/openclash-helper/speedswitch.sh'
Send-File (Join-Path $repo 'ocspeed\ocspeed.lua') '/usr/lib/lua/luci/controller/ocspeed.lua'
Send-File (Join-Path $repo 'ocspeed\ocspeed.htm') '/usr/lib/lua/luci/view/ocspeed.htm'

# 3. UCI 默认值（只补新增键）
if (-not $NoUCI) {
  $uciCmds = @(
    'uci -q get ocspeed.main.purity_enable >/dev/null || uci set ocspeed.main.purity_enable=0',
    'uci -q get ocspeed.main.purity_probe >/dev/null || uci set ocspeed.main.purity_probe=5',
    'uci -q get ocspeed.main.purity_cache_hours >/dev/null || uci set ocspeed.main.purity_cache_hours=24',
    'uci -q get ocspeed.main.purity_gate_enable >/dev/null || uci set ocspeed.main.purity_gate_enable=0',
    'uci -q get ocspeed.main.purity_min_score >/dev/null || uci set ocspeed.main.purity_min_score=50',
    'uci -q get ocspeed.main.purity_forbid_hosting_ai >/dev/null || uci set ocspeed.main.purity_forbid_hosting_ai=0'
  )
  if ($Enable) { $uciCmds += 'uci set ocspeed.main.purity_enable=1' }
  $uciCmds += 'uci commit ocspeed'
  $uciCmds += 'echo uci-ok'
  Invoke-Router ($uciCmds -join '; ')
}

# 4. 验证
Invoke-Router 'rm -f /tmp/luci-indexcache /tmp/luci-indexcache.* 2>/dev/null; rm -rf /tmp/luci-modulecache 2>/dev/null; sh -n /usr/libexec/openclash-helper/speedswitch.sh && echo SH_SYNTAX_OK'
Invoke-Router '/usr/libexec/openclash-helper/speedswitch.sh status | head -c 800'
Invoke-Router 'uci show ocspeed.main | grep purity'

Write-Host "`n=== 部署完成 ===" -ForegroundColor Green
if ($Enable) {
  Write-Host "purity_enable=1，可手动采集：speedswitch.sh purity" -ForegroundColor Yellow
} else {
  Write-Host "纯净度采集/闸门默认关闭。启用：uci set ocspeed.main.purity_enable=1; uci commit ocspeed" -ForegroundColor Yellow
}