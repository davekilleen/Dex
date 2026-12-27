#!/usr/bin/env python3
"""
Migrate existing Dex vault to Obsidian wiki link format
Zero AI tokens - pure regex pattern matching
"""
import argparse
import os
import re
import subprocess
import sys
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.portable_contract import ContractViolation, resolve

try:
    from tqdm import tqdm
    HAS_TQDM = True
except ImportError:
    HAS_TQDM = False

BASE_DIR = Path(os.environ.get('VAULT_PATH', Path.cwd()))

# A link stops opening its note when a name inside it is rewritten, so existing
# links are set aside whole, the way .scripts/auto-link-people.cjs treats them.
# Link words may wrap over lines but never cross a blank one.
_LINE_WRAP = r'\n(?![ \t]*\n)'
_ESCAPED = r'\\(?:.|(?=\n))'
_LINK_WORDS = (
    rf'(?:[^\[\]\\\n]|{_LINE_WRAP}|{_ESCAPED}'
    rf'|\[(?:[^\[\]\\\n]|{_LINE_WRAP}|{_ESCAPED})*\])*'
)
# An address runs to its closing parenthesis, the end of the paragraph or the next
# address. A title such as "aka (Rita" leaves the parentheses unbalanced, and the
# addresses on both sides of it still need protecting.
_ADDRESS = (
    rf'\]\((?:<[^<>\n]*>)?'
    rf'(?:(?!\]\()[^()\\\n]|{_LINE_WRAP}|{_ESCAPED}|\([^()\n]*\))*'
)
_LINK_DEFINITION = re.compile(
    r'^[ \t>]*\[(?!\^)(?P<label>[^\[\]\n]+)\]:[ \t]*\n?[ \t]*'
    r'(?:<[^<>\n]*>|\S+)(?=[ \t]*$|[ \t]+["\'(])',
    re.MULTILINE,
)
_EXISTING_LINK = re.compile(
    rf'\[{_LINK_WORDS}(?:{_ADDRESS}|\]\[[^\[\]\n]*\](?!\())'
    # Words with brackets nested deeper than one level: still keep the address.
    rf'|{_ADDRESS}'
    r'|\[\[[^\[\]\n]+\]\]'
    r'|\b[A-Za-z][A-Za-z0-9+.-]{1,30}://[^\s<>\[\]|]+'
)
# Dex returns the checkbox text as the task title; adding wiki markup changes it.
_TASK_LINE = re.compile(r'^[ \t]*-[ \t]*\[[ bBsSxX/]\][^\n]*', re.MULTILINE)
_TASK_ANCHOR = re.compile(r'\^task-\d{8}-\d{3,}\b')
_PATH_CHAR = r'[^\s\x00<>\[\]`"\']'
_MARKDOWN_PATH = re.compile(rf'(?<!{_PATH_CHAR}){_PATH_CHAR}+\.md\b', re.IGNORECASE)
_BRACKETED_WORDS = re.compile(r'\[(?P<label>[^\[\]\n]+)\]')
# The NUL edges keep a name that touches a set-aside span at a word boundary.
_SET_ASIDE = re.compile('\0SET_ASIDE_(\\d+)\0')


def _entity_files(directory: Path):
    """Yield real entity pages, never the shipped folder placeholder."""
    if not directory.exists():
        return
    for entity_file in directory.rglob('*.md'):
        if entity_file.name.casefold() != 'readme.md':
            yield entity_file


def _is_migratable_markdown(path: Path) -> bool:
    """Only user-owned or seeded vault content may be rewritten."""
    if path.is_symlink():
        return False
    try:
        relative = path.relative_to(BASE_DIR).as_posix()
        resolution = resolve(relative)
    except (ContractViolation, ValueError):
        return False
    return not resolution.denied and resolution.ownership in {'seed', 'vault'}

# Build indices for smart conversion
def build_person_index() -> dict:
    """Build index of all person filenames"""
    people_dir = BASE_DIR / '05-Areas' / 'People'
    index = {}
    
    for person_file in _entity_files(people_dir):
        name = person_file.stem  # e.g., John_Doe
        rel_path = person_file.relative_to(BASE_DIR)
        index[name] = str(rel_path)
    
    return index

