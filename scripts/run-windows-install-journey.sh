#!/bin/bash
# Advisory Windows install legs for .github/workflows/windows-install.yml.
# Git Bash on windows-latest. Each subcommand isolates its clone.
set -euo pipefail

PROVENANCE_REFUSAL='This folder has Git history that is not an untouched copy of Dex'

usage() {
  echo "usage: $0 {install-cygwin-stub|install-msys-journey|install-ps1-negative|install-ps1-supported|beginner-helpers}" >&2
  exit 2
}

windows_vault_path() {
  local leaf="$1"
  RUN_LEAF="$leaf" python -c "import os; from pathlib import Path; print(Path(os.environ['RUNNER_TEMP']) / 'Dex Vault' / os.environ['RUN_LEAF'])"
}

unix_path() {
  local win="$1"
  if command -v cygpath >/dev/null 2>&1; then
    cygpath -u "$win"
  else
    WIN_PATH="$win" python -c "import os; from pathlib import Path; print(Path(os.environ['WIN_PATH']).as_posix())"
  fi
}

make_store_stub() {
  local stub_dir
  stub_dir="$(unix_path "$(python -c "import os; from pathlib import Path; print(Path(os.environ['RUNNER_TEMP']) / 'windowsapps-stub')")")"
  mkdir -p "$stub_dir"
  # Microsoft Store app-execution alias: python3 is on PATH first and fails
  # with 9009 instead of launching a real interpreter.
  cat > "$stub_dir/python3" <<'STUB'
#!/bin/bash
echo "Python was not found; run without arguments to install from the Microsoft Store, or disable this shortcut from Settings > Apps > Advanced app settings > App execution aliases." >&2
exit 9009
STUB
  chmod +x "$stub_dir/python3"
  cp "$stub_dir/python3" "$stub_dir/python3.exe"
  printf '%s\n' "$stub_dir"
}

ensure_official_release_ref() {
  local dest="$1"
  if ! git -C "$dest" remote | grep -qx official; then
    git -C "$dest" remote add official https://github.com/davekilleen/Dex.git
  fi
  # A clone of the PR checkout has no origin/release. Fetch the full official
  # release branch (not depth-1: P8 walks parents and reports a broken link).
  # --update-shallow lets a shallow clone receive those parent objects.
  # Never copy a release ref from the CI workspace: a leg must not pass
  # against a non-official ref. Official fetch failure is failure.
  if git -C "$dest" fetch --update-shallow official \
      +refs/heads/release:refs/remotes/official/release; then
    git -C "$dest" rev-parse --verify 'refs/remotes/official/release^{commit}'
    return 0
  fi
  echo "could not resolve official refs/heads/release (official fetch failed; refusing unofficial workspace fallback)" >&2
  return 1
}

clone_into() {
  local dest_unix="$1"
  rm -rf "$dest_unix"
  mkdir -p "$(dirname "$dest_unix")"
  git clone --local --no-hardlinks "$GITHUB_WORKSPACE" "$dest_unix"
  ensure_official_release_ref "$dest_unix"
  # Setup checks a folder's commits against the official download. A PR commit is
  # in no official one, so Git itself is told to serve a stand-in that holds it.
  local download="$dest_unix.download.git"
  rm -rf "$download"
  git clone --quiet --bare "$dest_unix" "$download"
  # A bare clone of the stand-in copies only branches and tags.
  git -C "$download" fetch --quiet --update-shallow "$dest_unix" \
    '+refs/heads/*:refs/heads/fixture/heads/*' '+refs/remotes/*:refs/heads/fixture/remotes/*'
  git -C "$download" update-ref refs/heads/under-test "$(git -C "$dest_unix" rev-parse HEAD)"
  if command -v cygpath >/dev/null 2>&1; then
    download="$(cygpath -m "$download")"
  fi
  export GIT_CONFIG_COUNT=1
  export GIT_CONFIG_KEY_0="url.$download.insteadOf"
  export GIT_CONFIG_VALUE_0=https://github.com/davekilleen/dex.git
}

