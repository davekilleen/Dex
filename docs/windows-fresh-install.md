# Windows: install a fresh copy of Dex and keep your notes

Use this page if Dex on your Windows computer does any of these:

- the installer ends with **"Dex could not finish the last setup step"**;
- `/setup` asks its questions and then fails at the end;
- `/dex-update` cannot check for a new version.

You install a fresh copy of Dex, then copy your notes and settings into it. Your
old folder stays whole as a backup. Nothing on this page deletes anything.

## Check that this is your problem

These commands assume your folder is called `Dex` and sits in your home folder,
which is where Git Bash opens. If yours is somewhere else, change `~/Dex` and
`~/Dex-old` in every command on this page.

Open **Git Bash** and paste this:

```bash
if [ "$(tr -dc '\r' < ~/Dex/core/paths.py | wc -c)" -gt 0 ]; then
  echo "Follow this page."
else
  echo "This page will not help."
fi
```

If it says **"This page will not help."**, your copy was downloaded correctly and
something else is wrong. Use [Dex's help page](https://heydex.ai/help/) instead.

**There is one exception.** Open the file `package.json` in your Dex folder and
find the `"version"` line. If it is older than 1.97.23, follow this page whatever
the check says. Those versions could not finish installing on Windows, and an
update does not repair them.

## Steps

Allow about ten minutes. First close every app that has your Dex folder open,
such as Claude Code, Cursor or Obsidian. Then paste each command into **Git
Bash**.

### 1. Rename your old folder

```bash
mv -T ~/Dex ~/Dex-old
```

`Dex-old` is now your backup.

- If the command says **"Permission denied"** or **"busy"**, an app still has the
  folder open. Close it and try again.
- If it says **"Directory not empty"**, you already have a folder called
  `Dex-old`. Rename that one first.

### 2. Install a fresh copy

```bash
cd ~
git clone -c core.autocrlf=false --branch release --single-branch \
  https://github.com/davekilleen/dex.git Dex
cd Dex
bash ./install.sh
```

Wait for **"Dex is installed!"**. If it then asks whether to start Dex in Claude
Code now, type `n` and press Enter, because your notes are not in the new folder
yet. If it stops with an error, keep the message and
[report it](https://github.com/davekilleen/dex/issues) without posting anything
private. Your old folder is safe either way.

### 3. Copy your notes and settings across

Paste this whole block and press Enter:

```bash
(
  set -o pipefail
  cd ~/Dex-old || exit 1
  items=()
  for item in 00-Inbox 01-Quarter_Goals 02-Week_Priorities 03-Tasks 04-Projects \
    05-Areas 06-Resources 07-Archives CLAUDE-custom.md .env \
    System/user-profile.yaml System/pillars.yaml System/folder-paths.yaml \
    System/trusted-mcps.yaml System/knowledge-half-life.yaml System/credentials \
    System/Dex_Backlog.md System/Dex_Ideas.md System/usage_log.md \
    System/Session_Learnings System/Session_Memory System/Templates \
    System/integrations System/.onboarding-complete .claude/skills-custom \
    .claude/skills/*-custom .agents/skills/*-custom core/mcp-custom \
    core/mcp-premium; do
    if [ -e "$item" ]; then items+=("$item"); fi
  done
  if tar -cf - --exclude='06-Resources/Dex_System' "${items[@]}" | tar -xf - -C ~/Dex; then
    echo "Copied. Your old folder is untouched."
    for item in * .[!.]* System/* .claude/skills/*; do
      if [ -e "$item" ] && [ ! -e ~/Dex/"$item" ]; then echo "Only in Dex-old: $item"; fi
    done
  else
    echo "Some files were not copied. Your old folder is untouched."
  fi
)
```

It should say **"Copied. Your old folder is untouched."** If it says some files
were not copied, the lines above that message name them. Close any app that is
using them and paste the block again.

It may then list things that are **"Only in Dex-old"**. Look for folders, files or
skills that you made yourself, and copy each of those like this, with its name in
place of `Client work`:

```bash
cp -R ~/Dex-old/"Client work" ~/Dex/"Client work"
```

Leave the rest. They are pieces of Dex that the new version dropped, or optional
features that step 4 switches back on.

### 4. Open the fresh copy

Open the new `Dex` folder in Claude Code or Cursor, then:

- **If you had finished Dex's setup questions before,** type `/dex-doctor`. It
  switches your optional features back on to match your saved settings.
- **If setup never finished,** type `/setup`.

On Windows, `/dex-doctor` also says that Dex's history cannot be opened or needs
repair, and that it did not check file permissions. Those are known gaps in the
checkup, not faults in your new copy.

### 5. Check your notes, and keep the backup for a while

Open a few notes and your task list in the new folder. Keep `Dex-old` until you
are sure nothing is missing. Dex never deletes it.

## What is copied

| Yours | Where it lives |
| --- | --- |
| Notes, tasks, goals, projects, people and archives | the eight folders `00-Inbox` to `07-Archives` |
| Settings | `System/user-profile.yaml`, `System/pillars.yaml`, `System/folder-paths.yaml`, `System/trusted-mcps.yaml`, `System/knowledge-half-life.yaml` |
| Your own instructions to Dex | `CLAUDE-custom.md` |
| Keys and saved sign-ins | `.env`, `System/credentials` |
| Your own skills and connectors | `.claude/skills-custom`, any skill folder ending in `-custom`, `core/mcp-custom`, `core/mcp-premium` |
| Ideas, backlog, templates and what Dex has learned with you | `System/Dex_Ideas.md`, `System/Dex_Backlog.md`, `System/Templates`, `System/integrations`, `System/Session_Learnings`, `System/Session_Memory`, `System/usage_log.md` |
| The record that setup is finished | `System/.onboarding-complete` |

## What stays in the old folder

- **The list of tools your AI app connects to** (`.mcp.json`). The fresh copy
  writes its own. If you added a tool yourself, ask Dex to add it again. The old
  list is still in `Dex-old`.
- **Changes you made to Dex's own files,** such as a skill that came with Dex.
  The fresh copy has the released versions.
- **Other things you made,** such as a folder of your own. Step 3 names the ones
  at the top of your Dex folder, in `System` and among your skills.
- **Obsidian's window layout and plugins.** Set them up again in the new folder.
- **The saved history of your notes.** The new folder starts its own.

## Why this happens

Git for Windows, with its standard settings, rewrites the line endings of every
text file it downloads. Dex checks that its own files are exactly the ones that
were released, so a copy downloaded that way fails the check. An update cannot
repair it, because the part of Dex that runs updates is one of the rewritten
files.

`-c core.autocrlf=false` turns the rewriting off for this one download. It
changes nothing else on your computer.
