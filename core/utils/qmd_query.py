"""
QMD Semantic Search Utility — Shared Query Interface

Provides vault-wide search that uses QMD (semantic: BM25 + vectors + LLM reranking)
when available, falling back to grep when QMD is not installed.

Every skill and MCP server that searches vault content should use this utility.
One place for availability checks, fallback logic, error handling, and result normalization.

Usage:
    from core.utils.qmd_query import vault_search, is_qmd_available

    # Semantic if QMD available, grep fallback if not
    results = vault_search("customer retention strategies")
    # Returns: [{"path": "...", "score": 0.85, "snippet": "...", "source": "qmd"}]

    # Check availability (cached, <1ms after first call)
    if is_qmd_available():
        print("Semantic search active")

    # Explicit grep fallback pattern for domain-specific searches
    results = vault_search(
        "customer retention",
        fallback_grep="retention|churn|cancel|NPS",
    )
"""

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from time import monotonic
from typing import Optional

from .windows_job import WindowsJob

logger = logging.getLogger(__name__)

QMD_AVAILABILITY_TIMEOUT_SECONDS = 5
QMD_SEARCH_TIMEOUT_SECONDS = 30
QMD_MODEL_CHECK_TIMEOUT_SECONDS = 10

QMD_SETUP_UNFINISHED = (
    "Semantic search isn't finished setting up, so this answer does not use it. "
    "Run /enable-semantic-search to finish."
)

# ---------------------------------------------------------------------------
# QMD Binary Discovery (shared with qmd_indexer.py)
# ---------------------------------------------------------------------------

_qmd_path: Optional[str | bool] = None


def _find_qmd() -> Optional[str]:
    """Find the qmd binary, checking common install locations. Result is cached."""
    global _qmd_path
    if _qmd_path is not None:
        return _qmd_path if _qmd_path else None

    path = shutil.which("qmd")
    if path:
        _qmd_path = path
        return path

    home = Path.home()
    candidates = [
        home / ".bun" / "bin" / "qmd",
        home / ".local" / "bin" / "qmd",
        Path("/usr/local/bin/qmd"),
        Path("/opt/homebrew/bin/qmd"),
    ]
    for candidate in candidates:
        if candidate.exists():
            _qmd_path = str(candidate)
            return _qmd_path

    _qmd_path = False
    return None


# ---------------------------------------------------------------------------
# Running QMD
# ---------------------------------------------------------------------------


def run_qmd(
    command: list[str], *, timeout: float, deadline: float | None = None, **kwargs
) -> subprocess.CompletedProcess:
    """``subprocess.run`` for qmd that leaves nothing running when it gives up.

    ``qmd`` is a launcher that starts another process to do the work, so killing
    only the process we started leaves the real search running. On macOS and
    Linux it gets its own process group, on Windows its own job object, and
    everything in it is killed. A series of calls can share a monotonic deadline
    so a slow search does not cost a full timeout per skill or collection.
    """
    if deadline is not None:
        timeout = min(timeout, deadline - monotonic())
        if timeout <= 0:
            raise subprocess.TimeoutExpired(command, 0)
    if os.name == "nt":
        return _run_qmd_windows(command, timeout=timeout, **kwargs)

    with subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        **kwargs,
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except BaseException:
            # Also on Ctrl-C: the new group no longer receives the terminal's signal.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                # macOS can refuse killpg while the group is being reaped.
                process.kill()
            raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def _run_qmd_windows(command: list[str], *, timeout: float, **kwargs) -> subprocess.CompletedProcess:
    with (
        WindowsJob() as job,
        job.popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs) as process,
    ):
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except BaseException:
            # The whole job first: reading to the end of the output, which lets
            # communicate()'s reader threads finish, waits for every process
            # that still holds the pipes.
            job.terminate()
            process.communicate()
            raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


# ---------------------------------------------------------------------------
# Availability Check
# ---------------------------------------------------------------------------

_qmd_available: Optional[bool] = None


def is_qmd_available() -> bool:
    """
    Check if QMD is installed and has indexed collections.
    Result is cached for the lifetime of the process.
    """
    global _qmd_available
    if _qmd_available is not None:
        return _qmd_available

    qmd = _find_qmd()
    if not qmd:
        _qmd_available = False
        return False

    try:
        result = run_qmd([qmd, "status"], text=True, timeout=QMD_AVAILABILITY_TIMEOUT_SECONDS)
        _qmd_available = result.returncode == 0
    except (subprocess.TimeoutExpired, Exception):
        _qmd_available = False

    return _qmd_available