# Official releases ship a generated catalog bound to that tree. A PR
# checkout does not, and planting the official catalog onto PR files fails
# the binding check. The committed manifest is only refreshed at a release, so
# it can still name files removed since; rebuild it from this tree, as the
# release build does, add the generated paths, then generate the catalog.
ensure_generated_catalog() {
  local dest_win="$1"
  # Read the list from the workspace: install.sh has already replaced the
  # clone's own Git history with the vault's.
  python "$GITHUB_WORKSPACE/core/utils/manifest.py" HEAD \
    --repo-root "$GITHUB_WORKSPACE" \
    --output "$dest_win/System/.installed-files.manifest"
  DEST_WIN="$dest_win" python - <<'PY'
from pathlib import Path
import os
dest = Path(os.environ["DEST_WIN"])
manifest = dest / "System" / ".installed-files.manifest"
required = (
    "System/.release-catalog.json",
    "core/lifecycle/catalog/release-hashes.json",
)
lines = manifest.read_bytes().decode("utf-8").splitlines()
lines = [line for line in lines if line]
for item in required:
    if item not in lines:
        lines.append(item)
manifest.write_bytes(("\n".join(sorted(set(lines))) + "\n").encode("utf-8"))
PY
  PYTHONPATH="$GITHUB_WORKSPACE" \
    python "$GITHUB_WORKSPACE/scripts/generate-release-catalog.py" \
    --release-root "$dest_win" \
    --contract-root "$GITHUB_WORKSPACE"
}

run_install_sh() {
  local ostype_value="$1"
  # Close stdin so install.sh cannot hang on read -p.
  OSTYPE="$ostype_value" bash ./install.sh </dev/null
}

# Everything in the folder, its Git data included: files, folders and links.
write_folder_listing() {
  local root="$1"
  local out="$2"
  ROOT="$root" OUT="$out" python - <<'PY'
from pathlib import Path
import hashlib
import os

root = Path(os.environ["ROOT"])
lines = []
for base, folders, files in os.walk(root):
    for name in folders + files:
        path = Path(base) / name
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            lines.append(f"link:{os.readlink(path)} {rel}")
        elif path.is_dir():
            lines.append(f"folder {rel}")
        else:
            lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()} {rel}")
Path(os.environ["OUT"]).write_text("\n".join(sorted(lines)) + "\n", encoding="utf-8")
PY
}

# install.ps1 refuses before it writes: nothing added, changed or removed.
assert_ps1_vault_unsplit_and_unchanged() {
  local root="$1"
  local before="$2"
  write_folder_listing "$root" "$before.after"
  if ! diff "$before" "$before.after" >&2; then
    echo "the folder changed; expected it untouched after the refusal" >&2
    return 1
  fi
  echo "vault_unsplit_and_preexisting_bytes_unchanged=yes"
}

run_beginner_helpers() {
  # Non-install check of the beginner Windows copy and isolation rails.
  cd "${GITHUB_WORKSPACE:-$(cd "$(dirname "$0")/.." && pwd)}"
  DEX_INSTALL_LIB_ONLY=1 HOME="/c/dex-journey-home" DEX_INSTALL_REF=release \
    bash -c '
      set -e
      . ./install.sh
      target=$(dex_default_target)
      case "$target" in
        */Dex) ;;
        *) echo "release default must end in /Dex: $target" >&2; exit 1 ;;
      esac
      if dex_is_branch_test; then
        echo "release install must not be branch-test mode" >&2
        exit 1
      fi
      line=$(dex_apps_line)
      case "$line" in
        *"Dex is in beta"*) echo "must not say Dex is in beta" >&2; exit 1 ;;
        *heydex.ai/beta*) ;;
        *) echo "apps line missing beta signup: $line" >&2; exit 1 ;;
      esac
      provider=$(dex_cloud_provider "/c/dex-journey-home/OneDrive/Documents/Dex" || true)
      [ "$provider" = "OneDrive" ]
      echo "beginner_helpers_ok=yes"
    '
  DEX_INSTALL_LIB_ONLY=1 HOME="/c/dex-journey-home" DEX_INSTALL_DIR="/c/dex-journey-home/Dex-test" \
    DEX_INSTALL_REF="feature/beginner-install-test" \
    bash -c '
      set -e
      . ./install.sh
      if ! dex_is_branch_test; then
        echo "DEX_INSTALL_DIR must be branch-test mode" >&2
        exit 1
      fi
      target=$(dex_default_target)
      case "$target" in
        */Dex-test) ;;
        *) echo "branch-test default must be Dex-test: $target" >&2; exit 1 ;;
      esac
      echo "beginner_helpers_branch_ok=yes"
    '
}

