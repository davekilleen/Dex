"""One real walk through the user's door immediately after an update.

The v1.84.0 activation incident lived exclusively in the moment after a
delivered release applied: from that instant every gated lifecycle operation
(plan, state, adoption, rewind) refused, while updates themselves kept
working — and nothing exercised a gated operation until a human did, so the
breakage surfaced days later as a mystery.  This canary is that exercise,
run at the only moment that matters.  It calls the same public operations
the product uses, read-only, and writes a receipt either way so health
surfaces can see that the check happened.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

_SOURCE_ROOT = str(Path(__file__).resolve().parents[2])
if _SOURCE_ROOT not in sys.path:
    sys.path.insert(0, _SOURCE_ROOT)

from core.transaction.fsync import fsync_directory

RECEIPT_RELATIVE = Path("System/.dex/health/post-update-canary.json")
RECEIPT_CONTRACT = "dex.health.post-update-canary/v1"


def _proof_record_refresh_needed(vault_root: Path) -> bool:
    """Notice-only: a leftover previous-version record after an update.

    Ruling 6: this never writes or regenerates the proof record. A read
    failure is not a canary failure and is not treated as untrusted.
    """
    try:
        from core.lifecycle.customizations import load_release_baseline
        from core.lifecycle.release_anchor import proof_record_needs_refresh

        baseline = load_release_baseline(vault_root)
        return proof_record_needs_refresh(
            anchor_state=baseline.anchor_state,
            errors=baseline.errors,
        )
    except Exception:  # noqa: BLE001 - notice-only; never fail the canary
        return False


def _obsidian_hide_list_removed(vault_root: Path, state: dict[str, object]) -> bool:
    """Notice-only: this update removed an unedited .obsidian/app.json.

    Releases stopped shipping that file, and the update deletes a retired file
    nobody changed. It is not put back automatically, because an undo refuses
    when a file the update deleted exists again.
    """
    settings = vault_root / ".obsidian/app.json"
    try:
        if settings.exists() or not any(settings.parent.iterdir()):
            return False
        from core.lifecycle.engine import load_adoption_receipt

        transaction_id = state["ledger_state"]["adopted"]["dex-release"]["tx_id"]
        receipt = load_adoption_receipt(vault_root, transaction_id)
        return any(
            written.path == ".obsidian/app.json" for written in receipt.files_written
        )
    except Exception:  # noqa: BLE001 - notice-only; never fail the canary
        return False


OBSIDIAN_HIDE_LIST_NOTICE = (
    "Obsidian now shows Dex's own files in search and the graph, because this "
    "update removed Dex's list of what to hide. None of your settings were in "
    "that file. Once you are happy with this update, quit Obsidian and ask Dex to "
    "run `python3 -m core.obsidian.generate_obsidian_config --hide-dex-folders` "
    "to hide them again. Dex cannot undo this update after that unless you "
    "delete .obsidian/app.json first."
)


def _dex_version(vault_root: Path) -> str | None:
    try:
        document = json.loads((vault_root / "package.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    version = document.get("version")
    return version if isinstance(version, str) else None


def _write_receipt(vault_root: Path, receipt: dict[str, object]) -> None:
    target = vault_root / RECEIPT_RELATIVE
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Unique temp name: two concurrent canaries must never interleave into one
    # published receipt, and a crashed attempt must not leave a fixed-name
    # orphan that the next attempt trips over.
    temporary = target.parent / f".{target.name}.tmp-{os.getpid()}-{secrets.token_hex(4)}"
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(receipt, handle, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        fsync_directory(target.parent)
    finally:
        temporary.unlink(missing_ok=True)


def run_canary(vault_root: str | Path) -> dict[str, object]:
    """Exercise the gated read operations and record what actually happened."""
    root = Path(vault_root).resolve()
    receipt: dict[str, object] = {
        "contract": RECEIPT_CONTRACT,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "dex_version": _dex_version(root),
        "ok": False,
        "error": None,
        "proof_record_refresh_needed": False,
        "obsidian_hide_list_removed": False,
    }
    try:
        source_root = str(Path(__file__).resolve().parents[2])
        if source_root not in sys.path:
            sys.path.insert(0, source_root)
        from core.lifecycle import service

        state = service.read_lifecycle_state(root)
        plan = service.build_inventory_and_plan(root)
        if "ledger_state" not in state or "plan" not in plan:
            raise RuntimeError("lifecycle read operations returned unexpected shapes")
        receipt["ok"] = True
        receipt["proof_record_refresh_needed"] = _proof_record_refresh_needed(root)
        receipt["obsidian_hide_list_removed"] = _obsidian_hide_list_removed(root, state)
    except Exception as error:  # noqa: BLE001 - the canary's job is to report, not raise
        receipt["error"] = f"{type(error).__name__}: {error}"
    try:
        _write_receipt(root, receipt)
    except OSError:
        pass
    return receipt


def _print_replaced_claude_lines(vault_root: Path) -> None:
    """Say what the update just removed from CLAUDE.md, in the same session."""
    try:
        from core.update.replaced_claude_lines import notice

        text = notice(vault_root.resolve())
        if text:
            print(text)
    except Exception:  # noqa: BLE001 - notice-only; never fail the canary
        return


def main(argv: list[str] | None = None) -> int:
    try:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--vault", type=Path, default=Path.cwd())
        args = parser.parse_args(argv)
        receipt = run_canary(args.vault)
    except SystemExit:
        raise
    except BaseException as error:  # noqa: BLE001 - a canary that crashes is a failed canary
        print(
            "Post-update check FAILED before it could finish "
            f"({type(error).__name__}: {error}). Run /dex-doctor now."
        )
        return 1
    if receipt["ok"]:
        print("Post-update check passed: Dex's plan and state doors both open.")
        if receipt.get("proof_record_refresh_needed"):
            from core.lifecycle.release_anchor import proof_record_refresh_notice

            print(proof_record_refresh_notice())
        if receipt.get("obsidian_hide_list_removed"):
            print(OBSIDIAN_HIDE_LIST_NOTICE)
        _print_replaced_claude_lines(args.vault)
        return 0
    print(
        "Post-update check FAILED: this update applied, but Dex's plan/state "
        f"doors did not open afterwards ({receipt['error']}). Run /dex-doctor now, "
        "before anything else relies on this install."
    )
    _print_replaced_claude_lines(args.vault)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
