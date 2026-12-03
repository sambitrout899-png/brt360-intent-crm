<#
BRT 360 - run the platform's own model (brt360-telecom) on a dedicated GPU server instead of the CRM server's CPU.
Driven from this PC; the GPU server can be on a private network (e.g. 192.168.1.233) - it dials out to the CRM
server over SSH and keeps that tunnel open, so nothing is opened to the internet on either side.

  .\serve_on_gpu.ps1 -Action setup                      # GPU server: Ollama + the model sized to its GPU (once, ~10 min)
  .\serve_on_gpu.ps1 -Action import -Gguf crm:/tmp/brt360-telecom.gguf   # optional: YOUR fine-tuned model (from the CRM server or this PC)
  .\serve_on_gpu.ps1 -Action link                       # the always-on tunnel GPU -> CRM server (once)
  .\serve_on_gpu.ps1 -Action use -Environment staging   # staging's AI uses the GPU model (then production)
  .\serve_on_gpu.ps1 -Action status                     # GPU, tunnel, which model each environment uses
  .\serve_on_gpu.ps1 -Action bench                      # answer time on the GPU and through the tunnel
  .\serve_on_gpu.ps1 -Action local -Environment staging # back to the CRM server's own model (nothing deleted)

Options: -GpuHost brt_ai@192.168.1.233 (any login allowed to sudo - it asks for the password when needed; -GpuPort for a non-22 SSH port), -CrmHost root@187.127.132.149,
-TunnelPort 11435 (where the GPU model appears on the CRM server; its own CPU model keeps 11434), -BaseModel qwen2.5:14b-instruct.
"use" needs the compose file that reads LOCAL_LLM_BASE_URL - deploy once first (deploy_docker.ps1).
#>
param(
    [ValidateSet("setup", "import", "link", "use", "local", "status", "bench")][string]$Action = "status",
    [string]$GpuHost = "brt_ai@192.168.1.233",
    [int]$GpuPort = 22,
    [string]$CrmHost = "root@187.127.132.149",
    [ValidateSet("staging", "production", "both")][string]$Environment = "staging",
    [int]$TunnelPort = 11435,
    [string]$BaseModel = "",
    [string]$Gguf = ""
)
$ErrorActionPreference = "Stop"
$OutputEncoding = New-Object System.Text.UTF8Encoding $false   # what is piped to ssh: UTF-8, no BOM
# A key's passphrase is typed once, not at every step: Windows' own ssh-agent when its service runs, otherwise Git's
# ssh-agent (needs no admin rights) - started once, reused by later runs, the key added on first use.
$winSsh = Join-Path $env:SystemRoot "System32\OpenSSH"
$winAgentUp = (Get-Service ssh-agent -ErrorAction SilentlyContinue).Status -eq "Running"
$gitSsh = Get-Command ssh -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike "$env:SystemRoot*" } | Select-Object -First 1
if (-not $gitSsh) {  # Git's usr\bin is often not on PATH - it sits next to git.exe's folder
    $git = Get-Command git -ErrorAction SilentlyContinue | Select-Object -First 1
    $roots = @()
    if ($git) { $roots += (Split-Path (Split-Path $git.Source)) }
    $roots += "$env:ProgramFiles\Git", "D:\Program Files\Git", "$env:LOCALAPPDATA\Programs\Git"
    foreach ($r in $roots) {
        if (Test-Path "$r\usr\bin\ssh.exe") { $gitSsh = Get-Command "$r\usr\bin\ssh.exe"; break }
    }
}
function Native-Quiet([string]$exe, [string]$arguments) {  # exit code only (PowerShell 5.1 would throw on native stderr)
    cmd /c "`"$exe`" $arguments >nul 2>&1"
    return $LASTEXITCODE
}
if ($winAgentUp -and (Test-Path "$winSsh\ssh.exe")) {
    Set-Alias ssh "$winSsh\ssh.exe" -Scope Script
    Set-Alias scp "$winSsh\scp.exe" -Scope Script
} elseif ($gitSsh) {
    $bin = Split-Path $gitSsh.Source
    Set-Alias ssh "$bin\ssh.exe" -Scope Script
    Set-Alias scp "$bin\scp.exe" -Scope Script
    $agentFile = Join-Path $env:LOCALAPPDATA "brt360-ssh-agent.txt"
    if (Test-Path $agentFile) {
        foreach ($l in Get-Content $agentFile) { if ($l -match '^(SSH_AUTH_SOCK|SSH_AGENT_PID)=(.+)$') { Set-Item "env:$($Matches[1])" $Matches[2] } }
    }
    if ((Native-Quiet "$bin\ssh-add.exe" "-l") -eq 2) {  # 2 = no agent reachable
        $out = (& "$bin\ssh-agent.exe" -s) -join "`n"
        $sock = [regex]::Match($out, 'SSH_AUTH_SOCK=([^;]+);').Groups[1].Value
        $agentPid = [regex]::Match($out, 'SSH_AGENT_PID=(\d+);').Groups[1].Value
        if (-not $sock) { throw "Could not start ssh-agent: $out" }
        $env:SSH_AUTH_SOCK = $sock; $env:SSH_AGENT_PID = $agentPid
        Set-Content -Path $agentFile -Encoding ascii -Value "SSH_AUTH_SOCK=$sock", "SSH_AGENT_PID=$agentPid"
    }
    if ((Native-Quiet "$bin\ssh-add.exe" "-l") -eq 1) {  # 1 = agent has no key yet
        Write-Host "Loading your SSH key - type its passphrase once (kept until you sign out or restart)" -ForegroundColor Cyan
        & "$bin\ssh-add.exe"
    }
}
$here = $PSScriptRoot
$remote = "brt360-serve"   # on the GPU server, under the login's home
$dirs = @{ production = "/opt/brt360"; staging = "/opt/brt360-staging" }
$envs = if ($Environment -eq "both") { @("staging", "production") } else { @($Environment) }