run_lifecycle_journey() {
  # After install.sh the notes folder has its own Python. Lifecycle
  # operations must use that interpreter, not the runner's system Python.
  local dest_win="$1"
  local dest_unix="$2"
  local vault_python
  if [ -f "$dest_unix/.venv/Scripts/python.exe" ]; then
    vault_python="$dest_unix/.venv/Scripts/python.exe"
  elif [ -f "$dest_unix/.venv/bin/python" ]; then
    vault_python="$dest_unix/.venv/bin/python"
  else
    echo "install.sh did not create a notes-folder Python at $dest_unix/.venv" >&2
    exit 1
  fi
  PYTHONPATH="$GITHUB_WORKSPACE" \
    "$vault_python" "$GITHUB_WORKSPACE/scripts/run-windows-lifecycle-journey.py" --vault-root "$dest_win"
}

run_install_ps1_negative() {
  local dest_win dest_unix before_file output status
  dest_win="$(windows_vault_path install-ps1)"
  dest_unix="$(unix_path "$dest_win")"
  echo "vault_path_windows=$dest_win"
  echo "vault_path_unix=$dest_unix"
  # Do not fetch official/release: this leg must prove install.ps1 refuses
  # history it cannot show is official, and leaves the folder as it was.
  rm -rf "$dest_unix"
  mkdir -p "$(dirname "$dest_unix")"
  git clone --local --no-hardlinks "$GITHUB_WORKSPACE" "$dest_unix"
  cd "$dest_unix"
  # On a push to main the checkout is an official commit, so add one that is not.
  git -c user.name=fixture -c user.email=fixture@example.com \
    commit --quiet --allow-empty -m "fixture: in no official history"
  if [ ! -f ./install.ps1 ]; then
    echo "install.ps1 is missing from this checkout. The PowerShell install path cannot be exercised until that file lands." >&2
    exit 1
  fi
  if ! command -v pwsh >/dev/null 2>&1; then
    echo "pwsh is required for the install.ps1 negative leg" >&2
    exit 1
  fi
  before_file="$(unix_path "$(python -c "import os; from pathlib import Path; print(Path(os.environ['RUNNER_TEMP']) / 'install-ps1-before.txt')")")"
  write_folder_listing "$dest_unix" "$before_file"
  set +e
  output="$(pwsh -NoProfile -NonInteractive -File ./install.ps1 </dev/null 2>&1)"
  status=$?
  set -e
  printf '%s\n' "$output"
  echo "install_ps1_exit=$status"
  if [ "$status" -ne 1 ]; then
    echo "setup must exit 1: a checkout with no official history is refused" >&2
    exit 1
  fi
  case "$output" in
    *"$PROVENANCE_REFUSAL"*"set Dex up in a new empty folder"*)
      ;;
    *)
      echo "install.ps1 failed without the provenance refusal message" >&2
      exit 1
      ;;
  esac
  assert_ps1_vault_unsplit_and_unchanged "$dest_unix" "$before_file"

  # A setting that names another folder is refused before either is touched.
  local elsewhere_win
  elsewhere_win="$(windows_vault_path install-ps1-elsewhere)"
  rm -rf "$(unix_path "$elsewhere_win")"
  set +e
  output="$(DEX_INSTALL_DIR="$elsewhere_win" pwsh -NoProfile -NonInteractive -File ./install.ps1 </dev/null 2>&1)"
  status=$?
  set -e
  printf '%s\n' "$output"
  if [ "$status" -ne 1 ] || [ -e "$(unix_path "$elsewhere_win")" ]; then
    echo "setup must refuse a DEX_INSTALL_DIR other than its own folder" >&2
    exit 1
  fi
  case "$output" in
    *"DEX_INSTALL_DIR names a different folder"*) ;;
    *)
      echo "install.ps1 failed without naming DEX_INSTALL_DIR" >&2
      exit 1
      ;;
  esac
  assert_ps1_vault_unsplit_and_unchanged "$dest_unix" "$before_file"

  # A current install.ps1 run on an older download, whose own shell installer
  # has no history check and must never be reached.
  local wrapper_win wrapper_unix
  wrapper_win="$(windows_vault_path install-ps1-wrapper)"
  wrapper_unix="$(unix_path "$wrapper_win")"
  mkdir -p "$wrapper_unix"
  cp ./install.ps1 ./install.sh "$wrapper_unix/"
  echo 'echo "older installer ran"' > ./install.sh
  write_folder_listing "$dest_unix" "$before_file"
  set +e
  output="$(pwsh -NoProfile -NonInteractive -File "$wrapper_win/install.ps1" </dev/null 2>&1)"
  status=$?
  set -e
  printf '%s\n' "$output"
  if [ "$status" -ne 1 ] || [[ "$output" != *"$PROVENANCE_REFUSAL"* ]]; then
    echo "install.ps1 must check an older download's history itself" >&2
    exit 1
  fi
  assert_ps1_vault_unsplit_and_unchanged "$dest_unix" "$before_file"
}

