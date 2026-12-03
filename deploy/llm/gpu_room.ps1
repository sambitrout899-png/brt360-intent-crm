<#
BRT 360 - make room on the GPU server for training, and put everything back afterwards. Driven from this PC.

  .\gpu_room.ps1 -Action inventory
      What uses the GPUs (and which service runs it), the Ollama models, the disk, the biggest folders. Changes nothing.

  .\gpu_room.ps1 -Action offload -Services ollama,<other.service> -Folders "~/.cache/huggingface"
      1. stops the services you name (GPU memory freed),
      2. copies each folder you name to this PC (-BackupTo, default D:\BRT360-gpu-backup) and checks the copy byte for
         byte against the server (SHA-256 of the same tar stream on both sides),
      3. only then removes the folder from the server,
      4. writes what it did to manifest.json in the backup folder - restore reads it.
      Nothing is removed if a copy doesn't check out; services stopped by a failed offload are started again.

  .\gpu_room.ps1 -Action restore [-CleanTraining]
      folders copied back and checked again, then the services it stopped started again. -CleanTraining first removes
      the training's own folder (~/brt360-train) when the disk needs the room - deliver the trained model first.
      The copies on this PC are kept until you delete them.

  .\gpu_room.ps1 -Action status      what is offloaded, the server's disk and the services' state

Only folders in the login's home are moved (no sudo, owner and permissions stay the user's). Options: -GpuHost
(default brt_ai@192.168.1.233), -Port, -Key, -BackupTo.
#>
param(
    [ValidateSet("inventory", "offload", "restore", "status")][string]$Action = "inventory",
    [string]$GpuHost = "brt_ai@192.168.1.233",
    [int]$Port = 22,
    [string]$Key = "",
    [string[]]$Services = @(),
    [string[]]$Folders = @(),
    [string]$BackupTo = "D:\BRT360-gpu-backup",
    [switch]$CleanTraining
)
$ErrorActionPreference = "Stop"
$OutputEncoding = New-Object System.Text.UTF8Encoding $false

# ---- ssh: the key's passphrase once (Windows' ssh-agent, else Git's - shared with serve_on_gpu.ps1 / train_on_gpu.ps1)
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
$sshExe = $null
if ($winAgentUp -and (Test-Path "$winSsh\ssh.exe")) {
    $sshExe = "$winSsh\ssh.exe"
} elseif ($gitSsh) {
    $bin = Split-Path $gitSsh.Source
    $sshExe = "$bin\ssh.exe"
    $agentFile = Join-Path $env:LOCALAPPDATA "brt360-ssh-agent.txt"
    if (Test-Path $agentFile) {
        foreach ($l in Get-Content $agentFile) { if ($l -match '^(SSH_AUTH_SOCK|SSH_AGENT_PID)=(.+)$') { Set-Item "env:$($Matches[1])" $Matches[2] } }
    }
    if ((Native-Quiet "$bin\ssh-add.exe" "-l") -eq 2) {
        $out = (& "$bin\ssh-agent.exe" -s) -join "`n"
        $sock = [regex]::Match($out, 'SSH_AUTH_SOCK=([^;]+);').Groups[1].Value
        $agentPid = [regex]::Match($out, 'SSH_AGENT_PID=(\d+);').Groups[1].Value
        if (-not $sock) { throw "Could not start ssh-agent: $out" }
        $env:SSH_AUTH_SOCK = $sock; $env:SSH_AGENT_PID = $agentPid
        Set-Content -Path $agentFile -Encoding ascii -Value "SSH_AUTH_SOCK=$sock", "SSH_AGENT_PID=$agentPid"
    }
    if ((Native-Quiet "$bin\ssh-add.exe" "-l") -eq 1) {
        Write-Host "Loading your SSH key - type its passphrase once (kept until you sign out or restart)" -ForegroundColor Cyan
        & "$bin\ssh-add.exe" $(if ($Key) { $Key })
    }
} else {
    $sshExe = (Get-Command ssh.exe -CommandType Application | Select-Object -First 1).Source
}
$sshOpts = @("-p", "$Port", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=30")
if ($Key) { $sshOpts += @("-i", $Key) }

function Remote([string]$script, [switch]$Tty) {
    # the script goes in on stdin (LF endings), so quoting survives PowerShell; -t when sudo must ask the password
    if ($Tty) { & $sshExe -t @sshOpts $GpuHost ($script -replace "`r`n", "`n") }
    else { ($script -replace "`r`n", "`n") | & $sshExe @sshOpts $GpuHost "LC_ALL=C tr -d '\r\357\273\277' | bash -s" }
    if ($LASTEXITCODE -ne 0) { throw "Failed on $GpuHost (exit $LASTEXITCODE)" }
}
function RemoteOut([string]$script) {
    $out = ($script -replace "`r`n", "`n") | & $sshExe @sshOpts $GpuHost "LC_ALL=C tr -d '\r\357\273\277' | bash -s"
    if ($LASTEXITCODE -ne 0) { throw "Failed on $GpuHost (exit $LASTEXITCODE)" }
    return (($out | Out-String).Trim())
}
# binary streams go through cmd.exe redirection - PowerShell 5.1's own pipes would re-encode the bytes
$sshArgLine = (($sshOpts | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }) -join " ")
function Stream-Down([string]$remoteCmd, [string]$file) {
    cmd /c "`"$sshExe`" $sshArgLine $GpuHost `"$remoteCmd`" > `"$file`""
    if ($LASTEXITCODE -ne 0) { throw "Copy from $GpuHost failed (exit $LASTEXITCODE)" }
}
function Stream-Up([string]$file, [string]$remoteCmd) {
    cmd /c "`"$sshExe`" $sshArgLine $GpuHost `"$remoteCmd`" < `"$file`""
    if ($LASTEXITCODE -ne 0) { throw "Copy to $GpuHost failed (exit $LASTEXITCODE)" }
}

