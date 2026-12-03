#!/usr/bin/env bash
# BRT 360 - train the telecom CRM model on a rented NVIDIA GPU server (Hostinger, RunPod, E2E, ...).
# Runs on the GPU server, NOT on the CRM server. Normally driven from your PC by train_on_gpu.ps1.
#
#   bash gpu_train.sh setup                         # check GPU/driver, install Python + Unsloth (once, ~10 min)
#   bash gpu_train.sh train data.jsonl [finetune.py options]   # starts in the background, survives SSH disconnects
#   bash gpu_train.sh status                        # progress (log tail, GPU use)
#
# Output in ~/brt360-train/out/: brt360-telecom.gguf + brt360-telecom-holdout.jsonl
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="${WORK:-$HOME/brt360-train}"
VENV="$WORK/.venv"
OUT="$WORK/out"
LOG="$WORK/train.log"
# the base model downloads into the training's own folder, not the server's shared Hugging Face cache - other
# programs' cache stays as it is, and removing ~/brt360-train afterwards (gpu_room.ps1 restore -CleanTraining)
# removes everything training added. Set HF_HOME to put it elsewhere.
export HF_HOME="${HF_HOME:-$WORK/hf}"
SUDO=""; [[ $EUID -ne 0 ]] && SUDO="sudo"

