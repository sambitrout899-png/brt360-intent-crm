<#
BRT 360 - download one big file (the trained model) from a far-away server quickly: it is split into pieces on the
server, the pieces come down in parallel (one SSH connection over a long distance is slow however fast the internet
is - eight are about eight times faster), they are joined here and the result is checked against the server (SHA-256).

  .\fetch_parallel.ps1 -GpuHost ubuntu@4.71.129.32 -Port 31777 -Key "$env:USERPROFILE\.ssh\id_ed25519" `
      -Remote "brt360-train/out/brt360-telecom-gguf_gguf/Qwen2.5-7B-Instruct.Q4_K_M.gguf" -Local "$env:USERPROFILE\Downloads\brt360-telecom.gguf"
#>
param(
    [Parameter(Mandatory = $true)][string]$GpuHost,
    [int]$Port = 22,
    [string]$Key = "",
    [Parameter(Mandatory = $true)][string]$Remote,   # path on the server (relative to the login's home, or absolute)
    [Parameter(Mandatory = $true)][string]$Local,
    [ValidateRange(1, 32)][int]$Parts = 8
)
$ErrorActionPreference = "Stop"

# Git's ssh + ssh-agent: the key's passphrase once for all the parallel copies (shared with the other deploy\llm scripts)
$gitSsh = Get-Command ssh -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike "$env:SystemRoot*" } | Select-Object -First 1
if (-not $gitSsh) {
    $git = Get-Command git -ErrorAction SilentlyContinue | Select-Object -First 1
    $roots = @(); if ($git) { $roots += (Split-Path (Split-Path $git.Source)) }
    $roots += "$env:ProgramFiles\Git", "D:\Program Files\Git", "$env:LOCALAPPDATA\Programs\Git"
    foreach ($r in $roots) { if (Test-Path "$r\usr\bin\ssh.exe") { $gitSsh = Get-Command "$r\usr\bin\ssh.exe"; break } }
}
if (-not $gitSsh) { throw "Git for Windows' ssh not found - it is needed for the parallel copies (one passphrase for all)" }
$bin = Split-Path $gitSsh.Source
$ssh = "$bin\ssh.exe"; $scp = "$bin\scp.exe"
function Quiet([string]$exe, [string]$a) { cmd /c "`"$exe`" $a >nul 2>&1"; return $LASTEXITCODE }
$agentFile = Join-Path $env:LOCALAPPDATA "brt360-ssh-agent.txt"
if (Test-Path $agentFile) { foreach ($l in Get-Content $agentFile) { if ($l -match '^(SSH_AUTH_SOCK|SSH_AGENT_PID)=(.+)$') { Set-Item "env:$($Matches[1])" $Matches[2] } } }
if ((Quiet "$bin\ssh-add.exe" "-l") -eq 2) {
    $out = (& "$bin\ssh-agent.exe" -s) -join "`n"
    $env:SSH_AUTH_SOCK = [regex]::Match($out, 'SSH_AUTH_SOCK=([^;]+);').Groups[1].Value
    $env:SSH_AGENT_PID = [regex]::Match($out, 'SSH_AGENT_PID=(\d+);').Groups[1].Value
    Set-Content -Path $agentFile -Encoding ascii -Value "SSH_AUTH_SOCK=$env:SSH_AUTH_SOCK", "SSH_AGENT_PID=$env:SSH_AGENT_PID"
}
# the key (Git's ssh reads Windows paths with forward slashes)
$keyPath = if ($Key) { $Key } else { "$env:USERPROFILE\.ssh\id_ed25519" }
$keyUnix = $keyPath -replace '\\', '/'
if ((Quiet "$bin\ssh-add.exe" "-l") -ne 0) {
    Write-Host "Loading your SSH key - type its passphrase once" -ForegroundColor Cyan
    & "$bin\ssh-add.exe" $keyUnix
}
$opts = @("-P", "$Port", "-o", "ServerAliveInterval=30", "-o", "StrictHostKeyChecking=accept-new", "-i", $keyUnix)
$sshOpts = @("-p", "$Port", "-o", "ServerAliveInterval=30", "-o", "StrictHostKeyChecking=accept-new", "-i", $keyUnix)

$dir = Split-Path $Local -Parent
$name = Split-Path $Local -Leaf
$tmp = Join-Path $dir "$name.parts"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

Write-Host "==> Splitting into $Parts pieces on the server" -ForegroundColor Cyan
$remoteParts = "/tmp/brt360-fetch"
$info = & $ssh @sshOpts $GpuHost "set -e; rm -rf $remoteParts; mkdir -p $remoteParts; f='$Remote'; split -n $Parts -d -a 2 `"`$f`" $remoteParts/p_; ls $remoteParts; echo SIZE `$(stat -c %s `"`$f`"); echo SHA `$(sha256sum `"`$f`" | cut -d' ' -f1)"
if ($LASTEXITCODE -ne 0) { throw "Splitting on the server failed" }
$pieces = @($info | Where-Object { $_ -match '^p_\d+$' })
$size = [int64](($info | Where-Object { $_ -like "SIZE *" }) -replace 'SIZE ', '')
$sha = (($info | Where-Object { $_ -like "SHA *" }) -replace 'SHA ', '').ToUpper()
Write-Host ("{0} pieces, {1:N0} MB in all" -f $pieces.Count, ($size / 1MB))

Write-Host "==> Downloading the pieces in parallel" -ForegroundColor Cyan
$jobs = foreach ($p in $pieces) {
    Start-Job -ArgumentList $scp, $opts, "${GpuHost}:$remoteParts/$p", (Join-Path $tmp $p), $env:SSH_AUTH_SOCK -ScriptBlock {
        param($scp, $opts, $src, $dst, $sock)
        $env:SSH_AUTH_SOCK = $sock
        & $scp -q @opts $src $dst
        if ($LASTEXITCODE -ne 0) { throw "piece $src failed (exit $LASTEXITCODE)" }
    }
}
$start = Get-Date
while ($jobs | Where-Object State -eq "Running") {
    Start-Sleep 10
    $got = (Get-ChildItem $tmp -File | Measure-Object Length -Sum).Sum
    $secs = ((Get-Date) - $start).TotalSeconds
    $rate = $got / [math]::Max(1, $secs)
    Write-Host ("  {0:N0} of {1:N0} MB  ({2:N2} MB/s, about {3:N0} min left)" -f ($got / 1MB), ($size / 1MB), ($rate / 1MB), (($size - $got) / [math]::Max(1, $rate) / 60))
}
$failed = $jobs | Where-Object State -ne "Completed"
if ($failed) { $failed | Receive-Job -ErrorAction Continue; throw "Some pieces failed - run this again (finished pieces are downloaded again too)" }
$jobs | Remove-Job

Write-Host "==> Joining and checking" -ForegroundColor Cyan
$list = ($pieces | Sort-Object | ForEach-Object { "`"$(Join-Path $tmp $_)`"" }) -join "+"
cmd /c "copy /b $list `"$Local`" >nul"
if ($LASTEXITCODE -ne 0) { throw "Joining the pieces failed" }
$localSha = (Get-FileHash -Algorithm SHA256 $Local).Hash.ToUpper()
if ($localSha -ne $sha) { throw "The joined file does not match the server ($localSha vs $sha) - run this again" }
Remove-Item $tmp -Recurse -Force
& $ssh @sshOpts $GpuHost "rm -rf $remoteParts" | Out-Null
Write-Host ("Done - {0} ({1:N0} MB), identical to the server's (SHA-256)." -f $Local, ((Get-Item $Local).Length / 1MB)) -ForegroundColor Green