$manifestPath = Join-Path $BackupTo "manifest.json"
function Read-Manifest { if (Test-Path $manifestPath) { Get-Content $manifestPath -Raw | ConvertFrom-Json } else { $null } }
function Write-Manifest($m) { $m | ConvertTo-Json -Depth 6 | Set-Content -Path $manifestPath -Encoding utf8 }
function Safe-Name([string]$p) { ($p -replace '^~/', 'home_' -replace '[^\w.-]+', '_').Trim('_') }

switch ($Action) {
    "inventory" {
        Remote @'
echo "== GPUs (index, name, used, total)"
nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv,noheader
echo
echo "== What uses them"
declare -A IDX; while IFS=', ' read -r i u; do IDX[$u]=$i; done < <(nvidia-smi --query-gpu=index,uuid --format=csv,noheader)
nvidia-smi --query-compute-apps=gpu_uuid,pid,process_name,used_memory --format=csv,noheader | while IFS=',' read -r uuid pid name mem; do
  uuid="${uuid// /}"; pid="${pid// /}"
  unit="$(grep -ao '[^/]*\.service' "/proc/$pid/cgroup" 2>/dev/null | tail -n 1)"
  cont="$(grep -aoE 'docker[-/][0-9a-f]{12}' "/proc/$pid/cgroup" 2>/dev/null | tail -n 1)"
  echo "  GPU ${IDX[$uuid]:-?}: pid $pid ${name## } -${mem} - service: ${unit:-none}${cont:+ (container $cont)}"
done
echo
echo "== Ollama"
echo "  service: $(systemctl is-active ollama 2>/dev/null || echo not installed)"
OLLAMA_HOST=127.0.0.1:11434 ollama list 2>/dev/null | sed 's/^/  /' || true
echo
echo "== Disk"
df -h / | sed 's/^/  /'
echo
echo "== Biggest folders in $HOME (only these can be offloaded - no sudo)"
du -xsh "$HOME"/.[!.]* "$HOME"/* 2>/dev/null | sort -rh | head -n 15 | sed 's/^/  /'
echo
echo "== Hugging Face cache - what is in it"
ls -1 "$HOME/.cache/huggingface/hub" 2>/dev/null | sed 's/^/  /' | head -n 30 || echo "  (none)"
echo
echo "== Docker (if any)"
docker ps --format '  {{.Names}}  {{.Image}}  {{.Status}}' 2>/dev/null || echo "  (no access or not installed)"
'@
        Write-Host "`nNext (example - name only what you want moved):" -ForegroundColor Green
        Write-Host '  .\gpu_room.ps1 -Action offload -Services ollama -Folders "~/.cache/huggingface"' -ForegroundColor Green
    }

    "offload" {
        if (-not $Services -and -not $Folders) { throw "Name what to offload: -Services ollama,<x>.service and/or -Folders ""~/.cache/huggingface""" }
        $m = Read-Manifest
        if ($m -and ($m.folders | Where-Object { $_.state -eq "offloaded" })) {
            throw "Something is already offloaded ($manifestPath) - run -Action restore first, so no backup is overwritten"
        }
        New-Item -ItemType Directory -Force -Path $BackupTo | Out-Null
        $m = [ordered]@{ host = $GpuHost; port = $Port; started = (Get-Date).ToString("s"); services = @(); folders = @() }
        Write-Manifest $m
        # folders: resolved on the server, in the login's home only
        $plan = @()
        foreach ($f in $Folders) {
            $abs = RemoteOut "p='$f'; p=`"`${p/#\~/`$HOME}`"; readlink -m -- `"`$p`""
            $homeDir = RemoteOut 'echo "$HOME"'
            if (-not $abs.StartsWith("$homeDir/") -or $abs -eq $homeDir) { throw "$f -> $abs is not inside $homeDir - only folders in the login's home are moved" }
            $exists = RemoteOut "test -d '$abs' && echo yes || echo no"
            if ($exists -ne "yes") { throw "$abs is not a folder on the server" }
            $size = [int64](RemoteOut "du -sb '$abs' | cut -f1")
            # an object (not a hashtable): Measure-Object reads properties
            $plan += [pscustomobject]@{ path = $abs; parent = $abs.Substring(0, $abs.LastIndexOf('/')); name = $abs.Substring($abs.LastIndexOf('/') + 1); bytes = $size }
        }
        $needGB = [math]::Ceiling((($plan | Measure-Object -Property bytes -Sum).Sum) / 1GB) + 2
        $driveFree = [math]::Floor((Get-PSDrive ((Resolve-Path $BackupTo).Drive.Name)).Free / 1GB)
        if ($plan -and $driveFree -lt $needGB) { throw "$BackupTo has $driveFree GB free - the copies need about $needGB GB" }

        # 1. services stopped (their GPU memory freed, and nothing writes to the folders while they are copied)
        foreach ($s in $Services) {
            $unit = if ($s -match '\.service$') { $s } else { "$s.service" }
            $was = RemoteOut "systemctl is-active '$unit' 2>/dev/null || true"
            if ($was -ne "active") { Write-Host "$unit is not running ($was) - left as it is" -ForegroundColor Yellow; continue }
            Write-Host "Stopping $unit" -ForegroundColor Cyan
            Remote "sudo systemctl stop '$unit'" -Tty
            $m.services += [ordered]@{ unit = $unit; was = $was; state = "stopped" }
            Write-Manifest $m
        }
        $finished = $false
        try {
            # 2-3. each folder copied, checked, then removed
            foreach ($p in $plan) {
                $file = Join-Path $BackupTo ((Safe-Name $p.path) + ".tar")
                $tarCmd = "tar --sort=name -C '$($p.parent)' -cf - '$($p.name)'"
                Write-Host "Copying $($p.path) ($([math]::Round($p.bytes / 1GB, 1)) GB) -> $file" -ForegroundColor Cyan
                Stream-Down $tarCmd $file
                Write-Host "Checking the copy (SHA-256 on both sides)..." -ForegroundColor Cyan
                $remoteHash = (RemoteOut "$tarCmd | sha256sum | cut -d' ' -f1").ToUpper()
                $localHash = (Get-FileHash -Algorithm SHA256 $file).Hash.ToUpper()
                if ($remoteHash -ne $localHash) { throw "The copy of $($p.path) does not match the server ($localHash vs $remoteHash) - nothing removed" }
                $entry = [ordered]@{ path = $p.path; parent = $p.parent; name = $p.name; bytes = $p.bytes; file = $file; sha256 = $localHash; state = "copied" }
                $m.folders += $entry
                Write-Manifest $m
                Remote "rm -rf -- '$($p.path)'"
                $entry.state = "offloaded"
                Write-Manifest $m
                Write-Host "  checked and removed from the server" -ForegroundColor Green
            }
            $finished = $true
        } catch {
            Write-Host "Offload stopped: $($_.Exception.Message)" -ForegroundColor Red
            throw
        } finally {
            # an error OR Ctrl+C: the services come back when nothing was removed yet (a removed folder needs them
            # stopped until restore - the manifest says so)
            if (-not $finished -and -not ($m.folders | Where-Object { $_.state -eq "offloaded" })) {
                foreach ($s in $m.services) {
                    if ($s.state -ne "stopped") { continue }
                    Write-Host "Starting $($s.unit) again (nothing was removed)" -ForegroundColor Yellow
                    try { Remote "sudo systemctl start '$($s.unit)'" -Tty; $s.state = "running" } catch { Write-Host "  could not - run: .\gpu_room.ps1 -Action restore" -ForegroundColor Red }
                }
                Write-Manifest $m
            }
        }
        $m.offloaded = (Get-Date).ToString("s")
        Write-Manifest $m
        Remote 'echo; df -h / | sed "s/^/  /"; echo; nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader | sed "s/^/  GPU /"'
        Write-Host "`nDone - manifest: $manifestPath. Train now; afterwards: .\gpu_room.ps1 -Action restore" -ForegroundColor Green
    }

    "restore" {
        $m = Read-Manifest
        if (-not $m) { throw "No manifest at $manifestPath - nothing to restore" }
        $todo = @($m.folders | Where-Object { $_.state -eq "offloaded" })
        if ($todo) {
            $needGB = [math]::Ceiling((($todo | Measure-Object -Property bytes -Sum).Sum) / 1GB) + 2
            $freeGB = [int](RemoteOut "df -BG --output=avail / | tail -n 1 | tr -dc 0-9")
            if ($freeGB -lt $needGB) {
                if (-not $CleanTraining) {
                    throw "The server has $freeGB GB free, the folders need about $needGB GB. Deliver the trained model first, then: .\gpu_room.ps1 -Action restore -CleanTraining (removes ~/brt360-train)"
                }
                Write-Host "Removing the training's own folder (~/brt360-train) for room" -ForegroundColor Yellow
                Remote 'pgrep -f finetune.py >/dev/null && { echo "Training is still running - wait for it to finish" >&2; exit 1; }; rm -rf -- "$HOME/brt360-train"'
                $freeGB = [int](RemoteOut "df -BG --output=avail / | tail -n 1 | tr -dc 0-9")
                if ($freeGB -lt $needGB) { throw "Still only $freeGB GB free (need $needGB) - free space on the server, then run restore again" }
            }
        }
        foreach ($f in $todo) {
            if (-not (Test-Path $f.file)) { throw "Backup file missing: $($f.file)" }
            $there = RemoteOut "test -e '$($f.path)' && echo yes || echo no"
            if ($there -eq "yes") {
                $aside = "$($f.path).during-training-$(Get-Date -Format yyyyMMddHHmm)"
                Write-Host "$($f.path) exists again (made during training) - moved aside to $aside" -ForegroundColor Yellow
                Remote "mv -- '$($f.path)' '$aside'"
            }
            Write-Host "Copying back $($f.path) ($([math]::Round($f.bytes / 1GB, 1)) GB)" -ForegroundColor Cyan
            Stream-Up $f.file "mkdir -p '$($f.parent)' && tar -C '$($f.parent)' -xpf -"
            $check = (RemoteOut "tar --sort=name -C '$($f.parent)' -cf - '$($f.name)' | sha256sum | cut -d' ' -f1").ToUpper()
            if ($check -eq $f.sha256) { Write-Host "  back and identical" -ForegroundColor Green; $f.state = "restored" }
            else { Write-Host "  back, but its checksum differs from the copy - check it (the copy on this PC is kept)" -ForegroundColor Yellow; $f.state = "restored-check" }
            Write-Manifest $m
        }
        foreach ($s in @($m.services | Where-Object { $_.state -eq "stopped" })) {
            Write-Host "Starting $($s.unit)" -ForegroundColor Cyan
            Remote "sudo systemctl start '$($s.unit)'" -Tty
            $now = RemoteOut "systemctl is-active '$($s.unit)' || true"
            $s.state = if ($now -eq "active") { "running" } else { "start-failed" }
            if ($now -ne "active") { Write-Host "  $($s.unit) did not come up ($now) - see: sudo journalctl -u $($s.unit) -n 50" -ForegroundColor Red }
            Write-Manifest $m
        }
        # read back from JSON the manifest is an object - a new field is added, not set
        $m | Add-Member -NotePropertyName restored -NotePropertyValue (Get-Date).ToString("s") -Force
        Write-Manifest $m
        Remote 'echo; df -h / | sed "s/^/  /"; echo; nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader | sed "s/^/  GPU /"; echo; OLLAMA_HOST=127.0.0.1:11434 ollama list 2>/dev/null | sed "s/^/  /" || true'
        Write-Host "`nRestored. Check the programs work; then the copies in $BackupTo can be deleted." -ForegroundColor Green
    }

    "status" {
        $m = Read-Manifest
        if ($m) {
            Write-Host "Manifest $manifestPath :" -ForegroundColor Cyan
            foreach ($s in $m.services) { Write-Host "  service $($s.unit): $($s.state)" }
            foreach ($f in $m.folders) { Write-Host "  folder $($f.path) ($([math]::Round($f.bytes / 1GB, 1)) GB): $($f.state) - $($f.file)" }
        } else { Write-Host "Nothing offloaded (no manifest at $manifestPath)" }
        Remote 'echo; df -h / | sed "s/^/  /"; nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader | sed "s/^/  GPU /"'
    }
}