step() { printf '\n\033[36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }

check_gpu() {
  if ! command -v nvidia-smi >/dev/null || ! nvidia-smi >/dev/null 2>&1; then
    lspci 2>/dev/null | grep -qi nvidia || die "No NVIDIA GPU on this server. Training needs one (16 GB+ VRAM: T4, L4, A10, RTX 4090, A100...)."
    die "NVIDIA GPU found but no working driver. Install it and reboot, then run setup again:
       $SUDO apt-get update && $SUDO apt-get install -y ubuntu-drivers-common && $SUDO ubuntu-drivers autoinstall && $SUDO reboot"
  fi
  nvidia-smi --query-gpu=index,name,memory.total,memory.used,driver_version --format=csv,noheader | sed 's/^/GPU /'
  # the largest card (read whole - "| head -1" cuts the pipe early, a SIGPIPE that pipefail turns into exit 141)
  local vram; vram="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | sort -n | tail -n 1 | tr -dc 0-9)"
  (( vram >= 15000 )) || die "GPU has ${vram} MiB; at least 16 GB is needed for the 3B model at 8k context."
}

# The card with the most free memory - on a server with several GPUs, training goes to the one not busy serving.
best_gpu() {
  nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits | tr -d ' ' | sort -t, -k2 -n | tail -n 1
}

cmd_setup() {
  step "Checking the GPU"
  check_gpu
  step "System packages (Python, compiler for the GGUF export)"
  # only what is missing - a server that already has them needs no package update at all
  local wanted=(python3 python3-venv python3-dev python3-pip build-essential cmake git curl libcurl4-openssl-dev) missing=()
  for p in "${wanted[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
  # python3-venv is versioned on newer Ubuntu (python3.12-venv): ensurepip working is what counts
  if [[ " ${missing[*]} " == *" python3-venv "* ]] && python3 -c "import ensurepip, venv" >/dev/null 2>&1; then
    missing=("${missing[@]/python3-venv}")
  fi
  missing=($(printf '%s\n' "${missing[@]}" | grep -v '^$' || true))
  if (( ${#missing[@]} == 0 )); then
    echo "All present."
  else
    echo "Installing: ${missing[*]}"
    # A shared server often lists other software sources (PPAs, vendor repos); one of them failing its update - an
    # expired key, a renamed PPA - must not stop this: the package lists already on the server are used instead.
    $SUDO apt-get update -qq || echo "WARNING: some package sources on this server failed to update (not ours) - using the lists it already has."
    $SUDO DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}" >/dev/null \
      || die "Installing ${missing[*]} failed. Fix the server's package sources (sudo apt-get update shows which one fails) or install them by hand, then run setup again."
  fi
  # Loading the model and the GGUF export (merge to 16-bit, then convert) peak above 8 GB of system RAM;
  # small-RAM GPU instances get a swap file instead of being killed halfway through.
  local ram_gb; ram_gb="$(awk '/MemTotal/ {print int($2/1048576)}' /proc/meminfo)"
  # Containers (most hourly GPU instances) may not allow swap - then carry on: the LoRA adapter is saved
  # before the export, so a memory failure there loses no training.
  if (( ram_gb < 30 )) && ! grep -q /swapfile-brt360 /proc/swaps 2>/dev/null; then
    step "Only ${ram_gb} GB RAM - trying to add a 24 GB swap file for the export"
    if $SUDO fallocate -l 24G /swapfile-brt360 && $SUDO chmod 600 /swapfile-brt360 \
       && $SUDO mkswap /swapfile-brt360 >/dev/null && $SUDO swapon /swapfile-brt360 2>/dev/null; then
      echo "Swap added."
    else
      $SUDO rm -f /swapfile-brt360
      echo "Swap is not allowed on this server (container) - continuing without it."
    fi
  fi
  step "Python environment + Unsloth in $VENV (5-10 min)"
  mkdir -p "$WORK" "$OUT"
  # PyTorch + Unsloth ~10 GB, the base model ~6 GB, the export ~15 GB - checked first, so a full disk says so up front
  # instead of failing halfway ("No space left on device")
  local free_gb; free_gb="$(df -BG --output=avail "$WORK" | tail -n 1 | tr -dc 0-9)"
  if (( free_gb < ${NEED_DISK_GB:-35} )); then
    echo "Disk where $WORK is: $(df -h --output=size,used,avail,target "$WORK" | tail -n 1)"
    echo "Largest here (training's own leftovers can go - setup rebuilds them):"
    du -sh "$VENV" "$HOME/.cache/pip" "$OUT" 2>/dev/null | sort -rh | sed 's/^/  /' || true
    die "Only ${free_gb} GB free where training works - it needs about 35 GB. Free space, or put the training on a bigger disk:
       .\\train_on_gpu.ps1 ... -Action setup -WorkDir /data/brt360-train     (any folder on a disk with 35 GB+ free)"
  fi
  [[ -d "$VENV" ]] || python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q --upgrade pip wheel
  # PyTorch built for the CUDA this server's DRIVER supports - the newest PyTorch on PyPI needs a newer driver than
  # many servers have ("The NVIDIA driver on your system is too old"); updating a shared server's driver means a
  # reboot, so the matching build is installed instead and pinned while Unsloth installs.
  local cuda index torch_spec constraints
  cuda="$(nvidia-smi | sed -n 's/.*CUDA Version: *\([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' | tail -n 1)"
  case "$cuda" in
    # 12.8 and newer: the cu128 builds - the only ones that run on Blackwell cards (RTX 50xx, RTX PRO 6000, B200)
    12.[89]*|1[3-9].*)  index=cu128; torch_spec="torch>=2.7" ;;
    12.[67]*)           index=cu126; torch_spec="torch>=2.6,<2.9" ;;
    12.[45]*)           index=cu124; torch_spec="torch>=2.4,<2.7" ;;
    12.[0-3]*)          index=cu121; torch_spec="torch>=2.2,<2.6" ;;
    *) die "The NVIDIA driver supports CUDA ${cuda:-?} - training needs 12.1 or newer. Update the driver (then reboot) and run setup again." ;;
  esac
  echo "Driver supports CUDA $cuda -> PyTorch from the $index builds"
  if ! "$VENV/bin/python" -c "import torch, sys; sys.exit(0 if torch.cuda.is_available() and '+$index' in torch.__version__ else 1)" 2>/dev/null; then
    # the wrong build out first (a few GB), and no download cache - each wheel would otherwise sit on disk twice
    "$VENV/bin/pip" uninstall -q -y torch torchvision torchaudio 2>/dev/null || true
    "$VENV/bin/pip" install -q --no-cache-dir "$torch_spec" torchvision --index-url "https://download.pytorch.org/whl/$index"
  fi
  constraints="$WORK/torch-pin.txt"
  "$VENV/bin/pip" freeze | grep -E '^(torch|torchvision)==' > "$constraints"
  echo "Pinned: $(tr '\n' ' ' < "$constraints")"
  PIP_CONSTRAINT="$constraints" "$VENV/bin/pip" install -q --no-cache-dir unsloth \
    || die "Unsloth would not install next to PyTorch $(head -n 1 "$constraints") - updating the NVIDIA driver (then reboot) lets setup use the newest builds."
  "$VENV/bin/python" - <<'EOF'
