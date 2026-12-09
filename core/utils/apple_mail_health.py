"""Read-only Apple Mail search health adapter.

The community MCP server can list and read mail without its local FTS5 index,
which makes search failures unusually easy to hide.  This module keeps the
integration-specific config, SQLite, freshness, and privacy checks out of the
Doctor orchestrator.
"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import stat
import tomllib
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Mapping

APPLE_MAIL_CONFIG_VERSION = 1
APPLE_MAIL_DEFAULT_STALENESS_HOURS = 24.0
APPLE_MAIL_MCP_SUPPORTED_VERSION = "0.4.3"
APPLE_MAIL_MCP_INSTALL = f"pipx install 'apple-mail-mcp=={APPLE_MAIL_MCP_SUPPORTED_VERSION}'"
APPLE_MAIL_CONFIG_SCHEMA: dict[str, dict[str, tuple[type, ...]]] = {
    "defaults": {"account": (str,), "mailbox": (str,)},
    "index": {
        "path": (str,),
        "max_emails": (int,),
        "staleness_hours": (int, float),
        "exclude_mailboxes": (list,),
        "exclude_accounts": (list,),
        "include_mailboxes": (list,),
    },
    "server": {"read_only": (bool,), "lock_retry_seconds": (int, float)},
}
REQUIRED_EMAIL_COLUMNS = {
    "rowid",
    "message_id",
    "account",
    "mailbox",
    "subject",
    "sender",
    "content",
    "date_received",
    "emlx_path",
}
REQUIRED_SYNC_COLUMNS = {"account", "mailbox", "last_sync", "message_count"}
REQUIRED_FTS_TRIGGERS = {"emails_ai", "emails_ad", "emails_au"}


def setup_action(command: str) -> str:
    """Return the exact index command plus the Full Disk Access prerequisite."""
    operation = "rebuilding" if command == "rebuild" else "building"
    return (
        "Quit every Dex, Claude, or Cursor session that is using Mail search "
        "(a live Mail server holds the search-index lock for its whole life), then "
        f"run `umask 077; apple-mail-mcp {command} --verbose` from a terminal app "
        "granted Full Disk Access: System Settings > Privacy & Security > "
        "Full Disk Access. Quit and reopen that terminal before "
        f"{operation}. The app that launches the Mail server (Dex, Claude, or Cursor) "
        "also needs Full Disk Access — background sync reads ~/Library/Mail, and a "
        "fresh-looking index can still be frozen if that grant is missing."
    )


APPLE_MAIL_INDEX_BUILD_FIX = setup_action("index")
APPLE_MAIL_INDEX_REBUILD_FIX = setup_action("rebuild")
APPLE_MAIL_SERVING_FDA_FIX = (
    "Grant Full Disk Access to the app that launches the Mail server (Dex, Claude, or Cursor), "
    "not only the terminal that ran `apple-mail-mcp index`: System Settings > Privacy & Security > "
    "Full Disk Access. Quit and reopen that app, then run /apple-mail-setup. "
    "Background sync reads ~/Library/Mail; without that grant it can report a fresh sync after reading nothing."
)
APPLE_MAIL_WATCH_FLAG = "--watch"
APPLE_MAIL_WATCH_REGISTER = "claude mcp add --scope user apple-mail -- apple-mail-mcp serve --watch"
APPLE_MAIL_WATCH_FIX = (
    "Add `--watch` to the Mail search server command, then restart Dex: "
    f"`{APPLE_MAIL_WATCH_REGISTER}`."
)
APPLE_MAIL_STORE_RELATIVE = Path("Library") / "Mail"
LOCAL_CONSENT_RELATIVE = Path(".apple-mail-mcp") / "dex-local-consent"
LOCAL_CONSENT_VALUE = "apple-mail-local-v1: enabled\n"


def local_consent(home: Path) -> bool:
    """Only the independently recorded, explicit local choice enables Mail."""
    try:
        return (home / LOCAL_CONSENT_RELATIVE).read_text(encoding="utf-8") == LOCAL_CONSENT_VALUE
    except (OSError, UnicodeError):
        return False


def off_result() -> Result:
    return Result("OFF", "Apple Mail is off (local — not connector-based; no explicit opt-in)", feature_status="off")


@dataclass(frozen=True)
class Context:
    home: Path
    vault_root: Path
    now: datetime
    user_config_path: Path
    project_config_path: Path
    environment: Mapping[str, str]
    macos: bool
    cli_present: bool


@dataclass(frozen=True)
class IndexSettings:
    path: Path
    stale_after: timedelta


@dataclass(frozen=True)
class Result:
    verdict: str
    detail: str
    action: str | None = None
    feature_status: str | None = None
    user_message: str | None = None


# Keys a silent-empty search would use. Email-aware flows must never treat a
# missing or unusable index as "no matching mail."
_SEARCH_RESULT_KEYS = ("emails", "results", "messages", "matches")
EMAIL_CONTEXT_OMITTED_PREFIX = "Email context omitted"


def omission_line(result: Result) -> str:
    """Return the one visible line a daily plan / week review must show."""
    message = result.user_message or result.detail
    return f"{EMAIL_CONTEXT_OMITTED_PREFIX} — {message}"


def flow_status(context: Context) -> dict[str, object]:
    """Fail-closed readiness for email-aware flows.

    A missing or unusable index is a visible broken state, never an empty
    search result. Only ``feature_status: ok`` allows the existing Mail MCP
    search path to run.
    """
    result = probe(context)
    status = result.feature_status or "unknown"
    usable = status == "ok"
    payload: dict[str, object] = {
        "feature_status": status,
        "verdict": result.verdict,
        "usable": usable,
        "search": "allowed" if usable else "blocked",
        "detail": result.detail,
    }
    if result.user_message:
        payload["user_message"] = result.user_message
    if result.action:
        payload["action"] = result.action
    if not usable and status != "off":
        payload["visible"] = omission_line(result)
    return payload


def _one_line(error: BaseException) -> str:
    return " ".join(str(error).split())


def _read_servers(path: Path, *, servers_optional: bool) -> dict[str, object]:
    try:
        loaded = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f"{path} could not be read: {_one_line(error)}") from error
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must contain a JSON object")
    if "mcpServers" not in loaded and servers_optional:
        return {}
    servers = loaded.get("mcpServers")
    if not isinstance(servers, dict):
        raise ValueError(f"{path} must contain an mcpServers object")
    return servers


def is_mail_registration(name: str, entry: object) -> bool:
    if "apple-mail" in name.lower().replace("_", "-"):
        return True
    if not isinstance(entry, dict):
        return False
    return any("apple-mail-mcp" in token for token in _registration_tokens(entry))


def _registration(context: Context) -> dict[str, object] | None:
    entries = _read_servers(context.user_config_path, servers_optional=True)
    entries.update(_read_servers(context.project_config_path, servers_optional=False))
    for name, entry in entries.items():
        if is_mail_registration(name, entry):
            if not isinstance(entry, dict):
                raise ValueError("Apple Mail MCP registration must be an object")
            return entry
    return None


def _registration_tokens(registration: dict[str, object]) -> list[str]:
    tokens: list[str] = []
    command = registration.get("command")
    if isinstance(command, str) and command:
        try:
            tokens.extend(shlex.split(command))
        except ValueError:
            tokens.append(command)
    args = registration.get("args", [])
    if isinstance(args, str):
        try:
            tokens.extend(shlex.split(args))
        except ValueError:
            tokens.append(args)
    elif isinstance(args, list):
        tokens.extend(str(argument) for argument in args if isinstance(argument, str))
    return tokens


def registration_has_watch(registration: dict[str, object]) -> bool:
    """True when the registered server will keep the index current after start-up."""
    return APPLE_MAIL_WATCH_FLAG in _registration_tokens(registration)


def _validate_config(data: dict[str, object], path: Path) -> None:
    version = data.get("config_version")
    if version != APPLE_MAIL_CONFIG_VERSION:
        raise ValueError(f"{path} must set config_version = {APPLE_MAIL_CONFIG_VERSION}; got {version!r}")
    allowed_top = {"config_version", *APPLE_MAIL_CONFIG_SCHEMA}
    unknown_top = sorted(set(data) - allowed_top)
    if unknown_top:
        raise ValueError(f"{path} has unknown top-level key {unknown_top[0]!r}")
    for section, allowed in APPLE_MAIL_CONFIG_SCHEMA.items():
        section_data = data.get(section)
        if section_data is None:
            continue
        if not isinstance(section_data, dict):
            raise ValueError(f"{path} [{section}] must be a TOML table")
        for key, value in section_data.items():
            if key not in allowed:
                raise ValueError(f"{path} has unknown [{section}] key {key!r}")
            expected = allowed[key]
            bool_in_number_slot = isinstance(value, bool) and bool not in expected and int in expected
            if bool_in_number_slot or not isinstance(value, expected):
                names = " or ".join(item.__name__ for item in expected)
                raise ValueError(f"{path} [{section}] {key} must be {names}")
            if isinstance(value, list) and any(not isinstance(item, str) for item in value):
                raise ValueError(f"{path} [{section}] {key} must contain only strings")
    index = data.get("index", {})
    if isinstance(index, dict):
        if "max_emails" in index and index["max_emails"] < 0:
            raise ValueError(f"{path} [index] max_emails must be zero or greater")
        if "staleness_hours" in index and index["staleness_hours"] < 0:
            raise ValueError(f"{path} [index] staleness_hours must be zero or greater")
    server = data.get("server", {})
    if isinstance(server, dict) and "lock_retry_seconds" in server and server["lock_retry_seconds"] < 1:
        raise ValueError(f"{path} [server] lock_retry_seconds must be at least 1")


def _config(context: Context) -> dict[str, object]:
    path = context.home / ".apple-mail-mcp" / "config.toml"
    try:
        with path.open("rb") as handle:
            loaded = tomllib.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ValueError(f"Apple Mail config could not be read: {_one_line(error)}") from error
    if not isinstance(loaded, dict):
        raise ValueError("Apple Mail config must contain a TOML object")
    _validate_config(loaded, path)
    return loaded


def _expand_path(raw: object, context: Context) -> Path:
    if not isinstance(raw, str) or not raw:
        raise ValueError("Apple Mail index path must be a non-empty string")
    rendered = raw.replace("${HOME}", str(context.home)).replace("$HOME", str(context.home))
    if rendered == "~":
        return context.home
    if rendered.startswith("~/"):
        return context.home / rendered[2:]
    path = Path(rendered)
    # apple-mail-mcp uses Path(...).expanduser(), so a relative value is resolved
    # from the server process cwd. Dex launches the project MCP from the vault.
    return path if path.is_absolute() else context.vault_root / path


def _settings(context: Context, registration: dict[str, object]) -> IndexSettings:
    config = _config(context)
    index_config = config.get("index", {})
    if not isinstance(index_config, dict):
        raise ValueError("Apple Mail config [index] must be a TOML table")
    registered_environment = registration.get("env", {})
    if not isinstance(registered_environment, dict):
        raise ValueError("Apple Mail MCP registration env must be an object")
    environment = {
        str(key): str(value)
        for key, value in registered_environment.items()
        if isinstance(key, str) and isinstance(value, (str, int, float))
    }
    # Match the server contract: the process environment overrides TOML.  The
    # registration env is the process environment Claude will give the server;
    # an actual process override wins when Doctor is run in that same runtime.
    environment.update({key: value for key, value in context.environment.items() if key.startswith("APPLE_MAIL_")})
    raw_path = environment.get("APPLE_MAIL_INDEX_PATH") or index_config.get("path")
    path = _expand_path(raw_path, context) if raw_path else context.home / ".apple-mail-mcp" / "index.db"
    raw_staleness: object = environment.get("APPLE_MAIL_INDEX_STALENESS_HOURS", "")
    if raw_staleness in (None, ""):
        raw_staleness = index_config.get("staleness_hours", APPLE_MAIL_DEFAULT_STALENESS_HOURS)
    try:
        staleness_hours = float(raw_staleness)
    except (TypeError, ValueError) as error:
        raise ValueError("Apple Mail index staleness_hours must be a number") from error
    if staleness_hours < 0:
        raise ValueError("Apple Mail index staleness_hours must be zero or greater")
    return IndexSettings(path=path, stale_after=timedelta(hours=staleness_hours))


def _private_files(index: Path) -> list[Path]:
    bases = {index, index.resolve()}
    candidates = {path for base in bases for path in (base, Path(f"{base}-wal"), Path(f"{base}-shm"))}
    return sorted(path for path in candidates if path.exists())


def _permissions_result(index: Path) -> Result | None:
    exposed = [path for path in _private_files(index) if stat.S_IMODE(path.stat().st_mode) != 0o600]
    if not exposed:
        return None
    names = ", ".join(str(path) for path in exposed)
    command = "chmod 600 " + " ".join(shlex.quote(str(path)) for path in exposed)
    return Result(
        "BROKEN",
        f"Apple Mail's local full-text index files do not have the required 0600 permissions: {names}",
        action=f"Make the index private with `{command}`.",
        feature_status="broken",
        user_message=(
            "Mail search's local index contains message subjects, senders, bodies, file paths, "
            f"and attachment metadata. Make it private with `{command}`."
        ),
    )


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}


def _index_state(index: Path) -> tuple[int, tuple[str, ...], str | None]:
    uri = index.resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=2) as connection:
        quick_check = connection.execute("PRAGMA quick_check").fetchone()
        if not quick_check or quick_check[0] != "ok":
            raise sqlite3.DatabaseError(f"SQLite quick check returned {quick_check!r}")
        objects = {
            str(row[0]): (str(row[1]), str(row[2] or ""))
            for row in connection.execute(
                "SELECT name, type, sql FROM sqlite_master WHERE type IN ('table', 'view', 'trigger')"
            )
        }
        required = {"schema_version", "emails", "emails_fts", "sync_state"}
        missing = sorted(required - set(objects))
        if missing:
            raise sqlite3.DatabaseError(f"missing required tables: {', '.join(missing)}")
        fts_sql = objects["emails_fts"][1].upper()
        if "VIRTUAL TABLE" not in fts_sql or "USING FTS5" not in fts_sql:
            raise sqlite3.DatabaseError("emails_fts is not an FTS5 virtual table")
        missing_triggers = sorted(REQUIRED_FTS_TRIGGERS - set(objects))
        if missing_triggers:
            raise sqlite3.DatabaseError(f"missing FTS maintenance triggers: {', '.join(missing_triggers)}")
        missing_email_columns = sorted(REQUIRED_EMAIL_COLUMNS - _columns(connection, "emails"))
        if missing_email_columns:
            raise sqlite3.DatabaseError(f"emails is missing columns: {', '.join(missing_email_columns)}")
        missing_sync_columns = sorted(REQUIRED_SYNC_COLUMNS - _columns(connection, "sync_state"))
        if missing_sync_columns:
            raise sqlite3.DatabaseError(f"sync_state is missing columns: {', '.join(missing_sync_columns)}")
        version_row = connection.execute("SELECT version FROM schema_version ORDER BY version DESC LIMIT 1").fetchone()
        if not version_row or not isinstance(version_row[0], int) or version_row[0] < 1:
            raise sqlite3.DatabaseError("schema_version has no supported version")
        email_count = int(connection.execute("SELECT COUNT(*) FROM emails").fetchone()[0])
        # The FTS5 docsize shadow table proves that each base row has a searchable
        # document without reading any subject, sender, or body text.
        indexed_count = int(
            connection.execute(
                "SELECT COUNT(*) FROM emails e JOIN emails_fts_docsize fts ON fts.id = e.rowid"
            ).fetchone()[0]
        )
        if indexed_count != email_count:
            raise sqlite3.DatabaseError(f"FTS5 contains {indexed_count} searchable rows for {email_count} messages")
        connection.execute("CREATE VIRTUAL TABLE temp.apple_mail_health_vocab USING fts5vocab(main, emails_fts, 'row')")
        searchable_terms = int(connection.execute("SELECT COUNT(*) FROM temp.apple_mail_health_vocab").fetchone()[0])
        if email_count and searchable_terms == 0:
            raise sqlite3.DatabaseError("FTS5 contains no searchable terms")
        required_syncs = connection.execute(
            """
            SELECT state.last_sync
            FROM (SELECT DISTINCT account, mailbox FROM emails) AS indexed
            LEFT JOIN sync_state AS state
              ON state.account = indexed.account
             AND state.mailbox = indexed.mailbox
            """
        ).fetchall()
        # Index freshness is "when did a sync last run", which is the NEWEST
        # timestamp in sync_state, not the oldest per-mailbox one.
        # apple_mail_mcp/index/sync.py writes last_sync only for mailboxes that
        # actually changed, and writes the ("_global", "_sync") row when a sync
        # ran and found nothing.  So a per-mailbox last_sync records when that
        # mailbox last CHANGED, never when it was last CHECKED, and any quiet
        # mailbox (Deleted Items, Junk) crosses the staleness limit and stays
        # across it forever while search is perfectly current.
        newest_sync = connection.execute("SELECT MAX(last_sync) FROM sync_state").fetchone()[0]
    if email_count and (not required_syncs or any(row[0] is None for row in required_syncs)):
        raise sqlite3.DatabaseError("one or more indexed mailboxes has no successful sync")
    return email_count, tuple(str(row[0]) for row in required_syncs), (str(newest_sync) if newest_sync else None)


def _sync_age(now: datetime, raw_timestamp: str) -> timedelta:
    try:
        synced = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"invalid last-sync timestamp: {raw_timestamp}") from error
    comparable_now = now.astimezone().replace(tzinfo=None) if synced.tzinfo is None else now.astimezone(synced.tzinfo)
    return max(comparable_now - synced, timedelta())


def _describe_age(age: timedelta) -> str:
    if age.days >= 1:
        return f"{age.days} day{'s' if age.days != 1 else ''} ago"
    hours = int(age.total_seconds() // 3600)
    if hours >= 1:
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    return "in the last hour"


def mail_store_path(home: Path) -> Path:
    return home / APPLE_MAIL_STORE_RELATIVE


def read_mail_store(home: Path) -> None:
    """List the Mail store. Raises if this process cannot read it.

    Full Disk Access at sync time belongs to the process that launches the
    server (the MCP client), not the terminal that built the index. Listing
    is the macOS TCC seam: exists() can lie when the grant is missing, and a
    successful empty listing is also not proof — denied access often returns
    no entries and no error.
    """
    store = mail_store_path(home)
    with os.scandir(store) as entries:
        first = next(entries, None)
    if first is None:
        raise OSError(f"{store} listed no files; Full Disk Access may be hiding the Mail store from this process")
    os.stat(first.path)


def _mail_store_result(home: Path) -> Result | None:
    """Report that this process cannot read the Mail store, without overclaiming.

    Only reached once the index has been PROVEN fresh by the sync-age check
    above, so mail search is demonstrably answering from current data right now.
    What this cannot establish is whether it will keep doing so: that depends on
    whichever process refreshes the index, and this checkup measures its own
    access, not that one's. The two are the same process in some setups and not
    in others (an external indexer on a timer, a manual `apple-mail-mcp index`
    from a granted terminal, a checkup running outside the server's process).

    So the verdict is UNKNOWN, not BROKEN. Calling a working search broken is
    the same category of untruth as calling a frozen one healthy, and a check
    that cries wolf on a healthy setup is one users learn to ignore. The
    remedy is unchanged, because it is still the fix when the inference holds.
    """
    store = mail_store_path(home)
    try:
        read_mail_store(home)
    except FileNotFoundError:
        return Result(
            "UNKNOWN",
            f"The index is current, but this process cannot see the Mail store at {store}, "
            "so whether it will keep syncing could not be determined",
            action=APPLE_MAIL_SERVING_FDA_FIX,
            feature_status="unknown",
            user_message=(
                "Mail search is answering from a current index, but this process cannot read "
                "your Mail folder, so Dex cannot confirm it will keep updating. If the same "
                "process refreshes the index, it needs Full Disk Access. " + APPLE_MAIL_SERVING_FDA_FIX
            ),
        )
    except OSError as error:
        return Result(
            "UNKNOWN",
            f"The index is current, but this process cannot read the Mail store at {store} "
            f"({_one_line(error)}), so whether it will keep syncing could not be determined",
            action=APPLE_MAIL_SERVING_FDA_FIX,
            feature_status="unknown",
            user_message=(
                "Mail search is answering from a current index, but this process cannot read "
                "your Mail folder, so Dex cannot confirm it will keep updating. If the same "
                "process refreshes the index, it needs Full Disk Access. " + APPLE_MAIL_SERVING_FDA_FIX
            ),
        )
    return None


def probe(context: Context) -> Result:
    """Prove the configured local FTS index can truthfully answer searches."""
    if not local_consent(context.home):
        return off_result()
    try:
        registration = _registration(context)
    except ValueError as error:
        detail = _one_line(error)
        return Result(
            "BROKEN",
            detail,
            action="Fix the malformed MCP JSON, then run /dex-doctor again.",
            feature_status="broken",
            user_message=f"Mail search configuration cannot be verified. {detail}",
        )
    if registration is None:
        return Result(
            "BROKEN",
            "Apple Mail is opted in locally, but no Mail search server is registered",
            action="Run /apple-mail-setup to finish local setup or disable Apple Mail.",
            feature_status="broken",
            user_message="Apple Mail is enabled locally but search is not connected. Run /apple-mail-setup.",
        )
    if not context.macos:
        return Result(
            "UNKNOWN",
            "An Apple Mail server is registered but its index can only be checked on macOS",
            feature_status="unknown",
        )
    if not context.cli_present:
        return Result(
            "BROKEN",
            "An Apple Mail server is registered but the apple-mail-mcp command is not installed, "
            "so mail search cannot work",
            action=f"Install the supported server with `{APPLE_MAIL_MCP_INSTALL}`, then run /apple-mail-setup.",
            feature_status="broken",
            user_message=(
                "Mail search is registered but the apple-mail-mcp command is missing. "
                f"Install the tested community release with `{APPLE_MAIL_MCP_INSTALL}`, "
                "then run /apple-mail-setup."
            ),
        )
    if not registration_has_watch(registration):
        return Result(
            "BROKEN",
            "Apple Mail search is registered without --watch, so the index only "
            "refreshes at start-up and then goes stale",
            action=APPLE_MAIL_WATCH_FIX,
            feature_status="broken",
            user_message=(
                "Mail search only refreshes when Dex starts, so newer mail goes missing. "
                + APPLE_MAIL_WATCH_FIX
            ),
        )
    try:
        settings = _settings(context, registration)
    except ValueError as error:
        detail = _one_line(error)
        return Result(
            "BROKEN",
            detail,
            action="Fix ~/.apple-mail-mcp/config.toml or the Apple Mail MCP environment, then run /dex-doctor again.",
            feature_status="broken",
            user_message=detail,
        )
    index = settings.path
    try:
        index_stat = index.stat()
        with index.open("rb") as handle:
            handle.read(1)
    except FileNotFoundError:
        return Result(
            "BROKEN",
            f"Apple Mail search has no index, so every mail search returns nothing (expected {index})",
            action=APPLE_MAIL_INDEX_BUILD_FIX,
            feature_status="broken",
            user_message="Mail search has never been built, so it silently returns nothing. "
            + APPLE_MAIL_INDEX_BUILD_FIX,
        )
    except OSError as error:
        detail = _one_line(error)
        return Result(
            "BROKEN",
            f"The Apple Mail search index at {index} could not be read: {detail}",
            action=APPLE_MAIL_INDEX_BUILD_FIX,
            feature_status="broken",
            user_message=("Mail search's index exists but this process cannot read it. " + APPLE_MAIL_INDEX_BUILD_FIX),
        )
    if index_stat.st_size == 0:
        return Result(
            "BROKEN",
            f"The Apple Mail search index at {index} is empty, so every mail search returns nothing",
            action=APPLE_MAIL_INDEX_BUILD_FIX,
            feature_status="broken",
            user_message="Mail search's index is empty, so it returns nothing. " + APPLE_MAIL_INDEX_BUILD_FIX,
        )
    permissions = _permissions_result(index)
    if permissions:
        return permissions
    try:
        email_count, required_syncs, newest_sync = _index_state(index)
    except (OSError, sqlite3.DatabaseError, ValueError) as error:
        detail = _one_line(error)
        return Result(
            "BROKEN",
            f"The Apple Mail search index at {index} is not usable: {detail}",
            action=APPLE_MAIL_INDEX_REBUILD_FIX,
            feature_status="broken",
            user_message="Mail search's local index is not usable. " + APPLE_MAIL_INDEX_REBUILD_FIX,
        )
    permissions = _permissions_result(index)
    if permissions:
        return permissions
    if email_count == 0:
        return Result(
            "BROKEN",
            f"The Apple Mail search index at {index} has its schema but contains no messages",
            action=APPLE_MAIL_INDEX_REBUILD_FIX,
            feature_status="broken",
            user_message="Mail search's local index contains no messages. " + APPLE_MAIL_INDEX_REBUILD_FIX,
        )
    try:
        age = _sync_age(context.now, newest_sync) if newest_sync else max(
            _sync_age(context.now, last_sync) for last_sync in required_syncs
        )
    except ValueError as error:
        detail = _one_line(error)
        return Result(
            "BROKEN",
            f"The Apple Mail search index at {index} is not usable: {detail}",
            action=APPLE_MAIL_INDEX_REBUILD_FIX,
            feature_status="broken",
            user_message="Mail search's local index is not usable. " + APPLE_MAIL_INDEX_REBUILD_FIX,
        )
    if age > settings.stale_after:
        allowed_hours = settings.stale_after.total_seconds() / 3600
        described_age = _describe_age(age)
        return Result(
            "BROKEN",
            f"The Apple Mail search index at {index} last synced {described_age}, beyond its configured {allowed_hours:g}-hour freshness limit",
            action=APPLE_MAIL_INDEX_BUILD_FIX,
            feature_status="broken",
            user_message=f"Mail search is running on an index last synced {described_age}, so recent mail may be invisible. "
            + APPLE_MAIL_INDEX_BUILD_FIX,
        )
    mail_store = _mail_store_result(context.home)
    if mail_store:
        return mail_store
    return Result(
        "OK",
        f"Apple Mail search is using {index} with {email_count} indexed message{'s' if email_count != 1 else ''}, last synced {_describe_age(age)}",
        feature_status="ok",
    )
