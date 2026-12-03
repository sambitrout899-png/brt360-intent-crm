<#
BRT 360 - bring the trained model from a rented GPU server to the GPU server that serves it, through the BRT 360
(CRM) server: the rented server sends it there (data centre to data centre - fast), the serving GPU server fetches it
from there (it reaches the CRM server already - its tunnel). Your PC only gives the logins: its SSH key is lent to
each hop for that copy (agent forwarding) - no key is copied to any server. Each copy is checked (SHA-256) and the
copy on the CRM server is deleted at the end.

  .\relay_model.ps1 -TrainHost ubuntu@4.71.129.32 -TrainPort 31777
      [-Files "brt360-train/out/brt360-telecom-gguf_gguf/Qwen2.5-7B-Instruct.Q4_K_M.gguf","brt360-train/out/brt360-telecom-holdout.jsonl"]
      [-CrmHost root@187.127.132.149] [-GpuHost brt_ai@192.168.1.233] [-GpuDir brt360-serve]
#>
param(
    [Parameter(Mandatory = $true)][string]$TrainHost,
    [int]$TrainPort = 22,
    [string[]]$Files = @("brt360-train/out/brt360-telecom-gguf_gguf/Qwen2.5-7B-Instruct.Q4_K_M.gguf", "brt360-train/out/brt360-telecom-holdout.jsonl"),
    [string]$CrmHost = "root@187.127.132.149",
    [string]$GpuHost = "brt_ai@192.168.1.233",
    [int]$GpuPort = 22,
    [string]$GpuDir = "brt360-serve",
    [string]$Key = "$env:USERPROFILE\.ssh\id_ed25519"
)
$ErrorActionPreference = "Stop"