import torch
assert torch.cuda.is_available(), "PyTorch cannot see the GPU - check the driver (nvidia-smi)"
print(f"PyTorch {torch.__version__} sees {torch.cuda.get_device_name(0)}")
import unsloth  # noqa: F401
print("Unsloth OK")
EOF
  free_gb="$(df -BG --output=avail "$WORK" | tail -n 1 | tr -dc 0-9)"
  (( free_gb >= 20 )) || echo "WARNING: only ${free_gb} GB free disk left - the base model and the export need ~20 GB."
  printf '\n\033[32mReady.\033[0m Next: bash %s train <data.jsonl>\n' "$0"
}

# A shared GPU (one that also serves the live model, or runs other work) may have the memory but not have it FREE.
# Training that starts short of memory dies halfway (CUDA out of memory) - so it doesn't start.
check_free_vram() {
  local need="$1" best free
  best="$(best_gpu)"; GPU_INDEX="${best%%,*}"; free="${best##*,}"
  echo "Free GPU memory: ${free} MiB on GPU ${GPU_INDEX} (this run needs about ${need} MiB)"
  if (( free < need )); then
    echo "Using the GPU now:"
    nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv,noheader | sed 's/^/  /' || true
    die "Not enough free GPU memory to train. If the live model (Ollama) is on this GPU, pause it for the training:
       .\\train_on_gpu.ps1 -GpuHost <login@host> -Action train -PauseServing     (from your PC)
       Other programs listed above must be stopped by you - or train on a GPU of its own."
  fi
}

cmd_train() {
  local data="${1:-}"; shift || true
  [[ -f "$data" ]] || die "usage: $0 train <brt360_training_data.jsonl> [finetune.py options]"
  [[ -x "$VENV/bin/python" ]] || die "Run setup first: bash $0 setup"
  pgrep -f "finetune.py" >/dev/null && die "A training run is already going - see: bash $0 status"
  check_gpu
  # 3B base: ~12 GB; the 7B "smart" preset or a 7B base: ~18 GB
  local need=12000
  [[ " $* " == *"smart"* || " $* " == *"7B"* || " $* " == *"7b"* ]] && need=18000
  check_free_vram "${NEED_MIB:-$need}"
  data="$(readlink -f "$data")"
  mkdir -p "$OUT"; rm -f "$OUT"/DONE "$OUT"/FAILED
  [[ "$SCRIPT_DIR/finetune.py" -ef "$WORK/finetune.py" ]] || cp "$SCRIPT_DIR/finetune.py" "$WORK/finetune.py"
  step "Training started in the background on GPU ${GPU_INDEX} - safe to close SSH. Log: $LOG"
  # only the chosen card is visible to the training - the other one keeps serving
  # shellcheck disable=SC2016
  CUDA_VISIBLE_DEVICES="$GPU_INDEX" nohup bash -c 'cd "$1" && shift && "$@" && touch DONE || touch FAILED' _ "$OUT" \
    "$VENV/bin/python" "$WORK/finetune.py" --data "$data" --out brt360-telecom "$@" >"$LOG" 2>&1 &
  echo "Expected: 15-30 min on an L4/A10/4090, ~45 min on a T4, then ~10 min export."
  echo "Watch: bash $0 status"
}