def build_project_index() -> dict:
    """Build index of all projects"""
    projects_dir = BASE_DIR / '04-Projects'
    index = {}
    
    for proj_file in _entity_files(projects_dir):
        name = proj_file.stem
        rel_path = proj_file.relative_to(BASE_DIR)
        index[name] = str(rel_path)
    
    return index

def build_company_index() -> dict:
    """Build index of all companies"""
    companies_dir = BASE_DIR / '05-Areas' / 'Companies'
    index = {}
    
    for comp_file in _entity_files(companies_dir):
        name = comp_file.stem
        rel_path = comp_file.relative_to(BASE_DIR)
        index[name] = str(rel_path)
    
    return index

def _normalize_label(label: str) -> str:
    """Markdown matches reference labels ignoring case and repeated spaces."""
    return ' '.join(label.split()).casefold()


def convert_references_in_file(content: str, person_idx: dict, 
                               project_idx: dict, company_idx: dict) -> Tuple[str, int]:
    """Convert plain text references to wiki links. Returns (new_content, num_changes)"""
    changes = 0
    
    # Skip fenced blocks, inline code spans and existing links.
    spans = []
    def set_aside(match):
        spans.append(match.group(0))
        return f"\0SET_ASIDE_{len(spans)-1}\0"
    
    content = re.sub(r'```.*?```', set_aside, content, flags=re.DOTALL)
    content = re.sub(
        r'(?P<ticks>`+).*?(?P=ticks)',
        set_aside,
        content,
        flags=re.DOTALL,
    )
    link_labels = {
        _normalize_label(match['label'])
        for match in _LINK_DEFINITION.finditer(content)
    }
    content = _LINK_DEFINITION.sub(set_aside, content)
    content = _EXISTING_LINK.sub(set_aside, content)
    if link_labels:
        content = _BRACKETED_WORDS.sub(
            lambda match: set_aside(match)
            if _normalize_label(match['label']) in link_labels
            else match.group(0),
            content,
        )
    
    content = _TASK_LINE.sub(set_aside, content)
    content = _TASK_ANCHOR.sub(set_aside, content)
    # Spaces are ambiguous in prose; actual page names let us protect them
    # without swallowing the surrounding words as part of the path.
    spaced_paths = set()
    for index in (person_idx, project_idx, company_idx):
        for path in index.values():
            canonical = path.replace('\\', '/')
            if ' ' in canonical:
                spaced_paths.update((canonical, canonical.replace('/', '\\'), canonical.rsplit('/', 1)[-1]))
    if spaced_paths:
        names = '|'.join(map(re.escape, sorted(spaced_paths, key=lambda path: (-len(path), path))))
        content = re.sub(rf'(?<![\w.-])(?:{names})\b', set_aside, content, flags=re.IGNORECASE)
    content = _MARKDOWN_PATH.sub(set_aside, content)

    for name in dict.fromkeys((*person_idx, *company_idx)):
        pattern = rf'(?<!\[\[)\b({re.escape(name)})\b(?!\]\])'
        content, count = re.subn(pattern, r'[[\1]]', content)
        changes += count

    # A link's words can hold a code span, so a restored span is restored in turn.
    def restore(text):
        return _SET_ASIDE.sub(lambda match: restore(spans[int(match[1])]), text)
    
    return restore(content), changes

def estimate_migration(files: List[Path]) -> str:
    """Estimate migration time"""
    num_files = len(files)
    est_seconds = num_files / 30  # ~30 files/sec
    
    if est_seconds < 60:
        return f"~{int(est_seconds)} seconds"
    else:
        minutes = int(est_seconds / 60)
        return f"~{minutes} minute{'s' if minutes > 1 else ''}"


def create_git_backup() -> tuple[str, bool]:
    """Capture the exact pre-migration state and return its commit plus creation flag."""
    add = subprocess.run(
        ['git', 'add', '-A'],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
    )
    if add.returncode != 0:
        raise RuntimeError(add.stderr.strip() or 'git could not stage the vault')

    staged = subprocess.run(
        ['git', 'diff', '--cached', '--quiet', '--'],
        cwd=BASE_DIR,
    )
    if staged.returncode not in (0, 1):
        raise RuntimeError('git could not verify the staged backup state')

    created = staged.returncode == 1
    if created:
        timestamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        commit = subprocess.run(
            ['git', 'commit', '-m', f'Backup before Obsidian migration - {timestamp}'],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
        )
        if commit.returncode != 0:
            raise RuntimeError(commit.stderr.strip() or commit.stdout.strip() or 'git could not create the backup commit')

    baseline = subprocess.run(
        ['git', 'rev-parse', 'HEAD'],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
    )
    if baseline.returncode != 0:
        raise RuntimeError(baseline.stderr.strip() or 'git could not identify the backup commit')
    return baseline.stdout.strip(), created

