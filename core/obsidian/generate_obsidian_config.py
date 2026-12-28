#!/usr/bin/env python3
"""Generate Obsidian config optimized for Dex"""
import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.obsidian.preserve_config import write_obsidian_json

# No release may ship .obsidian/app.json. Dex 1.97.37 refuses every update that
# carries it once Obsidian has saved the file, so the list lives here instead.
DEX_FOLDERS_TO_HIDE = [
    "core/",
    "docs/",
    "packages/",
    "extensions/",
    "scripts/",
    "mcp-servers/",
    "node_modules/",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "DISTRIBUTION_READY.md",
    "LICENSE",
    "package.json",
    "package-lock.json",
    "pyproject.toml",
    "requirements.txt",
    "install.sh",
    "env.example",
]


def hide_dex_folders(vault_path: Path) -> None:
    """Add only the list of Dex's own files, for a folder that lost it."""
    backup = write_obsidian_json(
        vault_path / ".obsidian" / "app.json",
        {"userIgnoreFilters": DEX_FOLDERS_TO_HIDE},
    )
    print("✅ Obsidian will hide Dex's own files. Settings you already had are kept.")
    if backup is not None:
        print(f"   - Backup saved: {backup.name}")


def generate_config(vault_path: Path):
    """Generate .obsidian/ config files without wiping a user's settings."""
    obsidian_dir = vault_path / '.obsidian'
    obsidian_dir.mkdir(exist_ok=True)
    backups: list[str] = []

    def write(name: str, payload: dict) -> None:
        backup = write_obsidian_json(obsidian_dir / name, payload)
        if backup is not None:
            backups.append(backup.name)

    # App config
    write(
        "app.json",
        {
            "userIgnoreFilters": DEX_FOLDERS_TO_HIDE,
            "alwaysUpdateLinks": True,
            "newLinkFormat": "shortest",
            "useMarkdownLinks": False,
            "showFrontmatter": True,
            "foldHeading": True,
            "foldIndent": True,
            "showLineNumber": False,
            "spellcheck": True,
            "strictLineBreaks": False,
            "readableLineLength": True,
            "defaultViewMode": "preview",
        },
    )

    write(
        "appearance.json",
        {
            "baseFontSize": 16,
            "theme": "moonstone",
        },
    )

    write(
        "hotkeys.json",
        {
            "graph:open": [{"modifiers": ["Mod"], "key": "g"}],
            "command-palette:open": [{"modifiers": ["Mod", "Shift"], "key": "p"}],
            "switcher:open": [{"modifiers": ["Mod"], "key": "o"}],
            "backlink:toggle-backlinks-in-document": [
                {"modifiers": ["Mod", "Shift"], "key": "b"}
            ],
        },
    )

    write(
        "workspace.json",
        {
            "main": {
                "id": "dex-main",
                "type": "split",
                "children": [
                    {
                        "id": "dex-editor",
                        "type": "leaf",
                        "state": {
                            "type": "markdown",
                            "state": {
                                "file": "README.md",
                                "mode": "preview",
                            },
                        },
                    }
                ],
            },
            "left": {
                "id": "dex-left",
                "type": "split",
                "children": [
                    {
                        "id": "file-explorer",
                        "type": "leaf",
                        "state": {"type": "file-explorer"},
                    }
                ],
                "collapsed": False,
            },
            "right": {
                "id": "dex-right",
                "type": "split",
                "children": [
                    {
                        "id": "backlinks",
                        "type": "leaf",
                        "state": {"type": "backlink"},
                    }
                ],
                "collapsed": True,
            },
        },
    )

    print("✅ Obsidian config generated")
    print("   - Existing settings kept or merged")
    print("   - Keyboard shortcuts configured")
    print("   - Default workspace layout")
    if backups:
        print("   - Backup saved: " + ", ".join(backups))


if __name__ == '__main__':
    import os
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hide-dex-folders",
        action="store_true",
        help="only hide Dex's own files in Obsidian; change no other setting",
    )
    args = parser.parse_args()
    vault_path = Path(os.environ.get('VAULT_PATH', Path.cwd()))
    if args.hide_dex_folders:
        hide_dex_folders(vault_path)
    else:
        generate_config(vault_path)
