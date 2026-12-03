<#
BRT 360 - fine-tune the telecom CRM model on a GPU server, driven from this PC.

  .\train_on_gpu.ps1 -GpuHost brt_ai@192.168.1.233 -Action setup     # once: driver check, Python, Unsloth (asks the sudo password)
  .\train_on_gpu.ps1 -GpuHost brt_ai@192.168.1.233 -Action train -PauseServing   # uploads the data, trains in the background
  .\train_on_gpu.ps1 -GpuHost brt_ai@192.168.1.233 -Action status    # progress; re-run until FINISHED
  .\train_on_gpu.ps1 -GpuHost brt_ai@192.168.1.233 -Action deliver   # into this GPU's model server, then a test: new vs previous
  .\train_on_gpu.ps1 -GpuHost brt_ai@192.168.1.233 -Action resume    # serving back on WITHOUT a new model (training failed / cancelled)

The GPU that serves the live model (serve_on_gpu.ps1) is shared: training needs ~12 GB of FREE GPU memory, which it
doesn't have while that model is loaded. -PauseServing stops the model server (Ollama) on the GPU for the training -
the CRM's command bar answers with its built-in rules meanwhile - and deliver (or resume) starts it again.

Options: -Port for a non-22 SSH port; -Extra "--preset smart" for the 7B base (needs ~18 GB free);
-To crm delivers to the CRM server's /tmp instead (when the model is served there, not on this GPU).
#>
param(
    [Parameter(Mandatory = $true)][string]$GpuHost,
    [ValidateSet("setup", "train", "status", "export", "deliver", "resume")][string]$Action = "status",
    [string]$Data = "$env:USERPROFILE\Downloads\brt360_training_data.jsonl",
    [string]$CrmHost = "root@187.127.132.149",
    [string]$Base = "unsloth/Qwen2.5-3B-Instruct",
    [int]$Port = 22,
    # more finetune.py options, e.g. -Extra "--preset smart" (the 7B base, 3 epochs - better reasoning)
    [string]$Extra = "",
    # stop the GPU's model server (Ollama) while training, so the training has the GPU's memory
    [switch]$PauseServing,
    # where deliver puts the model: "gpu" = this GPU's model server (the one staging uses), "crm" = the CRM server's /tmp
    [ValidateSet("gpu", "crm")][string]$To = "gpu",
    # where training works on the GPU server (Python, base model, output: ~35 GB) - a folder on a bigger disk when
    # the home disk is small; default ~/brt360-train. Use the same -WorkDir for every action.
    [string]$WorkDir = "",
    # the private key the GPU server accepts (the one whose .pub you gave the provider), e.g. $env:USERPROFILE\.ssh\id_ed25519
    [string]$Key = ""
)
$ErrorActionPreference = "Stop"
# The key's passphrase is typed once, not at every step (as in serve_on_gpu.ps1): Windows' ssh-agent when its service
# runs, otherwise Git's ssh-agent (no admin rights needed) - shared with serve_on_gpu.ps1 through the same file.
$winSsh = Join-Path $env:SystemRoot "System32\OpenSSH"
$winAgentUp = (Get-Service ssh-agent -ErrorAction SilentlyContinue).Status -eq "Running"
$gitSsh = Get-Command ssh -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike "$env:SystemRoot*" } | Select-Object -First 1
if (-not $gitSsh) {
    $git = Get-Command git -ErrorAction SilentlyContinue | Select-Object -First 1
    $roots = @()
    if ($git) { $roots += (Split-Path (Split-Path $git.Source)) }
    $roots += "$env:ProgramFiles\Git", "D:\Program Files\Git", "$env:LOCALAPPDATA\Programs\Git"
    foreach ($r in $roots) { if (Test-Path "$r\usr\bin\ssh.exe") { $gitSsh = Get-Command "$r\usr\bin\ssh.exe"; break } }
}
function Native-Quiet([string]$exe, [string]$arguments) { cmd /c "`"$exe`" $arguments >nul 2>&1"; return $LASTEXITCODE }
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
if ($Key) {
    if (-not (Test-Path $Key)) { throw "Key file not found: $Key" }
    # every ssh / scp below offers this key - an alias wins over a function of the same name, so the aliases go first
    $sshExe = (Get-Command ssh).Definition; $scpExe = (Get-Command scp).Definition
    foreach ($a in "ssh", "scp") { if (Test-Path "Alias:\$a") { Remove-Item "Alias:\$a" -Force } }
    if ($sshExe -notmatch '\.exe$') { $sshExe = (Get-Command ssh.exe -CommandType Application | Select-Object -First 1).Source }
    if ($scpExe -notmatch '\.exe$') { $scpExe = (Get-Command scp.exe -CommandType Application | Select-Object -First 1).Source }
    function ssh { & $sshExe -i $Key -o IdentitiesOnly=yes @args }
    function scp { & $scpExe -i $Key -o IdentitiesOnly=yes @args }
}
$remote = "brt360-train"   # the scripts and the uploaded data, relative to the GPU server's home directory
$serve = "brt360-serve"    # where serve_on_gpu.ps1 keeps local_llm.sh on the GPU server
if ($WorkDir -and $WorkDir -notmatch '^/[\w./-]+$') { throw "-WorkDir must be an absolute Linux path, e.g. /data/brt360-train" }
$workEnv = if ($WorkDir) { "WORK=$WorkDir " } else { "" }      # gpu_train.sh's working folder
$outDir = if ($WorkDir) { "$WorkDir/out" } else { "~/$remote/out" }

function Invoke-Gpu([string]$cmd, [switch]$Tty) {
    # -t lets sudo ask for the password on servers where the login user is not root
    if ($Tty) { ssh -t -p $Port -o ServerAliveInterval=30 $GpuHost $cmd }
    else { ssh -p $Port -o ServerAliveInterval=30 $GpuHost $cmd }
    if ($LASTEXITCODE -ne 0) { throw "Command failed on $GpuHost (exit $LASTEXITCODE): $cmd" }
}

switch ($Action) {
    "setup" {
        Invoke-Gpu "mkdir -p ~/$remote"
        scp -P $Port "$here\gpu_train.sh" "$here\finetune.py" "$here\evaluate.py" "${GpuHost}:~/$remote/"
        if ($WorkDir) { Invoke-Gpu "mkdir -p $WorkDir || sudo install -d -o `$(id -u) -g `$(id -g) $WorkDir" -Tty }
        Invoke-Gpu "sed -i 's/\r$//' ~/$remote/gpu_train.sh && ${workEnv}bash ~/$remote/gpu_train.sh setup" -Tty
    }
    "train" {
        if (-not (Test-Path $Data)) { throw "Training data not found: $Data (Admin -> AI Settings -> Download training data)" }
        scp -P $Port "$here\gpu_train.sh" "$here\finetune.py" "$here\evaluate.py" "${GpuHost}:~/$remote/"
        if ($LASTEXITCODE -ne 0) { throw "Upload to $GpuHost failed" }
        # always the same safe name on the server - a browser's "brt360_training_data (2).jsonl" breaks the remote command
        $name = "brt360_training_data.jsonl"
        scp -P $Port $Data "${GpuHost}:~/$remote/$name"
        if ($LASTEXITCODE -ne 0) { throw "Upload of $Data failed" }
        if ($PauseServing) {
            # on a server with several cards, one may already have the memory free - then serving stays on
            $need = if ("$Extra $Base" -match "smart|7B|7b") { 18000 } else { 12000 }
            $freeOut = ssh -p $Port $GpuHost "nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | sort -n | tail -n 1"
            $free = 0; [int]::TryParse((($freeOut | Out-String) -replace '\D', ''), [ref]$free) | Out-Null
            if ($free -ge $need) {
                Write-Host "A GPU has $free MiB free - enough to train without pausing the model server. Serving stays on." -ForegroundColor Green
                $PauseServing = $false
            }
        }
        if ($PauseServing) {
            Write-Host "Pausing the model server on the GPU (Ollama) for the training - the CRM answers with its rules meanwhile." -ForegroundColor Yellow
            Invoke-Gpu "if systemctl list-unit-files ollama.service >/dev/null 2>&1; then sudo systemctl stop ollama && echo 'Ollama paused'; else echo 'No Ollama service here - nothing to pause'; fi" -Tty
        }
        # --base only when chosen here, so finetune.py's own default (or --preset smart) applies otherwise
        $baseArg = if ($PSBoundParameters.ContainsKey("Base")) { "--base $Base" } else { "" }
        try {
            Invoke-Gpu "sed -i 's/\r$//' ~/$remote/gpu_train.sh && ${workEnv}bash ~/$remote/gpu_train.sh train ~/$remote/$name $baseArg $Extra"
        } catch {
            if ($PauseServing) {
                Write-Host "Training didn't start - putting the model server back on." -ForegroundColor Yellow
                Invoke-Gpu "sudo systemctl start ollama" -Tty
            }
            throw
        }
        if ($PauseServing) {
            Write-Host "`nThe model server stays paused until you run -Action deliver (new model) or -Action resume (keep the old one)." -ForegroundColor Yellow
        }
    }
    "status" {
        Invoke-Gpu "${workEnv}bash ~/$remote/gpu_train.sh status"
    }
    "export" {
        # the saved adapter straight to GGUF - stops a run that is still testing (its adapter is already saved)
        scp -P $Port "$here\gpu_train.sh" "$here\finetune.py" "${GpuHost}:~/$remote/"
        if ($LASTEXITCODE -ne 0) { throw "Upload to $GpuHost failed" }
        Invoke-Gpu "sed -i 's/\r$//' ~/$remote/gpu_train.sh && ${workEnv}bash ~/$remote/gpu_train.sh export"
    }
    "resume" {
        Invoke-Gpu "sudo systemctl start ollama && echo 'Model server running again - the CRM uses the model it had before.'" -Tty
    }
    "deliver" {
        Invoke-Gpu "test -f $outDir/DONE || (echo 'Training not finished yet - see -Action status' >&2; exit 1)"
        if ($To -eq "gpu") {
            # the model is already on this GPU server - import it into its own model server; the current one is kept
            # as brt360-telecom-previous, then both are tested on the held-back examples
            scp -P $Port "$here\evaluate.py" "${GpuHost}:~/$remote/"
            Invoke-Gpu "test -f ~/$serve/local_llm.sh || { echo 'local_llm.sh not on the GPU server - run serve_on_gpu.ps1 -Action setup first, or use -To crm' >&2; exit 1; }"
            Invoke-Gpu "sudo systemctl start ollama; bash ~/$serve/local_llm.sh import $outDir/brt360-telecom.gguf" -Tty
            Write-Host "`n==> The NEW model on the held-back examples" -ForegroundColor Cyan
            Invoke-Gpu "python3 ~/$remote/evaluate.py --data $outDir/brt360-telecom-holdout.jsonl"
            Write-Host "`n==> The PREVIOUS model on the same examples" -ForegroundColor Cyan
            Invoke-Gpu "python3 ~/$remote/evaluate.py --data $outDir/brt360-telecom-holdout.jsonl --model brt360-telecom-previous"
            Write-Host @"

The new model is live for every environment that uses this GPU (staging). Compare the two scores above.
Worse than before? Roll back on the GPU server:
  ssh $GpuHost "ollama cp brt360-telecom-previous brt360-telecom"
"@ -ForegroundColor Green
            return
        }
        if ($WorkDir) { throw "-To crm works with the default work folder only - deliver with -To gpu, or copy $outDir/brt360-telecom.gguf yourself" }
        Write-Host "Copying the model (~2 GB) $GpuHost -> ${CrmHost}:/tmp/ ..." -ForegroundColor Cyan
        foreach ($f in "brt360-telecom.gguf", "brt360-telecom-holdout.jsonl") {
            # -3: route through this PC, so the two servers need no SSH keys for each other.
            # In scp:// URLs the path after "host:port/" is relative to the login's home directory.
            scp -3 "scp://${GpuHost}:$Port/$remote/out/$f" "${CrmHost}:/tmp/$f"
            if ($LASTEXITCODE -ne 0) { throw "Copy of $f failed" }
        }
        Write-Host @"

Delivered to ${CrmHost}:/tmp/. Now on the CRM server:
  bash /opt/brt360/deploy/local_llm.sh import /tmp/brt360-telecom.gguf
  python3 /opt/brt360/deploy/llm/evaluate.py --data /tmp/brt360-telecom-holdout.jsonl
  python3 /opt/brt360/deploy/llm/evaluate.py --data /tmp/brt360-telecom-holdout.jsonl --model brt360-telecom-previous
Worse than before? Roll back: ollama cp brt360-telecom-previous brt360-telecom
"@ -ForegroundColor Green
    }
}