def reset_cache():
    """Reset cached availability state. Useful after install/uninstall."""
    global _qmd_path, _qmd_available, _qmd_models_complete
    _qmd_path = None
    _qmd_available = None
    _qmd_models_complete = False


# ---------------------------------------------------------------------------
# Model Check
# ---------------------------------------------------------------------------

# What each kind of model is for, as `qmd doctor` names it, with the setting that
# replaces it and the default. The defaults serve only releases before 2.5, which
# have no `doctor`; they were the same from 1.0 on.
_QMD_MODELS = {
    "embedding": (
        "QMD_EMBED_MODEL",
        "hf:ggml-org/embeddinggemma-300M-GGUF/embeddinggemma-300M-Q8_0.gguf",
    ),
    "generation": (
        "QMD_GENERATE_MODEL",
        "hf:tobil/qmd-query-expansion-1.7B-gguf/qmd-query-expansion-1.7B-q4_k_m.gguf",
    ),
    "reranking": (
        "QMD_RERANK_MODEL",
        "hf:ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF/qwen3-reranker-0.6b-q8_0.gguf",
    ),
}
_KIND = "(?:" + "|".join(_QMD_MODELS) + ")"
# "generation: hf:user/repo/file.gguf", or "embedding+generation: ..." when shared
_QMD_ABSENT_MODEL = re.compile(rf"\b({_KIND}(?:\+{_KIND})*): (.+?)(?=; |\. Next:| \()")

# Only a complete set is remembered, so finishing setup needs no restart.
_qmd_models_complete = False


def no_download_env() -> dict[str, str]:
    """Environment in which qmd uses the models it has and can fetch no other.

    The model check decides whether to start qmd at all. This covers what the
    check can miss, such as a file with the right name from another repository.
    """
    nowhere = "http://127.0.0.1:9/"
    return {**os.environ, "HF_ENDPOINT": nowhere, "MODEL_ENDPOINT": nowhere}


def missing_qmd_models() -> set[str]:
    """Kinds of model qmd would have to download; all of them if it cannot be told."""
    missing = known_missing_qmd_models()
    return set(_QMD_MODELS) if missing is None else missing


def known_missing_qmd_models() -> Optional[set[str]]:
    """Kinds of model qmd would have to download, or None if it cannot be told."""
    global _qmd_models_complete
    if _qmd_models_complete:
        return set()
    qmd = _find_qmd()
    if not qmd:
        return None
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            # On the real index `doctor` also re-embeds a few notes, which loads
            # the embedding model or downloads it. An empty index has none.
            result = run_qmd(
                [qmd, "doctor"],
                encoding="utf-8",
                errors="replace",
                timeout=QMD_MODEL_CHECK_TIMEOUT_SECONDS,
                env={
                    **no_download_env(),
                    "INDEX_PATH": str(Path(scratch) / "index.sqlite"),
                    "QMD_DOCTOR_DEVICE_PROBE": "0",
                },
            )
    except (OSError, subprocess.SubprocessError) as e:
        logger.debug(f"qmd model check error: {e}")
        return None

    missing = _missing_from_report(result.stdout)
    if missing is None and "Unknown command" in result.stderr:
        missing = {
            kind
            for kind, (setting, default) in _QMD_MODELS.items()
            if not _model_file_exists(os.environ.get(setting) or default)
        }
    if missing is None:
        return None
    _qmd_models_complete = not missing
    return missing


def _missing_from_report(report: str) -> Optional[set[str]]:
    """Read the "model cache" line of `qmd doctor`, or None when it says nothing usable."""
    line = next((line for line in report.splitlines() if " model cache: " in line), "")
    if "downloaded and valid GGUF" in line:
        return set()
    absent = _QMD_ABSENT_MODEL.findall(line)
    if not absent:
        return None
    # `doctor` looks for a file named like the end of the setting, so it reports a
    # model set as "hf:user/repo:quant" as missing even when it is there.
    return {
        kind
        for kinds, model in absent
        if not (re.fullmatch(r"hf:[^/]+/[^/]+", model) and _model_file_exists(model))
        for kind in kinds.split("+")
    }