# Export the adapter a run already saved, without training (or testing) again - after a run was stopped during its
# test or its export. A run still going is stopped first.
cmd_export() {
  [[ -x "$VENV/bin/python" ]] || die "Run setup first: bash $0 setup"
  [[ -f "$OUT/brt360-telecom-lora/adapter_config.json" ]] || die "No saved adapter in $OUT/brt360-telecom-lora - train first"
  if pgrep -f "finetune.py" >/dev/null; then
    step "Stopping the run that is still going (its adapter is saved)"
    pkill -f "finetune.py" || true
    sleep 5
  fi
  rm -f "$OUT"/DONE "$OUT"/FAILED
  [[ "$SCRIPT_DIR/finetune.py" -ef "$WORK/finetune.py" ]] || cp "$SCRIPT_DIR/finetune.py" "$WORK/finetune.py"
  step "Export started in the background (CPU-heavy - 15-30 min on 2 cores). Log: $LOG"
  echo "--- export only ---" >> "$LOG"
  # shellcheck disable=SC2016
  nohup bash -c 'cd "$1" && shift && "$@" && touch DONE || touch FAILED' _ "$OUT" \
    "$VENV/bin/python" "$WORK/finetune.py" --export-only --out brt360-telecom "$@" >>"$LOG" 2>&1 &
  echo "Watch: bash $0 status"
}

cmd_status() {
  if [[ -f "$OUT/DONE" ]]; then
    printf '\033[32mFINISHED\033[0m\n'; grep -E "Intent accuracy|Training done" "$LOG" || true
    ls -lh "$OUT"/brt360-telecom.gguf "$OUT"/brt360-telecom-holdout.jsonl
  elif [[ -f "$OUT/FAILED" ]]; then
    printf '\033[31mFAILED\033[0m - last lines of %s:\n' "$LOG"; tail -n 30 "$LOG"; exit 1
  elif pgrep -f "finetune.py" >/dev/null; then
    printf '\033[33mRUNNING\033[0m\n'
    # -a: the progress bar's control characters make grep call the log "binary" and print nothing else
    tail -c 20000 "$LOG" | tr '\r' '\n' | grep -av '^\s*$' | grep -av 'haishare: waiting' | tail -n 6
    local progress; progress="$(tail -c 20000 "$LOG" | tr '\r' '\n' | grep -aoE '[0-9]+/[0-9]+ \[[^]]*\]' | tail -n 1)"
    [[ -n "$progress" ]] && echo "Progress: $progress   (steps done/total [elapsed<left])"
    local waits; waits="$(grep -ac 'haishare: waiting' "$LOG" || true)"
    if (( waits > 0 )); then echo "The provider made the training wait for a shared GPU slot $waits times so far."; fi
    # the test and the export print no step counter - say which phase it is in
    if grep -aq -e 'Intent accuracy' -e '--- export only ---' "$LOG"; then echo "Phase: export to GGUF (CPU - no GPU use is normal)"
    elif grep -aq 'Training done' "$LOG"; then
      local tested total
      tested="$(grep -acE '^(OK|MISS) ' "$LOG" || true)"
      total="$(grep -aoE 'Testing on [0-9]+' "$LOG" | tail -n 1 | tr -dc 0-9)"
      echo "Phase: testing on the held-back examples - ${tested} answered${total:+ of $total}${total:- (all of them - to skip: train_on_gpu.ps1 -Action export)}"
    fi
    nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader | sed 's/^/GPU use: /'
  else
    echo "No training run found. Start one: bash $0 train <data.jsonl>"
  fi
}

case "${1:-}" in
  setup)  cmd_setup ;;
  train)  shift; cmd_train "$@" ;;
  status) cmd_status ;;
  export) shift; cmd_export "$@" ;;
  *) sed -n '2,10p' "$0"; exit 1 ;;
esac