function Invoke-Remote([string]$sshHost, [int]$port, [string]$script, [switch]$Tty) {
    # the script goes in on stdin (LF endings), so quoting survives PowerShell
    $body = ($script -replace "`r`n", "`n")
    if ($Tty) { ssh -t -p $port -o ConnectTimeout=15 -o ServerAliveInterval=30 $sshHost $body }
    # Windows PowerShell adds CR-LF (and may add a UTF-8 BOM) to whatever it pipes to ssh - the far side strips
    # both before bash reads it (these scripts are plain ASCII, so those bytes are never wanted)
    else { $body | ssh -p $port -o ConnectTimeout=15 -o ServerAliveInterval=30 $sshHost "LC_ALL=C tr -d '\r\357\273\277' | bash -s" }
    if ($LASTEXITCODE -ne 0) { throw "Failed on $sshHost (exit $LASTEXITCODE)" }
}
function Gpu([string]$script, [switch]$Tty) { Invoke-Remote $GpuHost $GpuPort $script -Tty:$Tty }
function Crm([string]$script) { Invoke-Remote $CrmHost 22 $script }
function Upload-Scripts {
    ssh -p $GpuPort $GpuHost "mkdir -p ~/$remote"
    scp -P $GpuPort "$here\..\local_llm.sh" "$here\gpu_tunnel.sh" "${GpuHost}:~/$remote/"
    if ($LASTEXITCODE -ne 0) { throw "Upload to $GpuHost failed - check: ssh -p $GpuPort $GpuHost" }
    Gpu "sed -i 's/\r$//' ~/$remote/*.sh"
}
$sudo = if ($GpuHost -like "root@*") { "" } else { "sudo " }   # only for the tunnel service; local_llm.sh calls sudo itself