# A supported folder, set up from PowerShell without a prompt.
run_install_ps1_supported() {
  local dest_win dest_unix
  dest_win="$(windows_vault_path install-ps1-supported)"
  dest_unix="$(unix_path "$dest_win")"
  echo "vault_path_windows=$dest_win"
  clone_into "$dest_unix"
  cd "$dest_unix"
  pwsh -NoProfile -NonInteractive -File ./install.ps1 </dev/null
  if [ ! -f System/.dex/topology.json ]; then
    echo "setup from PowerShell did not finish the brain/vault split" >&2
    exit 1
  fi
  echo "install_ps1_supported=yes"
}

cmd="${1:-}"
case "$cmd" in
  install-cygwin-stub)
    DEST_WIN="$(windows_vault_path install-cygwin)"
    DEST_UNIX="$(unix_path "$DEST_WIN")"
    echo "vault_path_windows=$DEST_WIN"
    echo "vault_path_unix=$DEST_UNIX"
    clone_into "$DEST_UNIX"
    STUB_DIR="$(make_store_stub)"
    export PATH="$STUB_DIR:$PATH"
    echo "store_stub=$STUB_DIR"
    echo "python3=$(command -v python3 || echo missing)"
    cd "$DEST_UNIX"
    echo "OSTYPE_OVERRIDE=cygwin native_OSTYPE=${OSTYPE:-unset}"
    run_install_sh cygwin
    ;;
  install-msys-journey)
    DEST_WIN="$(windows_vault_path install-msys)"
    DEST_UNIX="$(unix_path "$DEST_WIN")"
    echo "vault_path_windows=$DEST_WIN"
    echo "vault_path_unix=$DEST_UNIX"
    clone_into "$DEST_UNIX"
    cd "$DEST_UNIX"
    echo "OSTYPE_OVERRIDE=msys native_OSTYPE=${OSTYPE:-unset}"
    run_install_sh msys
    ensure_generated_catalog "$DEST_WIN"
    run_lifecycle_journey "$DEST_WIN" "$DEST_UNIX"
    ;;
  install-ps1-supported)
    run_install_ps1_supported
    ;;
  install-ps1-negative)
    run_install_ps1_negative
    ;;
  beginner-helpers)
    run_beginner_helpers
    ;;
  *)
    usage
    ;;
esac