def _model_file_exists(model: str) -> bool:
    """Whether the file for a qmd model setting is on this computer."""
    if not model.startswith("hf:"):
        return Path(model).is_file()
    user, repo, *file = model.removeprefix("hf:").split("/")
    if file:
        start, end = "hf_", file[-1]
    else:
        repo, _, quant = repo.partition(":")
        start, end = f"hf_{user}_{re.sub('-gguf$', '', repo, flags=re.IGNORECASE)}", f"{quant}.gguf"
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "qmd" / "models"
    names = [path.name.lower() for path in cache.iterdir()] if cache.is_dir() else []
    return any(name.startswith(start.lower()) and name.endswith(end.lower()) for name in names)


# ---------------------------------------------------------------------------
# QMD Search (Semantic)
# ---------------------------------------------------------------------------


def _qmd_search(
    query: str,
    limit: int = 10,
    search_type: str = "query",
    *,
    deadline: float | None = None,
) -> list[dict]:
    """
    Run a QMD search via CLI and parse results.

    search_type:
        "query"   — hybrid (BM25 + vectors + LLM reranking) [default, best quality]
        "search"  — keyword only (BM25)
        "vsearch" — vector only (embedding similarity)
    """
    qmd = _find_qmd()
    if not qmd:
        return []
    if search_type != "search" and missing_qmd_models():
        logger.info("QMD search skipped: its models are not downloaded")
        return []

    try:
        # qmd takes unknown flags as search words instead of rejecting them, so a
        # wrong flag silently empties the results. "--json" rather than "--format
        # json": releases before 2.5.3 only know the short form, and 2.9 keeps it.
        cmd = [qmd, search_type, query, "-n", str(limit), "--json"]

        result = run_qmd(
            cmd,
            text=True,
            timeout=QMD_SEARCH_TIMEOUT_SECONDS,
            deadline=deadline,
            env=no_download_env(),
        )

        if result.returncode != 0:
            logger.debug(f"qmd {search_type} failed: {result.stderr.strip()}")
            return []

        return _parse_qmd_output(result.stdout)

    except subprocess.TimeoutExpired:
        logger.warning(f"QMD {search_type} timed out for query: {query[:50]}")
        return []
    except Exception as e:
        logger.debug(f"QMD {search_type} error: {e}")
        return []


# Line-range header qmd puts above each snippet: "@@ -4,4 @@ (3 before, 1 after)"
_QMD_SNIPPET_HEADER = re.compile(r"\A@@ [^\n]*(?:\n|\Z)")


def _parse_qmd_output(output: str) -> list[dict]:
    """Turn the array printed by ``qmd ... --json`` into normalized result dicts."""
    if not output.strip():
        return []

    return [
        {
            "path": item["file"],
            "score": float(item["score"]),
            "snippet": _QMD_SNIPPET_HEADER.sub("", item.get("snippet", "")).strip()[:500],
            "source": "qmd",
        }
        for item in json.loads(output)
    ]