switch ($Action) {
    "setup" {
        Write-Host "==> GPU server $GpuHost : checking the NVIDIA driver" -ForegroundColor Cyan
        Gpu "nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader || { echo 'No working NVIDIA driver (nvidia-smi failed). Install it first, e.g. Ubuntu: sudo ubuntu-drivers install && sudo reboot' >&2; exit 1; }"
        Upload-Scripts
        $base = if ($BaseModel) { "BASE_MODEL=$BaseModel " } else { "" }
        Write-Host "==> Installing Ollama and the model (sized to the GPU's memory)" -ForegroundColor Cyan
        Gpu "${base}bash ~/$remote/local_llm.sh install" -Tty
        Write-Host "`nNext: .\serve_on_gpu.ps1 -Action link   (optionally first -Action import -Gguf ... for your fine-tuned model)" -ForegroundColor Green
    }
    "import" {
        if (-not $Gguf) { throw "-Gguf is needed: crm:/tmp/brt360-telecom.gguf (on the CRM server) or a path on this PC" }
        Upload-Scripts
        $name = Split-Path ($Gguf -replace '^crm:', '') -Leaf
        Write-Host "==> Copying $name to the GPU server" -ForegroundColor Cyan
        if ($Gguf -like "crm:*") {
            # -3: through this PC, so the two servers need no keys for each other
            scp -3 "${CrmHost}:$($Gguf.Substring(4))" "scp://${GpuHost}:$GpuPort/$remote/$name"
        } else {
            scp -P $GpuPort $Gguf "${GpuHost}:~/$remote/$name"
        }
        if ($LASTEXITCODE -ne 0) { throw "Copy failed" }
        Gpu "bash ~/$remote/local_llm.sh import ~/$remote/$name" -Tty
    }
    "link" {
        Upload-Scripts
        Write-Host "==> Tunnel key of the GPU server" -ForegroundColor Cyan
        $key = (ssh -p $GpuPort $GpuHost "bash ~/$remote/gpu_tunnel.sh key" | Select-Object -Last 1).Trim()
        if ($key -notlike "ssh-ed25519 *") { throw "No tunnel key came back from $GpuHost (got: $key)" }

        Write-Host "==> CRM server $CrmHost : allowing that key to open the model port only" -ForegroundColor Cyan
        $bind = (ssh $CrmHost "ip -4 -o addr show docker0 | awk '{print `$4}' | cut -d/ -f1").Trim()
        if ($bind -notmatch '^\d+\.\d+\.\d+\.\d+$') { throw "Docker bridge address not found on $CrmHost (got: '$bind')" }
        Crm @"
set -e
grep -qiE '^\s*Include\s+/etc/ssh/sshd_config.d/' /etc/ssh/sshd_config || { echo 'sshd_config has no Include of sshd_config.d - add GatewayPorts clientspecified yourself' >&2; exit 1; }
printf 'GatewayPorts clientspecified\n' > /etc/ssh/sshd_config.d/10-brt360-gpu-tunnel.conf
sshd -t || { rm -f /etc/ssh/sshd_config.d/10-brt360-gpu-tunnel.conf; echo 'sshd config check failed - nothing changed' >&2; exit 1; }
systemctl reload ssh 2>/dev/null || systemctl reload sshd
sshd -T | grep -qi '^gatewayports clientspecified' || echo 'WARNING: GatewayPorts is set elsewhere in sshd_config before the Include - set it to clientspecified there'
mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys
sed -i '/brt360-gpu-tunnel/d' ~/.ssh/authorized_keys
# this key can do one thing: offer the model on the Docker bridge port - no shell, no other forwarding
echo 'restrict,port-forwarding,permitlisten="${bind}:${TunnelPort}",command="/usr/sbin/nologin" $key' >> ~/.ssh/authorized_keys
echo "Key allowed for ${bind}:${TunnelPort}"
"@
        Write-Host "==> GPU server: always-on tunnel to ${CrmHost} (${bind}:${TunnelPort})" -ForegroundColor Cyan
        Gpu "${sudo}bash ~/$remote/gpu_tunnel.sh install $CrmHost $bind $TunnelPort" -Tty
        Start-Sleep -Seconds 3
        Write-Host "==> CRM server: is the GPU model there?" -ForegroundColor Cyan
        Crm ("curl -fsS --max-time 10 http://{0}:{1}/api/tags; echo" -f $bind, $TunnelPort)
        Write-Host "`nNext: .\serve_on_gpu.ps1 -Action use -Environment staging" -ForegroundColor Green
    }
    { $_ -in "use", "local" } {
        foreach ($e in $envs) {
            $compose = "$($dirs[$e])/deploy/compose"
            $line = if ($Action -eq "use") { "LOCAL_LLM_BASE_URL=http://host.docker.internal:$TunnelPort/v1" } else { "" }
            Write-Host "==> $e : $(if ($Action -eq 'use') { 'model on the GPU server' } else { "the CRM server's own model" })" -ForegroundColor Cyan
            Crm @"
set -e
cd $compose
grep -q 'LOCAL_LLM_BASE_URL:-' docker-compose.yml || { echo '$e runs an older compose file - deploy first: .\deploy\deploy_docker.ps1 -Environment $e' >&2; exit 1; }
if [ '$Action' = use ]; then
  curl -fsS --max-time 10 http://`$(ip -4 -o addr show docker0 | awk '{print `$4}' | cut -d/ -f1):$TunnelPort/api/tags >/dev/null || { echo 'The GPU tunnel is not up - run: .\serve_on_gpu.ps1 -Action link (or -Action status)' >&2; exit 1; }
fi
sed -i '/^LOCAL_LLM_BASE_URL=/d' .env
[ -n '$line' ] && echo '$line' >> .env
docker compose up -d
docker compose exec -T ai-gateway python -c "from app.config import get_settings as g; import httpx; u=g().local_llm_base_url; r=httpx.get(u.rstrip('/')+'/models', timeout=10); print('  ai-gateway ->', u, '->', r.status_code, [m['id'] for m in r.json().get('data', [])])"
"@
        }
        if ($Action -eq "use") { Write-Host "`nIn the app: Admin -> AI Settings -> Our own model -> Test. Back to the CRM server's model any time: -Action local" -ForegroundColor Green }
    }
    "status" {
        Write-Host "==> GPU server $GpuHost" -ForegroundColor Cyan
        try { Gpu "bash ~/$remote/gpu_tunnel.sh status; ollama list 2>/dev/null || true" } catch { Write-Host "  $($_.Exception.Message)" -ForegroundColor Yellow }
        Write-Host "==> CRM server $CrmHost" -ForegroundColor Cyan
        Crm @"
b=`$(ip -4 -o addr show docker0 | awk '{print `$4}' | cut -d/ -f1)
curl -fsS --max-time 5 http://`$b:$TunnelPort/api/tags >/dev/null && echo "  GPU tunnel: UP (`$b:$TunnelPort)" || echo "  GPU tunnel: DOWN"
for d in /opt/brt360 /opt/brt360-staging; do
  [ -f `$d/deploy/compose/.env ] || continue
  u=`$(grep -E '^LOCAL_LLM_BASE_URL=' `$d/deploy/compose/.env | cut -d= -f2-)
  [ -n "`$u" ] || u='the CRM server model (host.docker.internal:11434)'
  echo "  `$d: `$u"
done
"@
    }
    "bench" {
        Write-Host "==> On the GPU server" -ForegroundColor Cyan
        Gpu "bash ~/$remote/local_llm.sh bench"
        Write-Host "==> From the CRM server, through the tunnel" -ForegroundColor Cyan
        Crm @"
b=`$(ip -4 -o addr show docker0 | awk '{print `$4}' | cut -d/ -f1)
for i in 1 2; do
  t0=`$(date +%s%N)
  curl -fsS --max-time 120 http://`$b:$TunnelPort/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"brt360-telecom","temperature":0,"messages":[{"role":"user","content":"Classify: Acme internet down since morning. One word."}]}' >/dev/null || { echo '  no answer'; exit 1; }
  echo "  run `$i: `$(( (`$(date +%s%N) - t0) / 1000000 )) ms"
done
"@
    }
}