def migrate_vault(dry_run: bool = False, *, yes: bool = False) -> int:
    """Main migration function"""
    print("Dex Obsidian Migration\n" + "="*50)
    
    # Build indices
    print("Building indices...")
    person_idx = build_person_index()
    project_idx = build_project_index()
    company_idx = build_company_index()
    print(f"  Found {len(person_idx)} people")
    print(f"  Found {len(project_idx)} projects")
    print(f"  Found {len(company_idx)} companies")
    
    # Find all markdown files
    print("\nScanning vault...")
    md_files = [
        path for path in BASE_DIR.rglob('*.md')
        if _is_migratable_markdown(path)
    ]
    print(f"  Found {len(md_files)} markdown files")
    print(f"  Estimated time: {estimate_migration(md_files)}")
    
    if dry_run:
        print("\n[DRY RUN MODE] - No files will be modified")
    
    if not dry_run and not yes:
        if not sys.stdin.isatty():
            print("\nMigration stopped: confirmation required. Pass --yes only after approval.")
            return 1
        try:
            answer = input("\nProceed with migration? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer.strip().lower() not in {"y", "yes"}:
            print("\nMigration stopped: not confirmed. No files were changed.")
            return 1
    
    # Create backup via git
    backup_ref = None
    if not dry_run:
        print("\nCreating backup...")
        try:
            backup_ref, backup_created = create_git_backup()
        except (OSError, RuntimeError) as error:
            print(f"Migration stopped: backup failed; no notes were changed: {error}")
            return 1
        if backup_created:
            print(f"  Backup commit created: {backup_ref}")
        else:
            print(f"  No new commit needed; the vault was already captured at {backup_ref}")
    
    # Process files
    print("\nConverting files...")
    total_changes = 0
    files_modified = 0
    files_failed = 0
    
    iterator = tqdm(md_files, desc="Processing") if HAS_TQDM else md_files
    
    for md_file in iterator:
        try:
            content = md_file.read_text()
            new_content, changes = convert_references_in_file(
                content, person_idx, project_idx, company_idx
            )
            
            if changes > 0:
                if not dry_run:
                    md_file.write_text(new_content)
                files_modified += 1
                total_changes += changes
        except (OSError, UnicodeError) as error:
            files_failed += 1
            print(f"\nCould not process {md_file}: {error}")
    
    # Summary
    print("\n" + "="*50)
    if files_failed:
        print(f"Migration stopped with errors: {files_failed} files could not be processed.")
    elif not dry_run:
        print("Migration Complete!")
    print(f"  Files scanned: {len(md_files)}")
    print(f"  Files {'that would change' if dry_run else 'modified'}: {files_modified}")
    print(f"  Total conversions: {total_changes}")
    
    if not dry_run:
        print(f"\nBackup baseline: {backup_ref}")
        print(
            "To revert these changes without rewriting history: "
            f"git restore --source={backup_ref} --worktree -- ."
        )
        
        if sys.platform == "darwin" and not files_failed:
            # The migration has already finished; desktop notifications are optional.
            with suppress(OSError):
                subprocess.run([
                    'osascript', '-e',
                    f'display notification "{files_modified} files converted with wiki links" '
                    f'with title "Dex Obsidian Migration Complete" sound name "Glass"'
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        print("\n[DRY RUN] No files were modified.")

    return 1 if files_failed else 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Migrate Dex notes to Obsidian wiki links.")
    parser.add_argument('--dry-run', action='store_true', help="preview without changing files")
    parser.add_argument('--yes', action='store_true', help="apply after the vault owner has confirmed")
    args = parser.parse_args()
    raise SystemExit(migrate_vault(dry_run=args.dry_run, yes=args.yes))