def _qmd_collection_root(name: str, *, deadline: float | None = None) -> Optional[Path]:
    """The folder a qmd collection indexes, or None when qmd cannot say."""
    qmd = _find_qmd()
    if not qmd:
        return None
    try:
        result = run_qmd(
            [qmd, "collection", "show", name],
            text=True,
            timeout=QMD_AVAILABILITY_TIMEOUT_SECONDS,
            deadline=deadline,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        logger.debug(f"qmd collection show error: {e}")
        return None
    match = re.search(r"^\s*Path:\s*(.+?)\s*$", result.stdout, re.MULTILINE)
    return Path(match.group(1)) if result.returncode == 0 and match else None


def locate_qmd_results(
    results: list[dict], *, deadline: float | None = None
) -> Iterator[tuple[Path, dict]]:
    """Pair each qmd result with the file it came from, dropping any qmd cannot place.

    A result's address is ``qmd://<collection>/<file>``. The collection's name is
    the user's choice and says nothing about which folder it indexes, so only
    qmd can tell where the file is. Grep fallback results are left out.

    Lazy because each new collection costs a qmd call: a caller that stops early
    pays only for the collections it reached.
    """
    roots: dict[str, Optional[Path]] = {}
    for result in results:
        address = result.get("path", "")
        if not isinstance(address, str) or not address.startswith("qmd://"):
            continue
        collection, _, relative = address.removeprefix("qmd://").partition("/")
        if collection not in roots:
            roots[collection] = _qmd_collection_root(collection, deadline=deadline)
        root = roots[collection]
        if root is not None:
            yield root / relative, result


# ---------------------------------------------------------------------------
# Grep Fallback
# ---------------------------------------------------------------------------


def _resolve_vault_path() -> str:
    """Resolve the vault path from environment or common locations."""
    vault_path = os.environ.get("VAULT_PATH", "")
    if vault_path and os.path.isdir(vault_path):
        return vault_path

    cwd = Path.cwd()

    # Walk up to find a Dex vault root (has System/pillars.yaml)
    for parent in [cwd] + list(cwd.parents):
        if (parent / "System" / "pillars.yaml").exists():
            return str(parent)

    # Check common locations
    home = Path.home()
    for name in ["Dex", "Dex", "dex-vault"]:
        candidate = home / name
        if candidate.exists() and (candidate / "System").exists():
            return str(candidate)

    return str(cwd)


def _as_glob_list(glob_pattern: str | list[str] | tuple[str, ...]) -> list[str]:
    """Accept one glob or several; empty input keeps the all-markdown default."""
    if isinstance(glob_pattern, (list, tuple)):
        globs = [str(item).strip() for item in glob_pattern if str(item).strip()]
        return globs or ["**/*.md"]
    text = str(glob_pattern or "").strip()
    return [text] if text else ["**/*.md"]


def _starstar_match(posix: str, pattern: str) -> bool:
    """Match a vault-relative path where ``**`` means zero or more folders."""
    regex_parts = ["^"]
    index = 0
    while index < len(pattern):
        if pattern.startswith("**", index):
            if index + 2 < len(pattern) and pattern[index + 2] == "/":
                regex_parts.append("(?:.*/)?")
                index += 3
            else:
                regex_parts.append(".*")
                index += 2
            continue
        char = pattern[index]
        if char == "*":
            regex_parts.append("[^/]*")
        elif char == "?":
            regex_parts.append("[^/]")
        else:
            regex_parts.append(re.escape(char))
        index += 1
    regex_parts.append("$")
    return re.fullmatch("".join(regex_parts), posix) is not None


def _path_matches_glob(posix: str, glob_item: str) -> bool:
    pattern = glob_item.replace("\\", "/")
    full_match = getattr(PurePosixPath(posix), "full_match", None)
    if callable(full_match):
        try:
            return bool(full_match(pattern))
        except ValueError:
            pass
    return _starstar_match(posix, pattern)


def _path_matches_any_glob(filepath: str, vault_path: str, globs: list[str]) -> bool:
    """Keep grep-without-rg results inside the requested globs."""
    try:
        relative = Path(filepath).resolve().relative_to(Path(vault_path).resolve())
    except ValueError:
        relative = Path(filepath)
    posix = relative.as_posix()
    return any(_path_matches_glob(posix, glob_item) for glob_item in globs)


def _grep_fallback(
    query: str,
    vault_path: str,
    glob_pattern: str | list[str] | tuple[str, ...] = "**/*.md",
    grep_pattern: Optional[str] = None,
    limit: int = 10,
) -> list[dict]:
    """Fall back to ripgrep/grep when QMD is not available."""
    results = []

    # Build grep pattern from query words if not provided
    if not grep_pattern:
        words = [w for w in query.lower().split() if len(w) > 2]
        if not words:
            return []
        grep_pattern = "|".join(re.escape(w) for w in words)

    if not grep_pattern:
        return []

    globs = _as_glob_list(glob_pattern)

    try:
        rg = shutil.which("rg")
        files: list[str] = []
        seen: set[str] = set()
        # One original rg/grep invocation per glob. Several --glob flags are
        # OR-ed, but matching is relative to the process cwd, so PARA trees at
        # different depths miss when passed together against an absolute vault.
        for glob_item in globs:
            if rg:
                cmd = [
                    rg, "-i", "-l",
                    "--glob", glob_item,
                    "-m", "1",
                    grep_pattern,
                    vault_path,
                ]
            else:
                cmd = [
                    "grep", "-r", "-i", "-l",
                    "--include=*.md",
                    "-E", grep_pattern,
                    vault_path,
                ]
            result = subprocess.run(
                cmd,
                cwd=vault_path,
                capture_output=True,
                text=True,
                timeout=10,
            )
            for filepath in (f.strip() for f in result.stdout.strip().split("\n") if f.strip()):
                if filepath in seen:
                    continue
                if not rg and not _path_matches_any_glob(filepath, vault_path, [glob_item]):
                    continue
                seen.add(filepath)
                files.append(filepath)

        for i, filepath in enumerate(files[:limit]):
            snippet = _extract_snippet(filepath, grep_pattern)
            results.append({
                "path": filepath,
                "score": max(0.1, 1.0 - (i * 0.08)),
                "snippet": snippet,
                "source": "grep",
            })

    except (subprocess.TimeoutExpired, Exception) as e:
        logger.debug(f"Grep fallback error: {e}")

    return results


def _extract_snippet(filepath: str, pattern: str, max_chars: int = 200) -> str:
    """Extract a relevant snippet from a file around the first pattern match."""
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()

        match = re.search(pattern, content, re.IGNORECASE)
        if match:
            start = max(0, match.start() - 60)
            end = min(len(content), match.end() + max_chars)
            snippet = content[start:end].strip()
            if start > 0:
                snippet = "..." + snippet
            if end < len(content):
                snippet = snippet + "..."
            return snippet

        return content[:max_chars].strip() + ("..." if len(content) > max_chars else "")
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def vault_search(
    query: str,
    limit: int = 10,
    min_score: float = 0.0,
    search_type: str = "query",
    fallback_glob: str | list[str] | tuple[str, ...] | None = "**/*.md",
    fallback_grep: Optional[str] = None,
    *,
    deadline: float | None = None,
) -> list[dict]:
    """
    Search vault content. Semantic (QMD) when available, grep fallback when not.

    Args:
        query:          Natural language search query
        limit:          Maximum results to return
        min_score:      Minimum relevance score (0.0 to 1.0). Only applied to QMD results.
        search_type:    QMD mode — "query" (hybrid), "search" (keyword), "vsearch" (vector)
        fallback_glob:  One glob or several for grep fallback file matching, or None to skip grep
        fallback_grep:  Explicit regex for grep fallback. Auto-generated from query if None.
        deadline:       Monotonic deadline for the qmd search, not for grep.

    Returns:
        List of dicts: [{"path": str, "score": float, "snippet": str, "source": "qmd"|"grep"}]
        Sorted by score descending. Empty list if nothing found.
    """
    # Try QMD first (semantic: BM25 + vectors + LLM reranking)
    if is_qmd_available():
        results = _qmd_search(query, limit=limit, search_type=search_type, deadline=deadline)
        if results:
            if min_score > 0:
                results = [r for r in results if r.get("score", 0) >= min_score]
            results.sort(key=lambda r: r.get("score", 0), reverse=True)
            return results[:limit]
        if fallback_glob is not None:
            logger.debug(f"QMD returned no results for '{query[:50]}', falling back to grep")
    if fallback_glob is None:
        return []

    vault_path = _resolve_vault_path()
    return _grep_fallback(
        query=query,
        vault_path=vault_path,
        glob_pattern=fallback_glob,
        grep_pattern=fallback_grep,
        limit=limit,
    )


def vault_search_multi(
    queries: list[str],
    limit_per_query: int = 5,
    deduplicate: bool = True,
    **kwargs,
) -> list[dict]:
    """
    Run multiple search queries and merge results. Useful for meeting prep
    (search topic + each attendee) or triage (match against multiple goals).

    Args:
        queries:          List of search queries
        limit_per_query:  Max results per individual query
        deduplicate:      Remove duplicate paths, keeping highest score
        **kwargs:         Passed through to vault_search()

    Returns:
        Merged, deduplicated, score-sorted list of results.
    """
    all_results: list[dict] = []
    seen_paths: dict[str, float] = {}

    for query in queries:
        results = vault_search(query, limit=limit_per_query, **kwargs)
        for r in results:
            path = r.get("path", "")
            score = r.get("score", 0)

            if deduplicate and path in seen_paths:
                if score <= seen_paths[path]:
                    continue
                # Remove old lower-score entry
                all_results = [x for x in all_results if x.get("path") != path]

            seen_paths[path] = score
            all_results.append(r)

    all_results.sort(key=lambda r: r.get("score", 0), reverse=True)
    return all_results
