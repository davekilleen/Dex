"""Explicit page references on tasks.

Related Tasks on a meeting or person note must come from a real link
(wikilink, vault path, or Source field), not a shared word in the title.
"""

from __future__ import annotations

import re
from typing import Iterable

# People/ or Active/ paths, including an optional numbered PARA prefix
# (05-Areas/People/...). The lookbehind refuses a match in the middle of
# another path, so People/... is not pulled out of 05-Areas/People/... .
_TASK_PATH_REF_RE = re.compile(
    r"(?<![\w./-])"
    r"(?:\d{2}-[A-Za-z][\w-]*/)?"
    r"(?:People|Active)/[A-Za-z0-9_./-]+(?:\.md)?"
)
# Vault-relative .md paths. Same lookbehind so a shorter People/... .md
# path is not extracted from a longer PARA-prefixed path.
_TASK_MD_REF_RE = re.compile(
    r"(?<![\w./\[-])"
    r"([A-Za-z0-9_][A-Za-z0-9_/-]*\.md)"
    r"(?!\])"
)
_WINDOWS_DRIVE_REF_RE = re.compile(r"^[A-Za-z]:/")
# Wikilink target including a vault path. Heading and display alias are dropped.
_TASK_PAGE_WIKILINK_RE = re.compile(
    r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]+)?\]\]"
)


def extract_file_refs_from_task(task_line: str) -> list[str]:
    """Extract vault-relative file path references from a task line.

    Detects People/ and Active/ paths (with or without numbered PARA
    prefixes such as 05-Areas/People/...), plus other vault-relative
    .md paths. Matches are anchored so a shorter People/... fragment is
    not returned alongside the full 05-Areas/People/... path.
    """
    if not task_line:
        return []

    normalized = str(task_line).replace("\\", "/")
    refs = _TASK_PATH_REF_RE.findall(normalized)
    refs.extend(_TASK_MD_REF_RE.findall(normalized))

    unique: list[str] = []
    for ref in refs:
        if _WINDOWS_DRIVE_REF_RE.match(ref) or ref.startswith("/"):
            continue
        if any(other != ref and other.endswith("/" + ref) for other in refs):
            continue
        if ref not in unique:
            unique.append(ref)
    return unique


def normalize_page_ref(value: str) -> str:
    """Compare page refs leniently: slashes, case, aliases, trailing .md."""
    text = (value or "").strip().replace("\\", "/")
    if text.startswith("[[") and "]]" in text:
        text = text.split("[[", 1)[1].split("]]", 1)[0]
    text = text.split("|", 1)[0].split("#", 1)[0].strip()
    text = text.removeprefix("./")
    if text.casefold().endswith(".md"):
        text = text[:-3]
    return text.rstrip("/").casefold()


def page_ref_keys(value: str) -> set[str]:
    """Keys that count as an explicit link to this page.

    A wikilink, vault path, or Source field is a real link. A shared word
    in the title is not. ``Dave.md`` does not match ``Dave_Smith.md``.
    """
    normalised = normalize_page_ref(value)
    if not normalised:
        return set()
    name = normalised.rsplit("/", 1)[-1]
    keys = {normalised, name, name.replace("_", " "), name.replace(" ", "_")}
    return {key for key in keys if key}


def collect_task_page_refs(line: str, source: str | None = None) -> list[str]:
    """Paths, wikilinks, and Source values that can name a page."""
    refs: list[str] = []
    for haystack in (line, source):
        if not haystack:
            continue
        refs.extend(extract_file_refs_from_task(haystack))
        refs.extend(_TASK_PAGE_WIKILINK_RE.findall(haystack))
    if source:
        refs.append(source)
    return refs


def task_explicitly_references_page(
    line: str,
    page_path: str,
    *,
    source: str | None = None,
    extra_refs: Iterable[str] = (),
) -> bool:
    """True when the task links to ``page_path``, not merely mentions its name."""
    wanted = page_ref_keys(page_path)
    if not wanted:
        return False
    refs = collect_task_page_refs(line, source)
    refs.extend(ref for ref in extra_refs if ref)
    return any(page_ref_keys(ref) & wanted for ref in refs)