# Git's ssh + its ssh-agent (agent forwarding needs an agent; shared with the other deploy\llm scripts)
$gitSsh = Get-Command ssh -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike "$env:SystemRoot*" } | Select-Object -First 1
if (-not $gitSsh) {
    $git = Get-Command git -ErrorAction SilentlyContinue | Select-Object -First 1
    $roots = @(); if ($git) { $roots += (Split-Path (Split-Path $git.Source)) }
    $roots += "$env:ProgramFiles\Git", "D:\Program Files\Git", "$env:LOCALAPPDATA\Programs\Git"
    foreach ($r in $roots) { if (Test-Path "$r\usr\bin\ssh.exe") { $gitSsh = Get-Command "$r\usr\bin\ssh.exe"; break } }
}
if (-not $gitSsh) { throw "Git for Windows' ssh not found" }
$bin = Split-Path $gitSsh.Source
$ssh = "$bin\ssh.exe"
function Quiet([string]$exe, [string]$a) { cmd /c "`"$exe`" $a >nul 2>&1"; return $LASTEXITCODE }
$agentFile = Join-Path $env:LOCALAPPDATA "brt360-ssh-agent.txt"
if (Test-Path $agentFile) { foreach ($l in Get-Content $agentFile) { if ($l -match '^(SSH_AUTH_SOCK|SSH_AGENT_PID)=(.+)$') { Set-Item "env:$($Matches[1])" $Matches[2] } } }
if ((Quiet "$bin\ssh-add.exe" "-l") -eq 2) {
    $out = (& "$bin\ssh-agent.exe" -s) -join "`n"
    $env:SSH_AUTH_SOCK = [regex]::Match($out, 'SSH_AUTH_SOCK=([^;]+);').Groups[1].Value
    $env:SSH_AGENT_PID = [regex]::Match($out, 'SSH_AGENT_PID=(\d+);').Groups[1].Value
    Set-Content -Path $agentFile -Encoding ascii -Value "SSH_AUTH_SOCK=$env:SSH_AUTH_SOCK", "SSH_AGENT_PID=$env:SSH_AGENT_PID"
}
$keyUnix = $Key -replace '\\', '/'
if ((Quiet "$bin\ssh-add.exe" "-l") -ne 0) {
    Write-Host "Loading your SSH key - type its passphrase once" -ForegroundColor Cyan
    & "$bin\ssh-add.exe" $keyUnix
    if ($LASTEXITCODE -ne 0) { throw "The key could not be loaded" }
}
$common = @("-o", "ServerAliveInterval=30", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20")
function On([string]$hostName, [int]$port, [string]$cmd) {
    # -A: your key is usable from that server for THIS command only (the next hop logs in with it)
    & $ssh -A -p $port @common $hostName $cmd
    if ($LASTEXITCODE -ne 0) { throw "Failed on $hostName (exit $LASTEXITCODE)" }
}
$crmIp = $CrmHost.Split("@")[-1]
$relay = "/tmp/brt360-model-relay"
$hop = "-o StrictHostKeyChecking=accept-new -o ServerAliveInterval=30"

Write-Host "==> 1/4 Checking the logins (your PC -> each server, and each server -> the CRM server)" -ForegroundColor Cyan
On $CrmHost 22 "echo CRM server OK; df -h /tmp | tail -n 1"
On $TrainHost $TrainPort "ssh $hop -o ConnectTimeout=20 $CrmHost 'echo rented server reaches the CRM server'"
On $GpuHost $GpuPort "ssh $hop -o ConnectTimeout=20 $CrmHost 'echo GPU server reaches the CRM server'"

Write-Host "==> 2/4 Rented server -> CRM server (resumable - run this again after a dropped connection, it carries on)" -ForegroundColor Cyan
$names = $Files | ForEach-Object { ($_ -split '/')[-1] }
On $CrmHost 22 "mkdir -p $relay"   # kept between runs: a part already copied is not copied again
$sums = @{}
foreach ($f in $Files) {
    $n = ($f -split '/')[-1]
    $sums[$n] = ((& $ssh -p $TrainPort @common $TrainHost "sha256sum '$f' | cut -d' ' -f1") | Out-String).Trim()
    if (-not $sums[$n]) { throw "Could not read $f on the rented server - is it still running?" }
    # already there and identical (a run that got through before its connection dropped) - nothing to copy
    $have = ((& $ssh -p 22 @common $CrmHost "test -f '$relay/$n' && sha256sum '$relay/$n' | cut -d' ' -f1") | Out-String).Trim()
    if ($have -eq $sums[$n]) { Write-Host "  $n already on the CRM server, identical - skipped" -ForegroundColor Green; continue }
    # part of it there (a dropped copy): fetch only the missing end, then check - quicker than rsync re-reading it all
    $haveSize = [int64](((& $ssh -p 22 @common $CrmHost "stat -c %s '$relay/$n' 2>/dev/null || echo 0") | Out-String).Trim())
    $fullSize = [int64](((& $ssh -p $TrainPort @common $TrainHost "stat -c %s '$f'") | Out-String).Trim())
    if ($haveSize -gt 0 -and $haveSize -lt $fullSize) {
        Write-Host ("  {0}: {1:N0} of {2:N0} MB there - fetching the missing {3:N1} MB" -f $n, ($haveSize / 1MB), ($fullSize / 1MB), (($fullSize - $haveSize) / 1MB))
        On $CrmHost 22 "ssh -p $TrainPort $hop $TrainHost 'tail -c +$($haveSize + 1) $f' >> '$relay/$n'"
        $have = ((& $ssh -p 22 @common $CrmHost "sha256sum '$relay/$n' | cut -d' ' -f1") | Out-String).Trim()
        if ($have -eq $sums[$n]) { Write-Host "  $n complete and identical" -ForegroundColor Green; continue }
        Write-Host "  still differs after the missing end - copying it whole" -ForegroundColor Yellow
        On $CrmHost 22 "rm -f '$relay/$n'"
    }
    # the CRM server pulls it with rsync: --partial keeps what arrived, --append-verify carries on from there
    $trainLogin = $TrainHost
    On $CrmHost 22 ("command -v rsync >/dev/null || { apt-get install -y -qq rsync >/dev/null 2>&1; }; " +
        "rsync -e 'ssh -p $TrainPort $hop' --partial --append-verify --info=progress2 '${trainLogin}:$f' '$relay/'")
    Write-Host "  $n copied"
}

Write-Host "==> 3/4 CRM server -> GPU server" -ForegroundColor Cyan
On $CrmHost 22 "find $relay -maxdepth 1 -name '.*' -type f -delete"   # an interrupted rsync's hidden temp files
On $GpuHost $GpuPort ("mkdir -p ~/$GpuDir && if command -v rsync >/dev/null; then " +
    "rsync -r -e 'ssh $hop' --partial --append-verify --info=progress2 '${CrmHost}:$relay/' ~/$GpuDir/; " +
    "else scp $hop ${CrmHost}:$relay/* ~/$GpuDir/; fi")

Write-Host "==> 4/4 Checking the copies on the GPU server against the rented server (SHA-256)" -ForegroundColor Cyan
$ok = $true
foreach ($n in $names) {
    $got = ((& $ssh -p $GpuPort @common $GpuHost "sha256sum ~/$GpuDir/$n | cut -d' ' -f1") | Out-String).Trim()
    if ($got -and $got -eq $sums[$n]) { Write-Host "  $n identical" -ForegroundColor Green }
    else { Write-Host "  $n DIFFERS ($got vs $($sums[$n]))" -ForegroundColor Red; $ok = $false }
}
# the copy on the CRM server goes only when the GPU server's copies are proven identical - otherwise it is kept, so
# running this again carries on from it
if (-not $ok) { throw "A copy differs - run this again before destroying the rented server (the CRM server's copy is kept)" }
On $CrmHost 22 "rm -rf $relay"
Write-Host "`nDone - the files are in ~/$GpuDir on $GpuHost, identical to the rented server's. You can destroy the rented server now." -ForegroundColor Green
