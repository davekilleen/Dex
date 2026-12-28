
# Changelog

All notable changes to Dex will be documented in this file.

**For users:** Each entry explains what was frustrating before, what's different now, and why you'll care.

---

## Unreleased

### Setup no longer adds Dex to a folder with its own Git history

If you set Dex up in a notes folder that you already back up with Git, setup
copied its files in, failed near the end, and left them mixed into your backup.

**What this fixes for you:**

* **Setup stops before it starts.** In a folder with its own Git history, or
  inside a larger Git repository, Dex says why and changes nothing.
* **You are told what to do instead.** Set Dex up in a new empty folder.

A new install and `/dex-update` work as before. The installer now also stops in
a Dex download that has your own commits in it, or an unfinished setup. It needs
a connection to check a downloaded copy against the official one. A folder where
setup already stopped partway is not repaired by this change.

---

## [1.97.39] — Obsidian mode links names written with spaces, updates go through after Obsidian saves its settings, lost CLAUDE.md lines come back, and many repairs (2026-12-28)

### Dex gives back the lines an older update took out of CLAUDE.md

If you had typed your own instructions into the CLAUDE.md file, outside the
section marked as yours, updating from an older version of Dex could replace the
file and leave them out. Dex said nothing.

**What this fixes for you:**

* **Dex tells you.** After you update, or the next time you start a session, Dex
  shows you the lines that went missing. This includes folders that updated a
  while ago and still have the copy Dex saved.
* **You decide.** Say yes and Dex adds them to your own instructions, where
  updates keep them. Say no and it stops asking. The saved copy stays put.

### The full checkup finishes on slower Windows computers

On a slow Windows computer, Dex's full checkup could give up before it had
looked at anything, and report that the checkup itself had failed.

**What this fixes for you:**

* **Less waiting inside the checkup.** It now prepares its working copy of Dex
  once, not once for every check.
* **Checks get their time to run.** Preparing that copy no longer eats into the
  few seconds each check is allowed.

### Dex updates again after Obsidian has saved its settings

On Dex 1.97.37, once Obsidian had saved its settings in your Dex folder, Dex
refused your yes to every update. The only way through was to move a settings
file out of the folder by hand.

**What this fixes for you:**

* **The update goes through on its own.** There is no file to move any more.
* **Your Obsidian settings stay exactly as they were.** Dex updates no longer
  touch them.

**If you never changed an Obsidian setting:** Dex used to put its own list there,
so its files stayed out of Obsidian's search and graph. Updating can remove that
list. If it does, Dex tells you after the update and gives you the one step that
brings it back. In a new Dex folder, saying yes to the Obsidian settings in
`/dex-obsidian-setup` hides Dex's files.

### Obsidian mode links the names you actually write

Turning on Obsidian mode only linked a person or company if your note spelled
the name with an underscore, the way the page's file is named. A note that said
Priya Nair was left alone, so most folders gained few links or none.

**What this fixes for you:**

* **Names with spaces become links.** Priya Nair now opens that page, and your
  note still reads Priya Nair. Company names work the same way.
* **Longer names are not mistaken for shorter ones.** Priya Nair-Smith is not
  linked to Priya Nair's page.
* **What Dex reads stays as written.** Headings and the details at the top of a
  page are left alone, along with your task names.

If you already turned on Obsidian mode, run `/dex-obsidian-setup` again after you
update to add the missing links.

**Running setup again does not repair a page that 1.97.38 already changed.** It
could add `[[ ]]` marks to the block of details at the very top of a company
page, a person page or a meeting note, and Dex may then be unable to read those
details. Dex saved a copy of your notes before converting, so the block can
usually be put back. Paste this to Dex:

> When Obsidian mode was turned on, [[ ]] marks may have been added to the block
> of details at the very top of some of my pages. Find those pages. Compare only
> that top block with the same block in every saved copy called "Backup before
> Obsidian migration", including the oldest one. If the added marks are the only
> difference from a saved copy, put that saved block back and change nothing else
> on the page. Otherwise leave the page alone and tell me. Show me the list and
> wait for my yes before changing anything.

Dex leaves a page alone if you have changed its block since, or if it has no
saved copy. Marks further down a page, such as in a heading, stay as they are.

### Your pictures show up in the pages Dex builds

When Dex built an interactive page that used pictures saved with the page's own
files, every one of them appeared as a broken picture.

**What this fixes for you:**

* **Pictures are there when you open the page.** Photos, logos and drawings are
  now stored inside the finished page, so they also show when you share it as a
  single file.

### Interactive pages and improvement plans finish without a hitch

Asking Dex to build an interactive page could end with nothing to open, and
saving a plan from `/dex-improve` started with a failed attempt.

**What this fixes for you:**

* **Interactive pages get built.** A recent change in one of the tools Dex uses
  stopped the last step. Dex now uses a version that works.
* **Improvement plans save the first time.** `/dex-improve` puts them in your
  Dex System folder under Resources, instead of trying a new folder that Dex
  itself does not allow.

### Dex installs on Windows with the standard Git settings

On Windows, Git changes text files slightly as it downloads them, unless it is
told not to. Dex checks its own files against the originals, so after a normal
download it no longer recognised them. The installer stopped at its last step,
and setup could not be completed.

**What this fixes for you:**

* **Every way of installing Dex on Windows now finishes.** Dex tells Git to
  leave Dex's own files alone, so the install command on heydex.ai works as it
  is written, and so do Dex's own installers. You do not need to change any
  setting on your computer.
* **Your notes and your Git settings stay yours.** The new instruction covers
  only the files that belong to Dex. It does not touch your notes, your custom
  skills or how Git works in your other folders.

If your copy of Dex is already stuck this way, updating cannot repair it. You
need a fresh copy.

### A slow computer no longer makes healthy tools look broken in the deep health check

When your computer was busy or slow during the deep scan in `/dex-doctor`, the
scan could use up its time limit part-way through Dex's built-in tools and call
every remaining tool broken, even though it had never tried them.

**What this fixes for you:**

* **Every built-in tool gets a fair turn faster.** The scan now starts up to
  three of Dex's built-in tools at a time in its throwaway test copy instead of
  waiting on all twelve one after another, so a busy computer finishes the tool
  check in a fraction of the time.
* **Untried tools are never called broken.** If your computer is so overloaded
  that time still runs out before a tool starts — or before its startup check
  gets its full turn — the scan marks that tool "couldn't check" and says
  plainly that the checkup ran out of time.
* **The rest of the deep scan still finishes.** Running out of time on the tool
  startup test no longer cuts off the checks that come after it or faults the
  health check itself.

### The deep health check works when your Dex folder is reached through a folder shortcut

If your Dex folder — or your home folder above it, such as one kept on a second
drive — is reached through a shortcut-style linked folder, the deep scan in
`/dex-doctor` refused to test any of Dex's built-in tools and said their files
were not in your Dex folder.

**What this fixes for you:**

* **Your built-in tools get a real startup test.** When your Dex folder is
  reached through a linked folder, `/dex-doctor` now starts each built-in tool in
  its throwaway test copy and tells you whether it works, just as it does in any
  other folder.
* **The scan notices a missing Task Manager there too.** If your chat app started
  Dex's tools through the linked folder but left out Task Manager, the scan now
  says so. It stays quiet when Task Manager is running.
* **Links further inside Dex are still refused.** If a tool is listed through a
  link inside your Dex folder, the scan does not start it, and now says that a
  link is why.

### Dex no longer says Task Manager never started when it did

Dex warns you when your chat app starts some of Dex's tools but leaves out Task
Manager, and tells you to start a new session. The warning was too easy to set
off. Another program with one of Dex's files open was enough, and so was a second
Dex folder in use on the same computer. It could appear at the start of a
session and in `/dex-doctor` when nothing was wrong.

**What this fixes for you:**

* **The warning appears only when it is true.** Dex now looks for this folder's
  own tools actually running. A program that only has one of Dex's files open no
  longer counts, and neither do the tools of another Dex folder.
* **A second Dex folder no longer hides a real problem.** If the chat app did
  leave out Task Manager in this folder, Dex says so even while another Dex
  folder has its own Task Manager running. Before, that kept the warning quiet.
* **The fix for a true warning has not changed.** Dex still cannot start Task
  Manager for you. Start a new session.

### The deep health check can give you an all-clear

The deep scan in `/dex-doctor` sums up its test of your tasks and connections in
one line. That line always read "couldn't check", even when everything was fine.
Two of Dex's own connections were never tried, and every tool you had added
yourself counted against it.

**What this fixes for you:**

* **A healthy Dex now says so.** When your tasks and every connection Dex comes
  with pass, the line reads as healthy.
* **Pipedrive and the update checker get a real test.** The scan starts them in
  the throwaway copy, like Dex's other connections, and names either one if it
  will not start.
* **Tools you added yourself are listed as skipped.** Dex does not start other
  people's programs, so the scan names each one it left alone and says why. They
  no longer turn the whole line into "couldn't check".
* **"Couldn't check" now points at something.** You see it when Dex should have
  been able to test one of its own connections and could not, for example when
  its program files no longer match the version you installed.

### New Dex folders no longer list a broken Slack tool

Every new Dex folder came with a Slack tool already on its list. It needed
settings that Dex never mentioned, so Claude Code showed it as failed in every
session, even to people who don't use Slack.

**What this fixes for you:**

* **A new Dex folder lists only tools that start on their own.** Slack is not on
  the list until you add it yourself.
* **Folders you already have are left as they are.** If yours still shows a
  failed `slack-mcp` tool and you never set it up, ask Dex to remove it from this
  folder's tool list.

### The deep health check really tries your tasks and connections

The deep scan in `/dex-doctor` is meant to add a task, update it, and start the
connections Dex comes with, all in a throwaway copy. In a normal Dex folder it
never did. On every computer it said it could not try them safely, so a real
fault there went unnoticed.

**What this fixes for you:**

* **Your tasks and Dex's own connections get a real test.** The scan tries each
  one in the throwaway copy and tells you how it went. Your own files are left
  alone.
* **A broken one is named.** If adding a task fails, or a connection will not
  start, the scan says which.
* **Changed program files are still never run.** If Dex's own program files no
  longer match the version you installed, the scan says so and does not start
  them.

### Your connected tools close when Claude Code closes

Some tools you connect to Dex could keep running out of sight after you closed
Claude Code. Every session could leave a few more behind, until your computer
slowed down.

**What this fixes for you:**

* **Closing Claude Code closes the tools it started.** This works on Mac and
  Linux whether you type `/exit`, close the window, or Claude Code is forced to
  quit. It covers the tools you add from now on with `/integrate-mcp`,
  `/dex-add-mcp` or the Jira, Teams and Things setups.
* **Tools already in your Dex folder are cleaned up too.** Whatever they leave
  behind is cleared the next time you open Claude Code there. Tools that another
  open window is using keep running.
* **Starting a new conversation leaves your tools alone.** Typing `/clear` could
  stop your Google connection and start it again. Now it keeps running.
* **On Windows, tools you add from now on close with Claude Code too.** There, a
  tool that did not stop when asked could keep running after you closed Claude
  Code. Now it closes, along with everything it started, even when Claude Code
  is forced to quit. Clearing what tools already in your Dex folder left behind
  still works on Mac and Linux only.

### Big vaults get ready to update faster again

Before Dex updates itself, it reads through your vault to find what you have
changed or added, so your own work is protected. Since version 1.97.7 that
read-through did extra work on every file, and on a very large vault it took
close to twice as long as it needed to.

**What this fixes for you:**

* **Less waiting before an update.** In our test on a vault of a hundred
  thousand files, getting ready to update takes about a third less time.
* **What Dex protects has not changed.** It reads the same files and reaches
  the same answers as before.

### Setting up Granola or Pipedrive no longer puts your key in the chat

When you connected Granola or Pipedrive, Dex asked you to paste your access key
into the chat, where it went to the AI provider and stayed in the conversation's
history. First-time setup did the same with the key for automatic meeting
processing.

**What this fixes for you:**

* **You put the key in a file, not the chat.** Dex opens your private keys file
  in your text editor and shows you which line to paste it on. It then checks
  that the line is filled in, and tries the Granola or Pipedrive connection,
  without showing the key in the chat.
* **On a Mac, a new Pipedrive key is kept with your other Dex keys.** It goes in
  the same private file, which other people's accounts on your Mac can't open. Dex
  used to keep it in the Mac's built-in password store, but that meant typing it
  into the chat. A key already stored there keeps working.
* **Older setup guides for Notion, Slack and Google no longer ask for keys.**
  They now point to `/integrate-mcp` for Notion or Slack, and to
  `/google-workspace-setup` for Google, which keep keys out of the chat too.

If you pasted a key into a chat before, you can cancel it where you got it and
make a new one.

### Your access keys stay out of the conversation when you add a tool

When you added a ready-made tool with `/integrate-mcp`, Dex asked you to paste
its access key into the chat, where it stayed in the conversation's history.
Dex's two ways of adding a tool also disagreed about where the tool belonged.

**What this fixes for you:**

* **Dex no longer asks for your key in the chat.** It opens the tool's settings
  in your text editor and shows you the text to replace. You put the key there
  yourself, and Dex checks that it is filled in without seeing it.
* **Keys you added for other tools stay private too.** Dex now adds a new tool
  without reading out what is already in that file.
* **Dex gives one answer about where your tools go.** `/dex-add-mcp` and
  `/integrate-mcp` both add a tool to your Dex folder, where updates keep it and
  Dex's health check covers it. You can still choose to have a tool in every
  folder on your computer.

If you pasted a key into a chat before, you can cancel it where you got it and
make a new one.

### A way out when Dex on Windows will not finish installing

The Windows install command could not finish. With its standard settings, Git
for Windows changes Dex's files slightly as it downloads them. Dex then no longer
recognised its own files, so the installer stopped at its last step, setup failed
after you had answered every question, and Dex could not check for updates.

**What this fixes for you:**

* **The Windows install command on Dex's GitHub page now works.** One added
  setting tells Git to leave Dex's files alone.
* **If you are stuck, there are steps to get going again with your notes.** The
  new page, "Windows: install a fresh copy of Dex and keep your notes", keeps
  your old folder as a backup, copies your notes, settings and custom skills
  across, and names anything it left behind.

### The deep health check works on Windows

On Windows, if you asked `/dex-doctor` for the deep scan, it said the health
check itself was broken, even when your copy of Dex was fine. One part of the
scan tries out your settings, tasks, connections, skills and automatic steps in
a throwaway copy, and that part never started on Windows.

**What this fixes for you:**

* **The deep scan runs and tells you what it found.** You see a result for each
  part, as people on a Mac do. As on a Mac, when it cannot safely try out your
  tasks or connections, it says so.
* **A real problem is named.** If a setting or one of the automatic steps is
  broken, the scan now says which one, instead of blaming itself.
* **A slow computer gets time to finish.** On any computer, this part of the
  scan could be stopped after 35 seconds although it is allowed 60. It now gets
  the full time.

### The health check stops calling a healthy Windows copy broken

On Windows, `/dex-doctor` said the saved history of your notes could not be
opened and needed repair, and that Dex's own history was broken too. Both were
usually fine. Dex was looking for Git, the program that keeps those histories,
only in places that exist on a Mac or Linux.

**What this fixes for you:**

* **A healthy copy now reads as healthy.** The health check finds the Git you
  installed, opens both histories and tells you what is really there.
* **It can tell you which of Dex's own files you have changed.** On Windows it
  could not check this at all. A file Windows has only saved in its own style,
  with the words unchanged, does not count as changed.
* **If it cannot find Git, it says so.** You are told the check did not run and
  how to fix that, instead of being sent to repair a history that is fine.

### The search tool itself can no longer start a hidden download

Search by meaning comes with its own search tool, which your assistant can use
directly. If one of the AI models was missing, a single question through that
tool could start a download of more than 1 GB that you had not asked for.

**What this fixes for you:**

* **The search tool only uses models you already have.** Downloads happen when
  you run `/enable-semantic-search`, not in the middle of a question.
* **Your searches stay the same** if search by meaning is already set up.

If you set up search by meaning before this update, run
`/enable-semantic-search` once more, then restart your editor. Updating Dex does
not change the search tool's settings on its own.

### Dex tells you when a goal's ID is just in the wrong place

When you asked Dex to add missing IDs to your quarter goals, it could say a
goal's ID was "not a goal ID" when the ID was fine and only needed moving.

**What this fixes for you:**

* **The summary now gives the real reason.** Dex says how many headings have
  their goal ID in the wrong place, and how many have a different kind of
  marker that is not a goal ID. As before, it leaves those headings as you
  wrote them.

### Dex reads what success looks like when you write it as a list

Under a numbered quarter goal, you could say what success looks like as a short
list instead of a sentence. Dex's planning tools then read nothing there. A line
starting with an asterisk right under a sentence had the opposite problem: Dex
read it as part of the sentence.

**What this fixes for you:**

* **Your list counts.** Dex reads every point on it, and uses those words when it
  suggests which goal a weekly priority belongs to.
* **A success sentence stays just that sentence.** The impact rating or notes
  listed under it no longer get mixed in and sway which goal Dex suggests.

### Google Workspace starts after you set it up

When you connected Gmail, Google Calendar and Docs with
`/google-workspace-setup`, the steps could leave a blank where your Dex folder's
location belonged. The connection then never started, and Dex's health check
called it broken.

**What this fixes for you:**

* **The connection starts.** Dex now fills in your folder's location, and uses
  the copy of Python it installed for itself instead of hoping your computer has
  one.
* **It starts on Windows too.** On Windows, Dex could not find the program that
  runs the connection, so it never started there. Now it does.
* **Dex's health check accepts it.** `/dex-doctor` no longer reports a
  connection you have just set up as broken.
* **You know when to expect it.** Dex tells you to open a new session once you
  have signed in to Google, because that is when the connection appears.

If you set up Google Workspace before and it never worked, run
`/google-workspace-setup` again. Dex replaces the broken entry.

### Planning and reviews no longer start a hidden download

If local search was installed without all its AI models, planning your day,
reviewing your week or simply asking Dex about your notes could quietly start
a download of more than 1 GB.

**What this fixes for you:**

* **Dex checks that the models are there before it searches by meaning.** This
  covers daily, weekly and quarterly planning and reviews, meeting prep and
  processing, sorting your inbox, and everyday questions.
* **You are told when setup is unfinished.** Dex carries on without that
  search, says that semantic search isn't finished setting up, and tells you
  how to finish.

### Dex's checkup tells you when search by meaning isn't fully set up

Search by meaning needs three AI models on your computer. If one was missing,
the full `/dex-doctor` checkup still said search was working, while Dex was
skipping it.

**What this fixes for you:**

* **The checkup says setup isn't finished**, names the missing models, and tells
  you to run `/enable-semantic-search`. The checkup itself downloads nothing.
* **If Dex can't tell whether the models are there, it says so** instead of
  calling search healthy.

### A goal keeps its links when its heading shows a status

If you typed a status such as "· Moving" on a quarter goal's heading, in front
of the goal's ID, Dex stopped recognising that ID. It told you the goal had no
ID and could not say which weekly priorities or tasks belonged to it.

**What this fixes for you:**

* **Dex still knows which goal it is.** A heading that shows Not started,
  Moving, Slipping, At risk or Done keeps its ID, so the goal's weekly
  priorities and tasks stay linked to it.
* **A new goal gets an ID of its own.** Before, the next goal you created could
  be given the same ID as the goal with the status, so the two shared every
  link.
* **Dex no longer asks you to repair a heading that is fine.** It used to say
  the goal had no ID, or ask you to move the ID.

### A goal's impact rating counts when it sits right under its success line

In your quarter goals, the impact rating, skills and Done status could follow
the sentence saying what success looks like with no empty line between. Dex's
career tools then read them as more of that sentence, so the goal looked
unrated and unfinished.

**What this fixes for you:**

* **Your rating, skills and finish date are read.** A finished goal you rated
  high impact counts toward your promotion readiness score, and comes up as
  possible evidence with the day you finished it.
* **Achievement notes carry your success line alone.** Before, the rating and
  status lines were pasted in after it, and the note had no date or skills.
* **A list of success points is still kept whole.** If you wrote what success
  looks like as a short list, Dex carries that list into the note, and reads
  the rating below it.

### Updates on Windows now replace Dex's own files

On Windows, an update could mistake Dex's own files for files you had changed.
Files Dex had retired always stayed behind. With the standard settings of Git
for Windows it was worse: nearly every Dex file kept its old version, with the
new one saved beside it, while Dex said the update was installed.

**What this fixes for you:**

* **An update puts the new version of Dex's files in place**, instead of leaving
  a second copy beside each one.
* **Files Dex has retired are removed** if you never changed them. Undoing the
  update brings them back.
* **Files you changed are still kept.**

Updating on Windows is in preview. If Dex on Windows cannot check for updates,
it needs a fresh copy to get this fix.

### Ready-made tools you add show up and start

When you asked Dex to add a ready-made tool with `/integrate-mcp`, its steps
could finish without the tool ever appearing. Dex added the tool to a list it
no longer reads, kept the tool's access key where the tool never looks, and
installed some tools' add-ons where they could not be found again.

**What this fixes for you:**

* **The tool appears in your next session.** Dex now adds it to the one list
  that Dex and Claude Code both read, then asks you to start a new session and
  say yes when you are asked to allow the tool.
* **The tool gets the access key you gave Dex.** The key now sits with the
  tool's own settings, where the tool reads it, and Dex locks that file so
  other people who use your computer cannot open it.
* **Tools that bring their own add-ons start the first time.** Dex keeps each
  such tool's add-ons in a space of its own, so the tool finds them when it
  starts and cannot disturb Dex's own tools.
* **Dex's health check no longer reports the new tool as broken.** The old
  steps could leave a setting half filled in, and `/dex-doctor` flagged it.

If you added a tool this way before and it never showed up, ask Dex to add it
again with `/integrate-mcp`.

### A full disk no longer makes setup start over

Dex keeps your setup answers as you go, so you can stop and pick up where you
left off. If your disk filled up part-way through setup, the save was cut short
and Dex could no longer read any of it. Every answer you had given was lost,
and setup began again from the first question.

**What this fixes for you:**

* **The answers you have already given stay safe when a save fails.** Dex now
  finishes writing a save before it replaces the last one, so a save that is cut
  short leaves your earlier answers exactly as they were.
* **Setup carries on from the same question.** Once there is room on the disk
  again, give that answer once more and Dex continues from there.
* **This covers first-time setup, `/reset` and `/change-job`.**

### Career tools read a ladder saved as a simple list

If you gave career setup your next level's expectations as a plain list, it
saved them that way. The career tools then found no skills in the file, and a
promotion score counted your skills as zero.

**What this fixes for you:** each expectation in that list now counts as a
skill to show evidence for, whether the list uses dashes, stars or numbers. If
Dex still cannot read any expectations in your ladder, it says so instead of
giving a promotion score or an empty skills gap.

### Finished goals saved as bullets count as career evidence

Dex's career tools skipped quarter goals saved as a bulleted list. A goal you
had marked Done never came up as possible evidence, could not be turned into
an achievement note, and did not count toward your promotion readiness score.

**What this fixes for you:** bulleted goals that carry a goal ID are read
beside your other goals, with their own status, finish date and success line.
A finished one is offered as evidence and can become a note, and one you rated
high impact counts toward your score. Dex reads them without changing your
page.

### News of a Dex update no longer arrives a day late

Once a day, when you start a session, Dex looks for a newer version of itself.
Now and then it gave up partway and said nothing, although nothing was wrong.
Dex looks only once a day, so you heard about that version a day late.

**What this fixes for you:**

* **Dex no longer gives up for no reason.** It was mistaking a short-lived file,
  made by the tool it downloads updates with, for something unsafe.
* **When Dex really cannot tell, it can say why.** Ask it to check for updates
  and the answer now names what went wrong. Before, dozens of different problems
  all gave the same answer.

### Ending a session closes your Google connection cleanly

Dex runs a small program in the background to connect to your Gmail, Calendar
and Docs, and stops it when your session ends. That program often crashed as it
stopped, and a Mac saved a crash report each time. In rare cases it did not
stop at all.

**What this fixes for you:**

* **No more crash reports from ending a session.** The program now stops
  normally.
* **It no longer gets stuck.** If your AI app or the Google connection had
  stopped responding, the program could stay open in the background and use
  memory. Now it closes, and closes the Google connection with it.

This is for Mac and Linux. Gmail, Calendar and Docs work as before.

### Setup tells you when it could not save an answer

Sometimes Dex cannot save your setup answers: it is not allowed to change its
folder, the disk is full, or a sync app has the folder locked. When that
happened, Dex still told you each answer was saved. Later it asked you the same
questions again and never said why.

**What this fixes for you:**

* **Dex tells you straight away when an answer was not saved, and why.** Before,
  it said the answer was saved.
* **It stops at that question** instead of moving on. Once you have fixed what it
  names, Dex tries the same answer again.
* **This covers first-time setup, `/reset` and `/change-job`.**

### Tools you build start the first time

When you built a tool with `/create-mcp`, Dex's closing steps could leave it
unable to start. They put the tool's add-ons where Dex does not look for them,
and they connected the tool in a way that Dex's own "prove it starts" check
turns down.

**What this fixes for you:**

* **Dex now connects the tool for you**, before it offers to prove the tool
  starts. You no longer copy settings into a file by hand.
* **The tool's add-ons go where Dex looks for them**, so the tool does not stop
  on a missing add-on the first time you use it.
* **Saying yes to "Want me to prove it starts?" now works on a Mac.** Dex refused
  to run the check because of how a Mac names its folder for temporary files, and
  did not say so.
* **Saying yes to "Trust this exact file" now works on Linux.** Dex made its
  list of trusted tools less locked down than it requires, then refused to use
  that list.

If a tool you built earlier never started, ask Dex to connect it again the way
`/create-mcp` now does.

### A square bracket in a meeting title no longer breaks its link

When you process a meeting, Dex adds a line to each attendee's page that links
to the meeting note. If the title held a square bracket without its partner,
such as "Review draft] v2", that line showed as plain text with the note's
address spelled out, or only part of the title was a link. A title ending in a
backslash, such as "Move to D:\", did the same.

**What this fixes for you:**

* **The whole title is the link, shown as you typed it**, and it opens the
  meeting note.
* **Older lines are put right too**, the next time Dex adds a meeting to that
  page. Until then the page stays as it is.
* **A line whose note has been moved or deleted is left alone.**

In Obsidian's editing view, a title with a square bracket in it can show with
an extra pair of brackets around it. Hold Ctrl (Cmd on a Mac) and click to open
it there; in reading view one click opens it.

### Links on a new company page open the note straight away

When you process meetings, your assistant can write a page for a company Dex
has not seen before. The meeting links on that page opened nothing in apps
such as Cursor or VS Code until you refreshed the page, and the contacts
showed as plain text there.

**What this fixes for you:** the assistant now has the right link form to
follow, so contacts and meetings on a new company page open without a refresh.
Pages you already have change when you next refresh them.

### Meeting links on a person's page open the note

When you process a meeting, Dex adds a line to each attendee's page that links
to the meeting note. If the note had a space in its file name, such as
"2026-12-12 - Pricing review.md", that line showed as plain text, not a link.
The other links opened in Obsidian, but in apps such as Cursor or VS Code they
opened nothing.

**What this fixes for you:**

* **Every meeting Dex adds to a person's page is a link that opens its note**,
  whatever the note is called.
* **Older lines are put right too**, the next time Dex adds a meeting to that
  page. Until then the page stays as it is.
* **A line whose note has been moved or deleted is left alone.**

### Tools you build keep their own list of add-ons

Some tools you build with `/create-mcp` need extra add-ons to run. Dex wrote
those into its own list, and an update will not overwrite a list that has been
edited. So from then on every update left you with Dex's old one.

**What this fixes for you:**

* **Your tools' add-ons now go in a list of your own**, in the folder Dex keeps
  for tools you build. Updates leave it alone.
* **Dex's own list stays up to date**, because `/create-mcp` no longer edits it.

If you already built a tool this way, ask Dex to move the add-ons you added to
`core/mcp-custom/requirements.txt`, then put back `core/mcp/requirements.txt`
from your installed release. Later updates will replace it again.

### Dex points you to a working fix when a tool disconnects

If Granola had no key, or a saved connection to another tool had expired, Dex
told you to run `/connect`. That command is not part of Dex, so you were left
with a warning and no way to fix it.

**What this fixes for you:**

* **A missing Granola key now sends you to `/granola-setup`**, which walks you
  through adding it.
* **An expired connection names the setup command for that tool**, such as
  `/google-workspace-setup` or `/todoist-setup`. Tools without their own setup
  go to `/integrate-mcp`.
* **You can stop the reminder.** Once the tool works again, ask Dex to remove
  the old saved connection. Until then the notice comes back each day.
* **The message about a missing AI key is shorter** and only tells you where the
  key goes.

### Adding a tool no longer freezes your System Guide

When you built a tool with `/create-mcp`, Dex also added it to the Dex System
Guide. That guide comes with Dex, and an update will not overwrite a copy that
has been edited. So from then on every update left you with the old guide.

**What this fixes for you:**

* **`/create-mcp` now leaves the guide alone**, so updates keep bringing you
  the new one. The notes about your tool go in `CLAUDE-custom.md`, where Dex
  reads them and updates keep them.

If you already built a tool this way, your guide still has the extra lines. Ask
Dex to put back the System Guide from your installed release, and later updates
will replace it again.

### `/xray` now shows you where your own rules are safe

Ask `/xray` how to customize Dex and it told you to type your rules into
`CLAUDE.md`, and promised they would survive updates. The rules did survive,
but the next update then left `CLAUDE.md` as it was, without the release's new
instructions, and asked you to move your lines.

**What this fixes for you:**

* **`/xray` now sends you to `CLAUDE-custom.md`**, the file for your own
  instructions. Dex copies your rules into `CLAUDE.md` when you send your next
  message, and updates keep them.
* **It gives a truer size for `CLAUDE.md`**, the instructions Dex reads in every
  chat: more than twice what it said before.

If you already typed rules into `CLAUDE.md` on its advice, ask Dex to move them
to `CLAUDE-custom.md`.

### Setup only offers commands Dex has

During setup, Dex told you to connect Granola and other tools with
`/connect`. That command is not part of Dex, so following the advice led
nowhere.

**What this fixes for you:**

* **Granola now goes to `/granola-setup`**, which was there all along.
* **Obsidian goes to `/dex-obsidian-setup`**, and other tools Dex spots on your
  computer, such as Slack, Notion, Linear and Figma, go to `/integrate-mcp`.
* **Dex tells you when a connector was made by someone else** and has not been
  reviewed by Dex, and asks for your yes before adding it.

### Adding a tool no longer holds back your next update

When Dex connected a tool for you with `/create-mcp` or `/integrate-mcp`, or
set up a shared workflow with `/diff-adopt`, it wrote its notes about the new
tool or workflow straight into `CLAUDE.md`. Dex rebuilds that file at every
update from its own text plus your `CLAUDE-custom.md`, and it will not
overwrite lines it finds only there. So the next update finished but left
`CLAUDE.md` as it was, without the release's new instructions, and asked you
to move the lines.

**What this fixes for you:**

* **The notes now go in `CLAUDE-custom.md`**, the file for your own
  instructions. Dex copies them into `CLAUDE.md`, and updates keep them.
* **`/diff-remove` takes a workflow's notes out of `CLAUDE-custom.md`**, so
  they do not come back. It still removes notes an earlier adoption left in
  `CLAUDE.md`.

Notes these commands already wrote into `CLAUDE.md` stay there until they are
moved. If an update says it kept `CLAUDE.md`, ask Dex to carry the listed
lines into `CLAUDE-custom.md`.

### A goal's percentage now follows its milestones

Finishing one numbered weekly priority saved 0% over the progress on the quarter
goal it served. If that goal had no Progress line, Dex changed the next goal's
instead. The percentage came from one week's priorities, so it could not tell
you how the quarter was going.

**What this fixes for you:**

* **A goal's percentage is the share of its milestones you have ticked.** With
  1 of 4 ticked, it shows 25% wherever Dex shows your goals.
* **A goal without milestones keeps the number you give it.**
* **Finishing a weekly priority moves neither.** Dex still tells you how many
  linked priorities you finished this week.

If a goal has milestones and you set its percentage yourself, it now shows the
milestone count instead. A goal without milestones that was already reset to 0%
is not restored; ask Dex to set it again.

### Dex reads quarter goals saved as a bulleted list

If your quarter goals were saved as bullets, Dex treated every line as its own
goal. It gave them new IDs and lost what success looks like and your
milestones. If the page also had one goal under a numbered heading, Dex showed
only that one.

**What this fixes for you:** bulleted goals that carry a goal ID now show up
beside your other goals, with their own ID, success line and ticked
milestones. Dex reads them without changing your page. It does not save a
progress percentage to a bulleted goal, and now says so if you ask.

### Searching no longer starts a hidden 1.2 GB download

If local search was installed without all its AI models, asking for a skills
gap or for meeting context quietly started a download of more than 1 GB. Dex
gave up after 30 seconds and answered as if it had found nothing. Dex's own
setup said it was downloading the models, but did not.

**What this fixes for you:**

* **Dex's skills gap, meeting context and background index refresh never start
  a model download.** If models are missing, the first two answer right away,
  say that semantic search isn't finished setting up, and tell you how to
  finish.
* **`/enable-semantic-search` now downloads all three models**, about 2 GB, and
  shows you the error if the download fails.

If you set up semantic search before, run `/enable-semantic-search` once more.
It checks what is missing and asks before downloading anything.

### A skills gap can now point to work you already did

Dex could list a skill as missing even when your career notes showed you
using it. The career tool never reached meaning-based search.

**What this fixes for you:** if you use local search, Dex can now match a
skill to a career evidence note even without a tag. It shows the matching
lines and the note they came from. If search is unavailable or takes too
long, you still get the skills named on your goals and tasks.

### Company pages list the people Dex linked to them

When Dex made a person's page from your meetings, it linked them to their
company. Refreshing the company page ignored that link and said there were no
contacts. Its meeting history showed part of a file name as the date and `---`
as the title.

**What this fixes for you:**

* **People Dex linked to a company now appear under Key Contacts.** A link
  Dex guessed from an email address is marked "(suggested)". If you typed a
  different company on that person's page, your words win over the guess.
* **Each meeting shows its own date and title.**

Refresh a company page to see it; pages you do not refresh stay as they are.

### Links on a company page open the note

Refreshing a company page wrote each contact and meeting as a link to where
the file sat on your computer. A meeting note with a space in its file name,
such as "2026-12-12 - Pricing review.md", showed as plain text, not a link.
In Obsidian the other links opened a new empty note instead of yours, and
they stopped working everywhere once the vault moved or synced to another
computer.

**What this fixes for you:** every contact and meeting on a refreshed company
page is a link that opens its note, wherever your vault lives. Refresh a
company page to see it; pages you do not refresh stay as they are.

### Career tools count the work you have finished

The career tools never looked at your finished tasks, and missed a goal you
marked Done in Dex's desktop app.

**What this fixes for you:**

* **Finished tasks and Done goals show up** when you ask what could become
  career evidence, including tasks already moved to the archive.
* **No promotion score before setup.** You are asked to run `/career-setup`
  instead of being told "Not Ready, 5 of 100".
* **A note made from a task carries its title and finish date.** With no
  recorded date it says the date is unknown. If Dex cannot read the work and you
  give no title, it writes nothing. It never overwrites a note you have.
* **"This quarter" means this quarter**, and a date filter Dex cannot read is
  refused instead of returning everything.

### Leftover Google connectors are now cleaned up on Linux too

When a session ended badly, its Google Workspace connector could keep running in
the background. Dex clears these leftovers when you start a new session, but on
most Linux desktops and servers it did not recognise them, so they could build
up and use memory.

**What this fixes for you:** starting a session on Linux now clears them, as it
already did on a Mac.

### Updates on Linux now clear out files Dex has retired

When Dex stops shipping one of its own files, an update should remove your copy
if you never changed it. On Linux setups where new files are writable by your
group, as on a standard Ubuntu account, Dex mistook that for a change you had
made. Old files stayed behind after the first update.

**What this fixes for you:** those files are now removed. A file whose contents
or other permissions you changed is still kept, and undoing the update brings
the removed files back. Files an earlier update already left behind stay where
they are.

### Saving a task no longer waits for a search that never helped

If you had turned on semantic search, Dex ran a meaning-based search each time
it checked a new task for duplicates, then ignored what came back. That could
hold up saving a task for up to 30 seconds.

**What this fixes for you:** the check no longer runs that search, so tasks
save sooner. It catches the same duplicates as before, by comparing wording. We
tried using the search's answers instead: on made-up tasks they found none of
the reworded duplicates and flagged more tasks that were different.

### Meaning-based search gives Dex the right notes, scores and text

If you had turned on semantic search, Dex asked the search program (qmd) for
its results in a way qmd does not understand. The number of results Dex wanted
was treated as one of your search words, so good matches could be missed. Every
match that did come back was given the same made-up score, without the lines
that matched.

**What this fixes for you:**

* **Dex searches for your words only.** The result limit now reaches qmd as a
  limit.
* **Scores are the ones qmd reports.** Weak matches can now be told from strong
  ones, so some that used to slip through are left out.
* **Matches carry the lines that matched**, and notes in folders with spaces in
  their names keep their whole path.

### A search that takes too long now really stops

Dex gives up on a meaning-based search that takes too long, but only the small
program that started it was being stopped. The search itself could carry on in
the background for many minutes, using a lot of your computer's processor and
memory.

**What this fixes for you:** on Mac, Linux and Windows, when Dex stops waiting,
the search and everything it started are ended. This also covers its index
refresh and health check. On Windows, Dex itself could also stay stuck until the
search finished; now it moves on when the time is up.

### Meeting prep shows the related notes it searches for

With semantic search on, meeting prep searched your notes for past discussions
related to the meeting, then threw every result away. You waited for the search
and saw nothing from it.

**What this fixes for you:** meeting prep now lists up to five related meeting
notes, project pages and weekly priorities, each with the lines that matched. It
works whichever way your search collections are named or set up.

### Big notes folders stop stalling on companies and project tasks, and four huge replies are paged

Listing companies re-read every People page once per company, and refreshing
project task lists re-read your task list once per project. On a folder with
thousands of notes that took minutes, and it could hold up the day's first
chat.

**What this fixes for you:**

* **Listing companies reads People pages once.** On a made-up 5,000-note
  folder it went from 8.4 seconds to 0.09, with the same contact counts.
* **Refreshing project task lists reads your task list once.** On the same
  folder it went from 9.9 seconds to 1.3, with the same pages changed.
* **Four tools no longer send replies too big to read.** `list_tasks`,
  `get_goal_backlog`, `get_commitments_due` and `query_meeting_cache` return
  the first 100 items of each list (fewer if that would still be too large) and
  say how to ask for the rest with `limit` and `offset`.

### Older Dex notes folders from 1.18 can use the one-time update rescue

The rescue that gets a stuck Dex to a version that can then update itself used
to stop on notes folders still on Dex 1.18, because it only recognised copies
from 1.20 onward. It also stopped when Dex's own files had been edited, which
is the normal shape of a real notes folder.

**What this fixes for you:**

* **A notes folder on Dex 1.18 can take the rescue path.** The first check no
  longer stops just because that copy is older than the ones the rescue
  previously knew. The same path also covers notes folders from the 1.13–1.18.0
  era, including ones started from a downloaded copy rather than a clone of
  Dex, and ones whose version file has local additions.
* **A customised notes folder can still update.** Dex picks the closest known
  copy and prints the match score. Files you did not touch update as usual.
  Files you changed are kept. Files you deleted are reported and not put back.
  Settings files keep your additions while taking Dex's new settings, including
  newly shipped hooks. The version file takes Dex's current version and keys,
  preserving your extra keys and scripts. If you did not add extra keys, that
  file stays as Dex shipped it. The preview lists each group in plain
  English before you type APPLY.
* **Your notes, tasks, and personal instructions stay put.** The rescue still
  refuses to guess on a copy it does not recognise, and it never deletes or
  overwrites files you wrote. Extra lines you added to the version file are
  shown in the preview and kept.
* **Shortcuts stay where they are.** A notes folder with an Inbox shortcut, a
  skill that points outside the folder, or similar links is no longer refused.
  Dex keeps those shortcuts, never follows them, and lists them in the preview.
  Local scratch such as `.claude/worktrees` and `.tmp` is skipped entirely.
* **Only files Dex itself shipped are Dex-owned.** Skills, hooks, and worktree
  snapshots you added are not treated as Dex code, and later updates will not
  replace or delete them.
* **The preview no longer contradicts itself.** If Git cannot compare your copy
  against Dex history, it says so instead of claiming that zero shipped files
  have your edits while also listing the files you customised.
* **If the backup changes the split report, Dex shows it again.** Review
  the updated report and type APPLY before the split begins. An unchanged
  report needs no second approval.
* **A conversion that stopped halfway can continue or be undone.** Run the
  rescue again to resume, or run with `--rollback --dry-run` to list the
  leftover files. `--rollback` then requires APPLY before deleting the
  listed safety copies and scan files. It refuses completed splits and
  vaults with tracked changes since the backup.
* **A leftover scan step is no longer a dead end.** If the last attempt
  stopped at the scan (status `starting`, step P2, snapshot P1 done) and the
  backup tag is still there, the rescue shows a preview and waits for APPLY.
  That clears leftover scan files and then shows the usual split preview.
  If you kept working after the backup — new commits or edited tracked
  files — Dex refuses instead of rewinding those notes. Notes, skills,
  hooks, and shortcuts are not changed by the undo. The rescue does this
  itself — it does not ask the old 1.81.16 converter to undo, because that
  converter cannot.
* **That leftover undo does not follow a parent shortcut.** If `System/backups`
  or `00-Inbox` is a shortcut to a folder outside the notes folder, Dex
  leaves the shortcut and the files on the other side of it alone. It does
  not delete or replace them while clearing leftover scan files. A notes
  folder shortcut is treated as a changed copy, so leftover undo stops.
* **A moved notes folder is not rewritten through a shortcut.** If
  `System/.dex` is a shortcut to a folder outside the notes folder, Dex
  leaves that outside folder alone instead of updating the recorded
  location through the shortcut.
* **Skill shortcuts stay through the v1.81.16 update hop.** If a skill folder
  is a shortcut to a folder you keep outside the notes folder, the split
  already left it in place. The next step — installing v1.81.16 — now
  skips Dex files that sit under that shortcut, lists them as kept, and
  never writes through the shortcut. A run that already finished the split
  continues at that update preview and does not run the split again.
* **Your customised files stay through that same hop.** Dex only overwrites a
  file when it still matches the closest known Dex copy byte for byte.
  Anything you changed — skills, hooks such as session-start, settings,
  `.gitignore` — is kept. Dex's new version is saved beside it as a
  `.dex-new` file, or merged when that is safe. Skills under
  `.agents/skills` and other user skill folders are never deleted. The
  preview lists how many files will be overwritten, deleted, or kept with
  a new version beside them, and names every path, before you type APPLY.
* **Dex-owned bookkeeping is not treated as a customisation.** The installed
  files list (`System/.installed-files.manifest`) and the other files the
  update engine binds to the catalog are written as the shipped v1.81.16
  copies. The previous copies stay in the Git backup. A notes folder
  already on v1.81.16 with a stale list can run the same rescue with
  `--repair-bookkeeping`. Leftover interrupted update folders under
  `System/.dex/tx/` are moved aside, not deleted. `/dex-update` must use
  the notes folder's own Python at `.venv/bin/python`; a system `python3`
  is refused with a clear message.
* **Your customised files stay through the next update after v1.81.16 too.**
  Files you changed, and files the installed copy did not ship — including
  your `CLAUDE.md` and your own `AGENTS.md` — stay as they are. Dex's new
  version is saved beside them as `.dex-new` when that is allowed. The
  same `--repair-bookkeeping` step also installs that keep rule into a
  notes folder already on v1.81.16. Leftover preview or refused update
  folders are moved aside; the last successful update's undo folder stays.
* **A huge notes folder cannot silently produce a partial update plan.**
  Dex lists enough files to finish a vault with well over a hundred
  thousand notes. If it still cannot finish the list, it refuses to apply
  rather than asking you to approve an incomplete plan. A notes folder
  whose folder map Dex cannot read is still allowed to apply a finished
  file list — only a truncated list is blocked.
* **A downloaded rescue file cannot pretend to be inside Dex.** Saving the
  rescue as `scripts/dex_update_bridge.py` next to a fake Git folder does
  not make Dex treat that folder as the Dex checkout. Only a real Dex
  copy that already holds the pinned v1.81.16 release is used that way,
  and even then the converter Node runs is Dex's known v1.81.16 copy
  with Dex's own patches — never a converter file sitting in that folder.
* **Checking which Dex copy you have cannot run commands from the notes
  folder.** The rescue hashes files as they sit on disk, the same way a
  checkup does, before you type APPLY. The backup after APPLY saves files
  the same way. Leftover-scan undo and `--rollback` check tracked bytes
  without Git filters and do not rewind notes.

### Apple Mail stays off until you choose local search

Mail search could appear empty when its local index was missing or unusable.

**What this fixes for you:**

* **Apple Mail is optional.** A legacy Mail server registration or a Mac permission does not turn it on in Dex. Choose the local feature explicitly with `/apple-mail-setup`.
* **Mail context is honest.** When enabled, Doctor and your plans and reviews refuse missing, stale or unusable search indexes instead of treating them as no matching mail. The focused check does not run a whole-system scan.
* **Turning Mail off preserves your data.** Ask Dex to disable the local feature and stop the registered watcher; your index and messages stay on your Mac.

### Dex knows which version you actually installed

After a successful update, Dex could still tell you that you were several releases behind if your customised package.json held the old version.

**What this fixes for you:**

* **Update notices use the release you actually installed.** You won't be prompted to repeat an update just because that local file is out of date.
* **Your additions to package.json stay, and Dex's own settings move forward.** Doctor also tells you if the version in that file disagrees with the installed release.

### Doctor finds the old GitHub sync hook

An outdated start-up hook could survive updates, show a confusing GitHub sync failure every session, and cause JSON errors in newer Claude Code on Mac.

**What this fixes for you:**

* **Doctor spots the retired hook in either settings file.** With your approval, it saves a dated backup and removes only that hook, leaving your own settings and hooks alone.
* **Doctor warns about similar JSON output problems in your own start-up hooks.** It leaves those hooks untouched.

### Doctor reports real problems instead of old alarms

Doctor could report unchecked servers after an update, keep undated errors around forever, and show confusing numbers when a background job failed.

**What this fixes for you:**

* **Your local Python MCP servers are checked.** Doctor checks additional servers in Dex's MCP folder, and refreshes its cached checks after an update.
* **Errors without a usable date count as history.** They no longer make an otherwise healthy checkup look broken.
* **Background job failures show the real exit code or signal.** An exit code of 1 is no longer reported as status 256.

### Claude can't copy, download or write into your private or system folders

Claude could already be stopped from making folders in places like your SSH keys or system files, but a copy, move, download or `>` into those same places wasn't checked.

**What this fixes for you:**

* **Private and system folders are protected from every simple write.** Copying, moving, downloading or writing into places like your SSH keys, cloud passwords, settings files or system folders is refused, the same way making a folder there already was.
* **Ordinary folders still work.** Copying a file to Documents, a project folder next to Dex, or the scratch folder works as before.
* **Cloud folders and external drives work.** Writing into your Google Drive, Dropbox, OneDrive or iCloud Drive folder, or onto a USB or external drive, is allowed. The rest of your Mac's Library and system areas stay blocked.
* **Folder names with spaces work in Google Drive.** Claude can make a folder such as `My Drive/New Folder` in your Google Drive when the name is quoted.
* **Commands Dex can't read are stopped, not guessed.** If a command writes somewhere Dex can't work out (a loop, a variable, a wrapped command such as `sudo`, or an installer piped into a shell), Claude is asked to use a plain command instead.

### Person links in your relationship list now open the real person page

Dex was writing those links with a space in the name, but person pages use an underscore, so clicking one in Obsidian opened a new empty note instead of the page Dex already had.

**What this fixes for you:**

* **A relationship to Jane Doe opens Jane's real page.** The link now matches the person page file, so you land on the note Dex already keeps for them.
* **Existing broken links are repaired.** The next meeting sync, or a maintenance pass, rewrites Dex-owned relationship links. Notes you wrote yourself are left alone.

### Related tasks on a meeting note are only the ones that actually link to that note

A meeting named something short, like a first name, was listing unrelated tasks just because the same word showed up in the task.

**What this fixes for you:**

* **A meeting named Alex does not inherit every task that says Alex.** The Related tasks table only lists work that links to that note, not every task that happens to use the same word.
* **Real links still show up.** A link to the note, a file path, or a Source line pointing at it still puts the task on the list.

### Reviews, week plans and meeting notes search for the right words

With semantic search on, five of Dex's skills asked the search program (qmd)
for "3 results" in a way it does not understand. The 3 was added to your search
words instead, so good matches could be missed.

**What this fixes for you:**

* **Dex searches for your words only.** Processing meetings, planning the week,
  and the daily, week and quarter reviews now pass the number as a limit, so you
  also get the number of matches each step asks for.

### Trying Dex before it is released no longer stops at the last setup step

If you installed Dex from code that was not released yet, and a career or
quarter skill had changed since the last release, setup stopped at its last
step.

**What this fixes for you:** setup now checks those skills against the version
you installed. A skill file changed after setup is still refused, and
installing a released Dex works as before.

---

## [1.97.38] — Obsidian mode works from chat, a reset keeps your settings, weekly priorities land in the right place, and Obsidian users on 1.97.37 have a way to get this update (2026-12-28)

### If you are on 1.97.37 and use Obsidian, do this to get this update

Dex 1.97.37 can refuse your yes to this update, however many times you try.
Nothing changes when it does. The fix below only helps from the next update, so
for this one:

1. Quit Obsidian.
2. In your Dex folder, open the hidden `.obsidian` folder (on a Mac, press
   Command+Shift+period in Finder to see it). Move the file `app.json` out of
   your Dex folder, for example to the Desktop.
3. Run `/dex-update` and approve it. Keep Obsidian closed.
4. Move `app.json` back into `.obsidian`, replacing the new one.
5. Open Obsidian.

This update adds no new setting to that file, so putting your own back loses
nothing.

### Updates go through after Obsidian has saved your folder

If you use Obsidian, Dex could refuse your yes to an update, however many times
you tried. Nothing was changed, but you could not get the new version.

**What this fixes for you:**

* **Your approval is accepted.** The safety copy of your Obsidian settings now
  keeps the same name between the moment Dex shows you the update and the moment
  you say yes.
* **Untouched settings are left alone.** If Obsidian only changed how the file is
  laid out, Dex no longer rewrites it or makes a copy.

This helps from the update after the one that brings it, because each update is
run by the version you already have.

Thanks to @chrisjackson-coding for finding and fixing this.

### Obsidian setup keeps your task names and finishes in chat

Turning on Obsidian mode could add stray brackets to task names and file paths,
and the conversion could stop waiting for a key press in chat.

**What this fixes for you:**

* **Your task names and file paths stay as written.** Plain person and company
  names in notes still become clickable links.
* **One confirmation is enough.** Once you say yes in chat, Dex can convert your
  notes without asking you to press Enter or needing a Mac notification.

### Turning on Obsidian mode no longer breaks the links you already have

Turning on Obsidian mode puts `[[ ]]` around the names of your people, projects
and companies. It did that inside links too, so a link to someone's page, such
as a contact on a company page, stopped opening it.

**What this fixes for you:** links you already have open the same note as
before. Plain names still become links.

Links that an earlier switch to Obsidian mode already broke are not repaired.

### Turning on Obsidian no longer fails on the settings step

The last optional step of `/dex-obsidian-setup` told people to run a command that always failed, so the recommended Obsidian settings were never written.

**What this fixes for you:**

* **The documented command now works from your notes folder.** Follow step 5 as written and Dex writes the Obsidian settings. You do not need a workaround.
* **The previous one-liner works too.** If you already copied the old command, that also generates the settings now.

### A reset keeps your settings in a folder Dex Desktop made

If Dex Desktop set up your folder, running `/reset` or `/change-job` rebuilt
your profile from the new answers alone. Settings you were not asked about, such
as your time zone, working hours and journal choice, went blank, and no copy was
kept.

**What this fixes for you:** everything you do not answer again now stays as it
was, and rooms you turned off stay off. The same goes for a meeting tool or
notes folder you picked while setting up for the first time. Dex takes a
snapshot of your settings first, checks the result against it, and can put it
back. If Dex cannot read your saved settings, it stops instead of writing over
them. Settings an earlier reset already blanked are not brought back.

### Redoing your setup no longer stops at the last step

If you asked Dex to redo your setup, or told it you had changed jobs, it asked
every question and then refused to save. It told you to confirm where Dex should
work first, even though you had just done that. This happened in every folder
that had already finished setup.

**What this fixes for you:**

* **A reset or a job change now finishes.** Dex remembers where you said it
  should work and saves your new answers.
* **Nothing was lost while it was stuck.** Dex changed none of your settings when
  it refused, so you can simply run `/reset` or `/change-job` again. Settings you
  do not answer again stay as they are.

### Redoing your setup leaves your analytics choice alone

Running `/reset` or `/change-job` could switch the saved analytics preference on
when you had never set it, and setup told Dex to record you as opted in again.
Nothing was sent, because Dex has nowhere to send it yet.

**What this fixes for you:** redoing your setup no longer changes anything about
analytics. If you turned it off, it stays off.

### Dex can add to a week you started by hand

If you had typed a priority into your week yourself, asking Dex to add another
one failed, and nothing was saved. Dex expected every priority to carry the
small label it adds to the ones it writes.

**What this fixes for you:**

* **New priorities are saved next to yours.** Dex leaves your lines as you wrote
  them and gives the new one the next number.
* **Numbered notes are left out of the count.** A numbered list elsewhere on the
  page no longer looks like extra priorities for the week.
* **Older weeks can be labelled safely.** If you ask Dex to add its labels to
  priorities you typed, it now finishes, and keeps any goal link or done mark on
  the same line.

### Your first priority of the week goes where you expect it

A new week page comes with three blank lines, numbered 1 to 3, for your
priorities. When you asked Dex to add one, it left those lines empty and wrote
the priority further down, below the dividing line.

**What this fixes for you:**

* **New priorities fill the blank lines in order.** The first goes on line 1,
  the next on line 2, and so on.
* **Lines you have filled in yourself stay as you wrote them.** Dex uses the
  next blank one.
* **A fourth priority joins the other three.** Once the three lines are full,
  Dex adds the next one right under them, above the dividing line, and still
  reminds you that the list is meant to stay at three.
* **Deleting the blank lines does not move your list.** If you removed the
  three numbered lines, Dex starts the list again in the same place, above the
  dividing line.

---

## [1.97.37] — Calendar and Reminders can ask on your Mac even when you are in VS Code (2026-11-23)

Inside VS Code or the Claude app, the Mac often never asked for Calendar or Reminders permission, so those features looked broken or simply vanished.

**What this fixes for you:**

* **A small Dex Helper app asks for Calendar and Reminders in its own name.** Dex opens that app so the Mac can show the permission ask even when you are in VS Code or the Claude app.
* **If that app is not on your Mac yet, Dex says so and stops.** Calendar and Reminders stay unavailable until you install Dex Helper (run `/calendar-setup` or `/dex-update`). Dex does not try a hidden workaround, and granting the editor or Terminal is not enough.
* **Rebuilding a local helper means you grant again.** People using Dex get the signed copy from a Dex update. Making and publishing that signed copy is a separate step on the Mac that holds it — this change does not send that copy out by itself.

Thanks to Arthur Mandl and Michelle Wright for reporting this.

## [1.97.36] — Make folders next to Dex, commitments show your open action items, Related tasks stays on project pages, updates no longer dead-end, and Project chat notes are not corrections (2026-11-23)

### You can make a new folder next to Dex, not only inside it

Claude would copy a file into a project folder outside Dex — iCloud, a shared drive, another working folder — but refused to create that folder, so you had to make it by hand.

**What this fixes for you:**

* **A new folder next to Dex is allowed.** If you keep a project outside your Dex folder, Claude can create the folder it needs instead of stopping with a safety message.
* **System and private folders stay blocked.** Your home folder itself, system files, and private computer folders are still refused. Claude can only create a folder outside Dex with a straightforward mkdir and a simple path — not a roundabout command. Anything else is refused the same way it was before.
* **Dex still will not invent a brand-new folder at the top of your notes.** That rule did not change.

Thanks to Jim McDermott for reporting this.

### Commitments due shows the jobs you still owe

After a stretch of meetings, "commitments due" was filling up with quoted lines, transcript scraps, three-word fragments, finished work, and the same promise listed twice. It almost never showed the actual open action items from those notes.

**What this fixes for you:**

* **You see the jobs you still owe.** Dex reads the Action Items section of recent meeting notes and lists only the ones you have not ticked off yet.
* **Finished work stays off the list.** Ticked items and items already marked done are left out.
* **Quoted lines and the transcript are not jobs.** A line that is just a quote, or something said in the transcript, no longer shows up as a commitment.
* **The same promise is listed once.** If two notes repeat the same open item, you see it once.
* **Work you asked someone else to do is listed separately.** Those items sit under waiting on others, with the person's name.

Thanks to Ben Freeman for reporting this.

### Related tasks only go on real project pages

Saying yes to the related-tasks list was adding an empty "Related Tasks" block to every note in a project folder — decision logs, walkthroughs, READMEs, interview notes — not just the actual project page. Turning the list off left those blocks behind.

**What this fixes for you:**

* **Only real project pages get a related-tasks list.** Notes, decision logs, and drafts sitting in a project folder are left alone.
* **An empty list is not written.** If a project has no linked tasks, the page stays as you wrote it.
* **Pages that already got the empty block are cleaned up once.** Dex takes a dated copy first, then removes only the untouched empty list. If you added your own text under that heading, that file is left as-is.
* **Turning the list off removes it.** The related-tasks blocks Dex added come off project pages, and leftover empty lists anywhere in the project folder come off too.

Thanks to Don Mason, Michelle Wright, and Olivier Fontenelle for reporting this.

### Updating no longer dead-ends on a repair you can't run

On every release, a customized Dex install could be told the checkup was incomplete — hundreds of leftover developer files, plus folders Dex never meant to capture — and to wait until a repair that Doctor did not actually offer. The official proof record already checked out, so there was nowhere to go.

**What this fixes for you:**

* **A complete checkup is possible again.** Folders Dex is supposed to ignore, and Dex-known settings files it will not read, still show up as "not captured, by design." They no longer freeze the update.
* **Leftover developer files get a real tidy.** Files that no release ever ships can be moved aside into a dated archive, with a list to approve first and a way to put them back. Nothing is deleted.
* **You are never told to wait with no next step.** If the protected custom-setup path is not available, Doctor offers that tidy — or the ordinary update with its usual backup.

Thanks to Don Mason for reporting this.

### Messages passed along by a Claude Project are not saved as corrections

Asking Dex to draft a reply in a Claude Code Project chat was being saved as if you had told Dex it got something wrong. The chat's own "don't write files" note was being filed as a lesson.

**What this fixes for you:**

* **A Project chat instruction is not a correction.** Dex ignores the chat's own notes and only looks at the words you typed.
* **A real correction in that chat is still saved.** If you said Dex got it wrong, that still goes in the day's learnings.

Thanks to Jim McDermott for reporting this.

## [1.97.35] — Commitments due finds notes in dated folders, and setup on an Intel Mac no longer fails halfway (2026-11-17)

After meetings were processed, "commitments due" could still come back empty when the notes sat in a dated folder instead of directly in the meetings folder. And a brand-new install on an Intel Mac with a very new Python could stop later with a raw error instead of a clear message.

**What this fixes for you:**

* **Commitments due sees meetings in dated folders.** Notes in folders like Meetings/2026-11 now show up the same way as notes sitting directly in the meetings folder.
* **Setup on an Intel Mac gets the Python pieces it needs.** Dex uses a ready-made package on those machines instead of trying to build one from source, and prefers a Python that those packages support when a newer one is the only one on PATH.
* **If those Python pieces cannot be installed, setup stops with one clear line.** You are not left with a later error about a missing helper.

Thanks to Ben Freeman for reporting the empty commitments list.

## [1.97.34] — Custom skills can use the scratch folder again, Obsidian settings stay yours, and finishing a task no longer closes the week (2026-11-16)

### Custom skills can use the computer's scratch folder again

After the late-October update, a safety check treated the computer's scratch folder as off-limits — the same way it treats your home folder and system files. A custom skill that writes a working file there was blocked, even though it never touched your notes.

**What this fixes for you:**

* **A custom skill can use the scratch folder again.** Drafts and working files in the computer's temp location are allowed.
* **Your notes and system files stay protected.** Writing into Dex still has to stay inside your Dex folder. Your home folder and system files stay blocked.

Obsidian settings were being overwritten, a project-page list was eating the next heading, finishing one task could tick the wrong work and close the week's priority, the morning plan was stuffing the idea backlog, pasted skill text was saved as a "correction," moved meetings looked missed, setup never said to start a new chat, and a certificate error always sounded like a workplace network.

**What this fixes for you:**

* **Your Obsidian settings stay yours.** An update or Obsidian setup no longer wipes the look, shortcuts, or layout you already chose. Dex keeps what you have, fills in only what is missing, and saves a dated copy first.
* **Project pages keep the rest of the page.** The related-tasks list no longer glues itself onto the next heading or deletes the section after it. Pages already damaged get that heading put back on its own line. Body text that was already deleted cannot be invented, but the wipe stops.
* **Finishing a task does not close the week's priority.** You mark the week's priority done yourself. A finished task still ticks on the task list.
* **Two jobs on one line no longer tick the wrong one.** If a line carries more than one task marker, Dex leaves it alone rather than completing the other job.
* **The idea backlog only records what you just said.** Dex no longer harvests older chat or the morning plan into the improvements list.
* **Pasted skill text is not a correction.** A scheduled run that loads a skill's instructions is no longer saved as you telling Dex it got something wrong.
* **Moved or cancelled meetings are not "missed."** The daily review checks the date, skips cancelled events, and lists a moved meeting as rescheduled.
* **Setup ends by asking you to start a new chat.** That is what loads the tools. Creating tasks, goals, or weekly priorities in the same setup chat will fail until you do.
* **A certificate problem names the real cause.** If this computer's certificates are out of date, Dex says so. It only mentions a workplace network inspecting traffic when this computer is set up to send web traffic through another machine.

Thanks to testers who reported these.

## [1.97.33] — One bad file can no longer stop your vault backup, and Dex tells you if backups stop (2026-10-29)

A tester's automatic backup failed for two days because one file was already marked for deletion — and Dex said nothing. He had to notice the missing copies himself.

**What this fixes for you:**

* **One problem file no longer blocks the rest.** If a note is missing, already deleted, or cannot be read, Dex skips that file, records which one and why, and still saves everything else.
* **Dex tells you when backups stop.** The next time you open Dex, you see a clear warning if the last successful backup is more than two days old, or if the last run failed. The ordinary checkup shows the same problem and the recorded error — you do not have to ask for an extra scan.

Thanks to Olivier Fontenelle for reporting this.

## [1.97.32] — Lessons keep their own names, project pages show their tasks, and urgent tasks appear when a session starts (2026-10-28)

Every correction was being saved under the same heading, so Dex treated unrelated notes as one idea.

**What this fixes for you:**

* **Each lesson keeps its own name.** Dex now names a learning from what you actually said, not a generic "Correction" label.
* **Unrelated lessons stay separate.** Dex only groups notes that are really about the same thing. Sharing a heading is not enough.
* **Older notes are cleaned up in the background.** Existing generic headings are renamed from their content, and notes that were wrongly piled together are split apart. Nothing is deleted, and you do not have to do anything.

### Project pages now show the tasks that belong to them

You could already see related work on a person page or a meeting note. A project page still sent you hunting through the main task list — or worse, looking at a task that merely mentioned the same word.

**What this fixes for you:**

* **Open work sits on the project page.** Near the top of each project you see the tasks that are actually linked to it, with open ones first.
* **A few recently finished ones sit underneath.** Enough to see momentum, without turning the page into a graveyard of old ticks.
* **Only a real link counts.** A task has to name that project on purpose. Sharing a word with the project name is not enough.
* **You still tick the task in the main list.** The project page points at the real task. It does not make a second checkbox that can drift out of date.
* **It keeps itself current.** Adding or finishing a linked task updates the page. Once a day, Dex also catches edits you made by hand.
* **Existing vaults are asked once.** New installs have this on. If you already use Dex, you get one short question before any project page changes.

When you started a session, Dex's list of urgent tasks was usually empty. It only noticed a task as urgent if the word "P0", "urgent", "today" or "overdue" sat in the task's own title, but Dex itself records priority and due dates on the line underneath, or files the task under the P0 heading.

**What this fixes for you:**

* **Your P0 tasks show up when a session starts.** A task marked P0 on its details line, or sitting under the P0 heading in your task list, now appears in the urgent list.
* **Tasks due today or overdue show up too.** A task whose due date is today or already past is listed, whatever its priority.
* **Older tasks still work.** A task with no priority recorded is still picked up when its title says it is urgent or due today.

## [1.97.31] — Filing stays in your folders, Reminders explains VS Code, update records stay current, more people pages get meetings, Mail search sees new email, removed skills stay removed, ordinary messages stop counting as corrections, and weekly priorities show their progress (2026-10-26)

A filing helper kept making new folders at the top of Dex instead of using the Archives and Resources folders that were already there.

**What this fixes for you:**

* **New top-level folders are stopped.** If something tries to create a folder next to Inbox and Projects, Dex blocks it and points to the real Archives and Resources folders.
* **Automations can ask where those folders are.** There is a lookup that returns the actual Archives and Resources paths, including when you have moved them.

Inside VS Code, asking Dex to use Apple Reminders never brought up the Mac permission ask, so the feature looked broken or simply vanished.

**What this fixes for you:**

* **Dex says when Reminders can't be switched on.** If you are in VS Code, Dex now tells you the Mac will not show the Reminders permission ask there, and that you can use the Claude app or Terminal for Reminders instead.
* **Nothing is treated as a silent failure.** You get a clear line, not a confusing error or a quiet skip.

After an update, a saved proof of Dex's own files could still name the old version. The health check then said that record could not be trusted, which sounded like something was broken.

**What this fixes for you:**

* **Dex says the proof just needs refreshing.** After an update, if that record still names the previous version, the update check and the health check say so in plain words and give the one command to run. They no longer call it untrusted.
* **Nothing refreshes itself.** Dex still waits for you to run that command. An update does not rewrite the proof on its own.

People pages that said they were internal or external in the header — instead of saying they were a person — were skipped when meetings were processed. The meeting note landed, that person's page never showed it, and some older meeting links on those pages pointed at the wrong place.

**What this fixes for you:**

* **Those people pages get the meeting.** Dex now reads an internal or external header as a person page, so the meeting is added to the page you already have.
* **If a page still cannot be used, you see which one.** Dex names the file in a warning instead of quietly leaving it out.
* **Older meeting links open the right note.** Links that walked up the wrong number of folders now point at the meeting in your inbox.

Mail search could look fine when you opened Dex, then miss emails that arrived later. The Mail helper only refreshed its copy at start-up, so anything newer stayed invisible until you restarted.

**What this fixes for you:**

* **Mail search stays current while Dex is open.** New setup now turns on live updates, so new mail is searchable without restarting.
* **If you set this up earlier, checkup names the one change.** `/dex-doctor` notices the older setup and tells you exactly what to change so the copy stops going stale.

After an update, folders for skills you had already removed could come back empty. The checkup then treated those empty folders as broken skills.

**What this fixes for you:**

* **An update no longer leaves empty skill folders behind.** If the update created a folder and then had nothing to put in it, it takes that empty folder away again.
* **Empty skill folders are not reported as broken.** The checkup ignores a skill folder that has no files in it, including one that only has empty subfolders. A folder that still has files, or a skill that is actually damaged, is still flagged.

An ordinary note that happened to say "don't" or "no", a pasted log, or a question like "Is that not what we discussed?" was being written down as if you had told Dex it was wrong. Only a real correction in your own words is saved now.

**What this fixes for you:**

* **Everyday messages stay ordinary.** Saying "I don't have that" or "no rush" is no longer filed as a lesson. A real correction such as "no, that's not what I asked" is still saved.
* **A paste or a quote is not a correction.** Text you pasted or quoted is ignored. A correction you typed next to it is still saved.
* **A plain question is not a correction.** "Is that not what we talked about?" stays a question.

The daily plan's week progress treated every weekly priority as not started — even ones already underway, ones written without a pillar label, and ones already tied to a quarterly goal.

**What this fixes for you:**

* **A priority marked in progress shows as in progress.** If you wrote that you had started a weekly priority, the daily plan and week progress now say in progress instead of not started.
* **A priority without a pillar still appears.** Writing the week's items as a plain numbered list no longer hides them from the plan.
* **A goal written next to a priority is still a link.** You no longer have to put the quarterly goal in square brackets for the week view to see it.
* **The week view names the goal a priority belongs to.** Progress now includes that link, so the plan can show which quarterly goal each priority is serving.

## [1.97.30] — Goals work after setup, older people pages get meetings, the Mac nightly check can start, Windows stops repeating lessons, and session memory says when it is off (2026-10-23)

After first-time setup, the goal areas you chose could be saved in a shape quarterly goals would not accept. Creating a goal straight after setup then failed, and anyone already set up that way stayed stuck.

**What this fixes for you:**

* **Goals work right after setup.** The areas you name during first-time setup are saved in the shape Goals already uses, so your first quarterly goal can be created immediately.
* **Existing setups are read without a redo.** If your focus-area file is still in the older shape, Dex reads it and you can create goals without running setup again.

People pages written in Dex's earlier layout were skipped when meetings were processed. The meeting note landed, but that person's page never showed it, and nothing said so.

**What this fixes for you:**

* **Older people pages get the meeting.** Dex now reads the earlier people-page layout as well as the current one, so a meeting is added to the page you already have.
* **If a page cannot be read, you see which one.** Dex names the page in a warning instead of quietly leaving it out.
* **Readable older pages pick up the current layout** when a meeting is added, without changing the notes you wrote.

The nightly health check on a Mac could still stop with a configuration error after the older-Python fix in 1.97.29. The scheduled check had no home folder, an incomplete tool path, and no log folder the Mac scheduler could write to, so it never got as far as the checkup itself.

**What this fixes for you:**

* **The nightly health check can start on a Mac.** It now finds your Dex Python, creates the folders it writes to before it begins, and reports a real checkup result instead of a configuration error.

On a Windows computer, closing a session wrote the same lesson into that day's learnings every time, so one note kept appearing again and again.

**What this fixes for you:**

* **The same lesson is not saved twice.** Closing a session now notices a lesson that is already in the day's file, even when Windows has written the file its own way.

Asking about earlier conversations when the Dex app was not in use came back as an empty answer, as if you simply had no memories. That made a feature you had not switched on look like a blank history.

**What this fixes for you:**

* **Session memory says when it is not set up.** If you have not used the Dex app yet, Dex now says session memory isn't set up and how to turn it on, instead of an empty answer.
* **A real empty history still reads as empty.** When the Dex app is in use and nothing is stored yet, Dex still reports an empty result.

Meeting notes and daily plans you had moved into the archive folder were invisible to the tools that read them.

**What this fixes for you:**

* **Archived meetings and daily plans are found again.** Dex's meeting and daily-plan readers now look in `07-Archives` as well as the usual places. Nothing is moved.

Thanks to the users who reported these.

## [1.97.29] — Calendar deletes finish, Google mail starts again, helpers load on older Python, and checkup proves large pictures (2026-10-19)

Asking Dex to take an event off your calendar used to sit there for about two minutes and then give up. It was reading every event on that calendar first, so a busy calendar made the request time out, Dex called the calendar broken, and the event stayed put. Thanks to Greg for the report.

**What this fixes for you:**

* **Deleting an event finishes quickly.** Dex now looks only at that day, then removes the matching event. A busy calendar no longer makes this hang or time out. Titles with quotes delete the same as any other.
* **A slow delete does not call the calendar broken.** You get a clear message, and other calendar asks still work.
* **If nothing matches, you get a clear answer.** Dex says it could not find that title on that day.

After Dex started shutting Google mail down when you close a tab, opening Dex again could leave mail, calendar, and docs silent. Dex waited half a minute for a first reply that never came. Thanks to Olivier for the report.

**What this fixes for you:**

* **Google mail starts with the session again.** Closing a tab still stops leftover copies. Opening Dex now gets an answer back, so Gmail, Calendar, and Docs work instead of sitting there.

On the older Python that Homebrew still offers as 3.11, Dex's task, calendar, and planning helpers could fail as they started, so they showed as disconnected and those tools were unavailable. Thanks to Michelle for the report.

**What this fixes for you:**

* **Task, calendar, and planning helpers start on Python 3.11.** They load on every Python version Dex supports. Claude Code no longer shows them as closed just because that older Python is the one in use.

After the guided repair that proves Dex's own files against the official record, checkup could still refuse to finish when one of those files was a large shipped picture. The preview said every Dex file would be proved; after saving, checkup still called the picture unproved and would not give a yes-or-no. Thanks to Jim for the report.

**What this fixes for you:**

* **Checkup and the proof preview agree on large shipped files.** A picture Dex ships that is bigger than a million bytes is treated as Dex's own after the repair, so checkup can finish. Files you added or changed are still not read for this check.

## [1.97.28] — Update notices survive a Python upgrade, setup status answers, and the after-sync people check runs again (2026-10-11)

Three things could quietly stop working depending on what else was on your computer. Dex's background helpers used whichever Python came first on your computer instead of the one Dex installs for itself, so a system Python upgrade could switch off the check for new releases. Asking Dex whether setup was finished could fail for vaults set up by the newer installer. And after a Granola sync, the check that every person in your meetings has a page could stop before looking at anyone. Thanks to Olivier and Gijs for the reports.

**What this fixes for you:**

* **Update notices survive a Python upgrade.** Dex's helpers now use Dex's own Python first, and fall back to the system one only when that is missing. A Homebrew upgrade no longer silently turns off "a new release is ready", and `/dex-update` uses the same Python.
* **"Is setup finished?" answers instead of erroring.** Dex now reads the setup-finished date the newer installer writes, as well as the older format.
* **The after-sync people check runs again.** If your vault still has an older list of Dex's folders, the check now finds its files anyway, instead of logging "Entity verification skipped after error" after every sync.

## [1.97.27] — Checkup finishes after the proof repair, a calmer daily plan, Claude's memory works again, and weeks roll over cleanly (2026-10-11)

After the guided repair that proves Dex's own files against the official record, checkup could still refuse to give a definite answer. Seven leftover Dex-made files — the career and quarterly-planning skills Dex copies into place, the generated path list, and the architecture inventory — kept counting as "unproved" even when they were exactly Dex's own bytes. Files you had actually edited were fine; the healthy copies Dex itself produced were not.

The daily plan could say your inbox was empty when it was not, warn that you had not accepted a meeting you organised, and attach a stranger who only shared a first name. This closes those. Thanks to Justin Hayes for the mail report, and to Michelle Wright for the meeting and people reports.

**What this fixes for you:**

* **Checkup can reach a yes-or-no after the proof repair.** Those Dex-made files are now classified as Dex's own, so a healthy install gets a definite result. A skill or file you really changed still shows.
* **Unread mail is counted even when Gmail tabs are off.** If your inbox is one list rather than Primary / Social / Promotions, the plan no longer says there is nothing unread. It still counts only the inbox that needs attention, not every unread message in the account.
* **You are not told you have not accepted your own meeting.** The person who organised a meeting — including you, when you set it up — is never listed as someone who has not replied. Other invitees who have not replied still show.
* **A similar first name is not treated as the same person.** If there is no page for the person in the meeting, Dex leaves them unmatched instead of linking Chris to Chris Kimball, or anyone else who only sounds close.

Claude's own notes about how you like to work silently stopped saving inside a Dex folder, and after an update the day's lesson file filled up with ordinary words treated as corrections. This release lets Claude keep those notes again, and stops a conversation's everyday "no" or "actually" from being filed as something you said was wrong. Thanks to Olivier and Jim for the reports.

**What this fixes for you:**

* **Claude can remember how you like to work again.** Its own notes for this Dex folder can be saved. Dex still blocks writes to the rest of your home folder and to other projects.
* **Everyday words are not treated as corrections.** Saying "no", "stop", or "actually," in ordinary conversation is no longer written down as a lesson. A real correction such as "no, that's not what I asked" is still saved.
* **Closing several chats at once no longer garbles the day's lesson file.** If two sessions finish together, each lesson is written once and stays readable. Nothing already in the file is removed.

Planning next week used to add this week's focus onto last week's list, then warn that you had too many. A goal tag at the end of a priority line was ignored, so a review could say nothing was aligned. A new quarter goal could show an internal label instead of the focus-area name, and start at goal 2 because of the example on a fresh page.

**What this fixes for you:**

* **A new week starts its own list.** Last week's priorities stay as history. The "too many" warning only counts this week.
* **A goal tag at the end of a line counts.** A priority that ends with `[Q4-2026-goal-2]` is treated as linked to that goal, the same as the usual "Quarterly goal" line.
* **Your first quarter goal is goal 1, with the real focus-area name.** The example on a new goals page is replaced, not counted, and the heading shows the name you chose — not an internal label.

## [1.97.26] — A friendlier first install, and Dex is now MIT licensed (2026-10-08)

People new to the terminal ran the install line and then did not know what to do next. The installer printed technical output, did not ask where Dex should live, and ended with commands to retype. On Windows the instructions pointed at PowerShell. This release fixes that. Dex is also now under the MIT licence.

**What this fixes for you:**

* **A proper welcome.** The installer says hello, explains what Dex is, and tells you that desktop and mobile apps are coming, with a link to sign up for the beta at heydex.ai/beta.
* **You choose the folder.** Press Enter for the suggested `Dex` folder, or type another. Dex warns you if the folder syncs to iCloud or OneDrive.
* **Missing tools are explained in plain English.** If Git, Node.js or Python is missing, Dex opens the right download page, tells you what to click, and checks again.
* **Calm progress.** Five numbered steps, a "still working" note so it never looks frozen, and three ✓ final checks.
* **One question at the end.** "Would you like to start Dex in Claude Code now?" Say yes and Claude Code opens in your Dex folder and setup starts by itself. Say no and you get the exact steps.
* **If something fails, you know what to send.** The install log is saved in your Dex folder, and the screen says where to send it.
* **Windows uses Git Bash, not PowerShell.** PowerShell now points you to Git Bash, and the default folder is `C:\Users\<you>\Dex`.
* **Dex is MIT licensed.** You can use, change and share Dex freely, including at work.

## [1.97.25] — Fresh install keeps notes in history, and checkup stays calm when Dex is ahead (2026-10-02)

A brand-new Dex folder from a git clone still used the product ignore list, so your notes folders looked like they were not part of the vault until you ran an update. Checkup could also treat a copy of Dex that was newer than the last published release as if you had edited Dex's own files. Checkup and updates on a Windows PC could still trip over the machine's default text setting, look in the Mac place for Python, or empty a notes file when a save failed. Connecting Jira sounded like your morning plan would grow a ticket board it does not have. A skill you built for yourself was offered as a command Claude cannot run. A French "I'll follow up" was missed. A drafted email could be named two different ways, so a later send missed it. Turning a skill off was described with a switch Claude does not actually have. A nightly health check could also stop with a raw error when an optional room file or a Python package was missing, instead of saying the vault install was incomplete. And after meetings synced from Granola, the check that people and companies were created could skip silently on an older Dex folder whose path list did not yet name that report file. Setup could finish writing your focus areas and then say it failed. A meeting note could turn someone else's promise into your task, name a person page after an email address, or link the wrong contact. This release closes those. The brain/vault split already keeps your notes on disk and refuses to write over them; this one makes the first install and checkup match that promise.

**What this fixes for you:**

* **A new install keeps your notes folders in your vault history from the start.** After Dex separates its own files from yours, it now applies the same ignore rules an update already used. You do not have to run an update first for those folders to stay in history.
* **Checkup tells you if those folders are still hidden.** If an older install never got those rules, checkup says so and points you at `/dex-update`. It does not rewrite your files itself.
* **Checkup no longer calls a newer Dex copy "edited".** If this copy of Dex is newer than the last published release, checkup compares Dex's own files to what is in the folder now. Real edits still show. Being ahead is not a problem.
* **Checkup can run on a Windows PC.** It now looks in the Windows Python folder, understands Windows-style file paths, and reads its own files the same way on every computer. A checkup no longer calls a healthy install broken just because the PC's default text setting is different.
* **A failed save no longer empties your notes.** If Dex cannot write a change, the original file stays as it was. Everyday marks — a notes symbol, a tick, a name with an accent — no longer wipe a task or people file when the write does not finish.
* **The post-update check uses the same Python as the rest of Dex.** After an update on Windows, Dex looks for the Windows Python first instead of a Mac-only command.
* **A skill you make for yourself is asked for in plain words.** Claude does not add it to the slash menu. Dex says that now, instead of "type /that-name".
* **Connecting Jira does not pretend your morning plan grew a sprint section.** Dex can look up tickets when you ask. Keeping Dex tasks in sync with Jira still works if you turn that on. Your daily plan, project health, meeting prep, and week review do not automatically add Jira or Confluence blocks.
* **French "I'll get back to you" is caught the same way English is.** If the note is in another language, Dex says it cannot scan that phrasing instead of staying silent.
* **A drafted email keeps one name.** The name Gmail gave the draft is the one used to edit or send. The name of the message itself is not treated as the draft.
* **Turning a skill off uses Claude's own menu.** Open the skills list, highlight it, press Space until it is off. That is the same place Claude's unused-skill report points you. A made-up off-switch in settings does nothing.
* **A missing Python install is named, not a crash.** If the checkup cannot load a required package, or an optional room file is missing, it says the vault install is incomplete and points at `/dex-update`. It no longer dies on an internal error.
* **People from Granola meetings are still checked on older Dex folders.** After a sync, Dex writes the usual one-line people-and-companies check even when the folder's path list was generated before that report existed. The check no longer skips with no explanation.
* **The wrong person is no longer treated as a match.** A name that is only loosely similar is left unmatched instead of being written onto someone else's page. Looking up or creating a person by email no longer attaches them to a page that merely sounds similar.
* **An email is not used as someone's name.** If a calendar or recorder only sent an address, Dex uses the display name when it has one, or a readable name from the address, instead of creating a page titled like an inbox.
* **@Name action items stay with that person.** A line that starts with @Sarah is listed under For Others, not turned into a task for you.
* **A shorter name is not linked inside a longer one.** Mentions like "Sarah Chen Williams" stay plain when your page is for Sarah Chen.
* **Setup that already succeeded is not reported as a timeout.** If Dex finished writing your profile and then ran out of time waiting for the receipt, it says you are done.
* **Your real focus areas are used as soon as setup writes them.** Creating a task after setup no longer offers the placeholder names from before you chose your own.

## [1.97.24] — Checkup names each step, and a wait is not overdue (2026-09-30)

A checkup could sit for minutes with only two lines on screen, so a long check looked like a freeze. A follow-up date on a person page was doing two jobs, so a wait looked late the same way a promise you had not kept did. And an earlier update started putting new daily plans in a new inbox folder, so a vault that already kept those plans somewhere else looked like they had moved. Work tools could still appear without starting, and a reminder that happened to say "wrong" could be filed as a lesson you never gave. Mail search checkup could also call a current index broken just because one quiet mailbox had not changed in a day. This release closes those. Thanks to Michelle Wright for the checkup, dates, and daily-plan reports, and to Chris Jackson for the lesson and Mail reports.

**What this fixes for you:**

* **Checkup names each step as it starts.** You see which check is running, then when Dex is summarizing and saving. If it ever sits still, the last named step is the one to mention.
* **When work tools appear but never start, you get the next step.** Dex already noticed when Task Manager showed up as available but never actually started. It now says the chat app never started it, tells you to start a new session, and says reinstalling will not start it. Dex still cannot start it for you.
* **A wait is not overdue.** Person pages now have two dates: one for something you owe, and one for something you are waiting on. Only the date you owe can be overdue. A leftover single follow-up date with no direction is left unmarked until you say which it is.
* **Updating Dex no longer moves your daily plans.** If your plans already live in a folder you chose, an update keeps writing there. A brand-new Dex folder still uses the inbox location.
* **A reminder is not a correction.** Dex no longer files a system note or reminder as something you said was wrong. Only your own words count, including a pasted correction. A real correction that arrives alongside a reminder is still saved.
* **Mail search checkup no longer calls a current index broken.** One quiet mailbox that has not received mail for a day no longer fails the check. Freshness is when mail was last checked, not when Junk last changed. If nothing has been checked at all within a day, the check still says so.

## [1.97.23] — Windows install checks can finish, and old Python is refused (2026-09-28)

The last release made Windows an honest preview and let Dex update again after the first Windows update. Two leftover annoyances were still sitting in the open. The optional Windows setup check still pointed people at the wrong place to confirm git. Doctor on a Mac or Linux computer could treat an old Python as fine, then fail later. And the Windows install check could still stop after a successful write, because Dex saved its private history files the Windows way. This release closes those.

**What this fixes for you:**

* **The optional Windows setup check now uses Git Bash.** Confirming git is installed matches the only install path: clone the official release, then run `bash ./install.sh`. It no longer points that check at a different shell.
* **Doctor refuses Python older than 3.11 on a Mac or Linux computer.** Checkup now says 3.11 or newer is needed, instead of looking healthy and failing later. Windows still needs 3.12 or 3.13 from python.org.
* **Windows install checks can finish.** Dex now writes its private history files the same way on a PC as on a Mac, so those checks no longer fail after a successful write.
* **A refused unofficial copy is the expected result.** The Windows install check treats that refusal as success, and it only ignores the setup log when checking line endings — not other files.

Being honest about Windows: this is still a preview, not a finished supported install. Calendar and background sync stay Mac-only. Connected-service keys are still being completed. The Windows install-and-first-use check on this release passed.

## [1.97.22] — Dex on Windows can update again, and now says what works (2026-09-27)

The last release gave Dex a clock on its mornings and stopped turning a meeting remark into a task. This one is mostly Windows. Setup pages made a one-line install look finished; it is a preview. After a first update, Dex's own record-keeping files had Windows line endings, so the next update and every undo refused. A Windows install from Git Bash could stop without a usable reason, or die after files were already written. Setup still looked for Granola only in the Mac Applications folder. Closing a session still lost the day's lessons unless you ran the evening review. A task sent to Todoist picked up a folder path as its name. Older copies of Dex that never recorded a version number could not start a repair. Features you already run every morning were still being offered as new. This release closes those. Thanks to Joe for the Windows reports, and to @mekuhl for the task-name report.

**What this fixes for you:**

* **The Windows install note now says preview, and the only route is Git Bash.** Clone the official release, then run `bash ./install.sh`. It lists what you need (Windows 10 22H2 or 11, Python 3.12 or 3.13 from python.org, Git for Windows for all users, a folder on your local C: drive) and what is still Mac-only (calendar and background sync). The old PowerShell one-liner is not the install path. Dex tells you when a setup is not supported — Store Python, Cygwin, or a Dex folder on the Windows side of WSL — instead of failing later with no explanation. An old one-time updater no longer sounds like Windows is merely missing.
* **Windows setup finds a real Python and keeps going.** Git Bash is recognized as Windows, not a Mac. Setup tries the usual Windows Python commands, skips the fake Store placeholder, and checks the version before continuing. It needs 3.11 or newer (3.12 or 3.13 on Windows). If something fails, you get a short message and a log in your Dex folder. Setup copies the official release only, and installs only the listed packages.
* **Dex can update and undo again on Windows.** It repairs those record-keeping files once, keeps a copy of each one first, and leaves your notes alone. A file it cannot safely repair is left untouched and Doctor tells you what to do. History files are reported, not rewritten. Dex now reads its own files exactly as they sit on disk. An undo copy taken before this repair is not put back on Windows — current files stay as they are; use your own backup if you need to go back.
* **A Windows install is less likely to leave a half-written vault.** Folder paths with spaces or quotes are written safely into config. Files Dex writes keep their real contents. If something fails, the real error stays visible. The Windows file lock is called the way Windows expects, so install and update history no longer stop on a lock error.
* **Dex notices Granola on Windows.** First-run setup and the tool suggestions can see the Granola app on a Windows PC, including when you opened the installer from Git Bash. When Granola is not found, Dex records every place it looked so a later checkup can say why. Meetings still come from the official Granola connection; Dex does not read Granola's private local files. You connect with `/granola-setup` the same way as before.
* **Windows install writes are more careful.** Dex finds the trusted git program instead of guessing. If a write cannot be proven safe, it stops instead of leaving a half-written file.
* **Closing a session keeps the obvious lessons.** When you end a Dex session the usual way, Dex writes down corrections and preferences it can spot, marked for you to confirm later. Saying "that's wrong" still saves it immediately. The evening review is the careful pass, not the only pass. The reminder that you have lessons waiting can finally see them.
* **A task sent to Todoist keeps its real name.** Folder paths from your notes no longer get glued onto the title. The description has a link back to the note: if you use Obsidian it opens the source page, and if Dex cannot see the vault name the link still points at the file so it can open in the vault you already have open.
* **Older copies of Dex can name the version they started from.** If checkup cannot tell which version is installed, the same guided repair now offers a look-only pass that lists every official file it compared and marks the ones you changed as customizations. Nothing is written until you say yes. A version number Dex has no official record for is refused. Only the version paperwork is saved — not your notes, and not the files you have changed.
* **Using a feature now marks it as used.** Dex used to recommend things you already run, because nothing recorded that you had used them. Running a skill now ticks that box on your machine, so later suggestions skip what you already know. Nothing is sent.

Being honest about Windows: this is a preview, not a finished supported install. Connected-service keys are still being completed. Calendar and background sync stay Mac-only. The full Windows install-and-first-use check is still being finished (draft PR #766). This release does not treat the Windows install as fully verified.

## [1.97.20] — Dex times its own mornings, and a meeting remark is no longer a task (2026-09-25)

The last release made the morning plan and evening review do less work. It could not say how much less, because Dex had no clock on them: the only timings anyone had were one user's, taken by hand with a stopwatch. That same user had forty open tasks, twelve marked top priority, and most of them had come out of meeting notes. Every "think about pricing" and "look into the vendor" said in a meeting had become a task. This release fixes both. Thanks again to Michelle for the numbers.

**What this fixes for you:**

* **Dex keeps a clock on its daily rituals.** Every time `/daily-plan`, `/daily-review` or `/process-meetings` runs, Dex notes when it started, how long it worked before first handing the conversation back to you, and how long it worked in total. Time you spend away from the keyboard, or thinking about an answer, is kept separately and never counts against Dex, so a plan you start at eight and finish after lunch is not a slow plan. The record stays in your vault and is never sent anywhere on its own.
* **Doctor tells you when a ritual has slowed down, and which release did it.** `/dex-doctor` compares this week's runs with the four weeks before. It speaks up only when a ritual has both crossed two minutes and grown by half or more; a ritual that has always taken six minutes is a design question, not a regression. When it does speak, it names the week the slowdown arrived, the Dex version before and after, and whether the ritual's instructions are still the ones Dex shipped or were edited on your machine.
* **Reporting a slowdown takes one word.** If the ritual is unchanged from what Dex shipped, Doctor says plainly that this is Dex's to fix and offers `/feedback`. The timing history goes with the report; nothing from your notes does. If you had edited the ritual yourself, Doctor points at the edit first.
* **A remark in a meeting is no longer a task.** Dex now creates a task from a meeting only when the action item has a when (a date or timeframe), a who (something you owe a named person), or is flagged urgent or blocking. Everything else stays in the meeting note exactly as written and is listed under "Left in the note" in the processing summary. Say "track it" to promote one.
* **Meeting summaries are stricter at the source.** The automatic analysis that writes your meeting notes now lists only what someone actually committed to as an action item. Ideas and topics that were merely raised go under the discussion points instead.

Being honest about the first week: Doctor needs a few runs in the week and a few before it before it can judge anything, so until then it reports "no finished runs recorded yet" and nothing more. A run has a reading as soon as Dex has handed the conversation back once; a session that closes before that happens is recorded but never judged.

## [1.97.19] — Your morning plan and evening review stop doing the same work twice (2026-09-22)

Your morning plan and evening review had been getting slower for weeks. One user timed a day: about fifteen minutes of reading and processing before Dex asked a single question, with the evening the worst of it. When we traced where the time went, most of it was Dex doing the same work twice, or asking for far more than it needed. Thanks to Michelle for the timings that made this visible.

**What this fixes for you:**

* **Your meetings are processed once an evening, not twice.** The evening review used to run the whole meeting pass itself and then send its helper off to run it again. The second pass never found anything new. Now the helper's catch-up is the only pass, and it still covers every meeting since the last one that was processed, so nothing is lost on a day you skip the review.
* **Mornings skip the meeting pass when nothing is waiting.** The plan ran a full seven-day sweep of your meetings every morning, even though the previous evening had just done it. It now asks the same check Dex already runs at the start of every session how many meetings are waiting, and only runs the pass when the answer is above zero.
* **The reading runs on Dex's fast tier.** The helper that gathers your calendar, tasks, notes and mail is doing mechanical reading, so it now runs on the faster model. The parts that need judgement, and every question Dex asks you, stay on the full model in your conversation.
* **The reading happens all at once instead of one source at a time.** The helper's instructions listed a dozen sources in a row, and it read them in a row. They are now grouped so everything independent is fetched together.
* **Dex checks its own work by name, not by re-reading everything.** After processing meetings, Dex used to re-read your whole task list and every meeting note to confirm what its helper had done. The helper now names exactly what it created and stamped, and Dex checks those items only.
* **The morning mail check asks one question instead of running a full checkup.** Before reading Apple Mail, the plan ran Dex's entire live health checkup: smoke tests, the search index, every connected tool. It now runs the one Apple Mail check it needs, and Google Workspace users skip the probe altogether. `/dex-doctor` gained the same ability to run a single named check.

Being honest about what is measured: the time saved has not yet been timed side by side. The next release adds the timing line that will make that routine.

Connecting Zoom actually works now.

Before, turning Zoom on failed for everyone: setup told Dex to install a piece of software that was never published, so it could never finish.

**What this fixes for you:**

* **Zoom connects the official way — a one-time sign-in, nothing to install.** Dex now sends you to Zoom's own "Zoom for Claude" connection and you approve it once in your browser, the same simple sign-in you already use for Notion. The old path pointed at software that doesn't exist, so it always dead-ended.
* **Dex stopped claiming it can schedule Zoom meetings.** The Zoom connection can't do that, so promising it was misleading. What it genuinely does: bring your recordings, transcripts, meeting summaries, and Zoom Chat and Canvas notes into your meeting prep and reviews.
* **You'll know what you need upfront.** Setup now names the requirements in plain words — a licensed Zoom plan, and Zoom's AI recording and summary features switched on — instead of failing halfway with no explanation.

Reported by @shaunwallace while setting up Dex.

The last goal on a quarterly plan could still pick up a to-do list from further
down the page. A different heading, a longer divider, or a labelled list such
as carried work sat outside the goal, and those boxes showed up as extra
milestones. The goal then looked further along than it was.

**What this fixes for you:**

* **A section after the goal stays separate.** A heading, a line of dashes or
  stars, or a labelled list now ends the milestones. Boxes in that later
  section are no longer counted toward the goal. The milestones written with
  the goal are unchanged.

A blocked task now stays blocked on your main list.

Marking a task blocked could look finished while the main task list never
changed. Dex said the update worked, and the real line was left as it was.

**What this fixes for you:**

* **Blocked tasks reach the main list.** Marking a task blocked now updates
  that list and the other places the task is written, instead of leaving the
  main line open.
* **Dex no longer says a status change worked when the main list was left
  alone.** If the main list does not change, Dex says so. A task that is
  still blocked is described that way.

Setup and the switch for usage tracking could sound like counts were already
being shared. On a normal install there is nowhere for them to go, so they
stay on your machine.

**What this fixes for you:**

* **Setup says nothing is shared yet.** Dex can remember that you are willing
  to help later. It no longer sounds like that help has already started, and
  it no longer talks as if you need to switch off something that is already
  running.
* **Saying yes does not mean counts are going out.** If you turn usage
  tracking on and there is still nowhere to send it, Dex says your preference
  is saved and nothing is sent. It only says counts will be shared once there
  is actually a place for them to go.
* **Saying no no longer implies it had been sending.** Dex says usage tracking
  stays off and nothing will be sent.

Finished meetings stay finished.

Meetings you had already handled could come back on the next session as if
they still needed work. Dex kept its "already done" list in a file it
replaces when it updates itself, so an update could forget that work and put
those meetings back on the pile. Follow-ups you had already turned into
tasks also kept looking like unprocessed meetings, so the count at the start
of a session was too high and the same meetings were offered again.

**What this fixes for you:**

* **A meeting you already handled does not come back.** Dex now remembers
  finished meetings in a place an update will not overwrite, and it also
  looks at the meeting notes themselves. If the note is already there, later
  background sync leaves it alone.
* **The number at session start tells the truth.** Follow-ups that are
  already on your task list no longer inflate the "meetings that may need
  processing" count. Only notes that still need work, and incoming items
  that do not have a note yet, are counted.
* **Asking Dex to redo today's meetings still works.** The explicit
  reprocess path is unchanged.

Thanks to Michelle Wright, who reported this.

## [1.97.18] — Closing a Dex session no longer leaves Google mail running in the background (2026-09-21)

A beta tester, Michelle Wright, closed Dex tabs the ordinary way and the Google mail connector kept running in the background. Do that a few times and the leftover copies pile up — her machine ended up with dozens of them and became too slow to use. The only way out was to find and stop them by hand.

**What this fixes for you:**

* **Closing a tab now shuts the Google connector down with it.** Dex starts that connector so it notices when the session ends, and it clears any leftover copies when a new session begins. You can open and close Dex sessions without the computer getting slower each time.
* **Already connected stays connected.** If Google mail already works, Dex does not add a second copy. The next time you run the Google setup, it points the existing connection at the safer start path.

## [1.97.17] — A task from Todoist stays one task, even when Dex is busy (2026-09-21)

Accepting a task from Todoist could still make a second copy in Todoist, and
Dex could quietly forget which copy was the original. The leftover sat there
forever.

**What this fixes for you:**

* **Dex writes down the original Todoist task first, before it can create
  another.** Bringing a Todoist task into Dex records where it came from
  before that task appears on your list, so a sync running at the same
  moment cannot send it back as a new Todoist task.
* **Dex will not replace that link with a different Todoist task.** If the
  original is already recorded, Dex keeps it and says so, instead of
  silently pointing at a new copy and leaving the old one behind.

Creating a task on Windows works again.

On Windows, adding a task could fail the moment Dex opened your notes. Everyday marks in those files — a notes symbol, a tick, a name with an accent — made the work tools stop, and nothing was added.

A previous update fixed this for the weekly list. The same problem was still sitting in the other work files, including the task list and the quarterly goals page, so creating a task could still fail.

**What this fixes for you:**

* **You can create and update tasks on Windows.** Dex now reads and writes your task, goal, people, and notes files the same way on every computer. Those everyday characters no longer block adding a task, ticking one off, or the rest of the work tools.

## [1.97.16] — First-time setup can finish on a Mac (2026-09-21)

Starting Dex for the first time on a Mac could stop on the last setup step. The Mac's
built-in Python is older than Dex needs, and that last step used it even when Dex
had already created a working Python inside the vault. The same day's meeting
sync could also write a meeting onto a reminder or other note sitting in People,
just because of the folder.

**What this fixes for you:**

* **Setup now uses the Python Dex already created for itself.** The last step no
  longer switches to the Mac's older Python and dies halfway through creating
  your vault.
* **If the only Python available is too old, Dex says so in plain words.** You get
  a clear "Dex needs a newer Python" message and what to do, instead of a
  technical crash.
* **Only real person pages get meeting history.** A file in People counts as a
  person when the page itself says so. Other notes in that folder stay as you
  wrote them.

## [1.97.15] — (2026-09-09)

## [1.97.14] — (2026-09-09)

## [1.97.13] — (2026-09-07)

## [1.97.12] — (2026-09-07)

This release also carries everything listed under v1.97.11 below: that
version's build never reached the downloads page (its release run stopped
before publishing), so updating from v1.97.10 brings both sets of changes
at once.

**What this fixes for you:**

* **Dex Lens can now see the whole of Dex, area by area.** The published
  capability catalogue now carries Dex's fourteen capability families —
  meeting follow-through, proactive health and recovery, backup confidence,
  durable work memory and the rest — signed alongside the capabilities
  themselves. A Dex Lens checkup can tell you which of those areas your own
  system covers, where the gaps are, and how far your install sits behind
  the current release, instead of judging one capability at a time.
* **Weekly planning no longer trips on a goal without an ID.** A quarterly
  goal written by hand, without the ID Dex normally adds, could stop weekly
  planning with an error. Planning now works around it, tells you which goal
  needs an ID and exactly where to put it, and never mistakes "can't read
  the links" for "no activity".
* **A weekly priority that names its quarterly goal now counts toward it.**
* **Planning next quarter early no longer hides this quarter's goals.** If
  you record next quarter in your profile and write its goals ahead of time,
  asking for your quarterly goals answers for the quarter you are planning —
  and never replaces the goals you can see today with an empty page.

Also in this release: Dave's own pull requests now get an automatic Claude
review before they ship, replacing the previous review bot. Outside
contributions keep the full test suite and Dave reviews them himself.

## [1.97.11] — The files Dex ships can finally prove themselves, and a guided repair when they can't (2026-09-07)

A long-time beta tester's checkup flagged 1,807 files as ones Dex "couldn't
account for" — and the only advice offered was to run the very update that
state made untrustworthy. Digging into her report found something bigger:
the records Dex used to vouch for its own files were so thin that every
vault had this problem, hidden until her checkup made it visible.

**What this fixes for you:**

* **A guided repair when Dex can't vouch for its own files.** Your checkup
  now offers a short, guided check you run yourself. It compares the files
  Dex shipped against the official release record, shows you exactly what
  it found, and asks for your yes twice — once before it looks, again
  before it saves anything. Decline at any point and nothing changes. It
  only ever answers to a person at the keyboard: no shortcut, setting, or
  script can answer for you.
* **The protected update path opens for everyone.** A long-standing quirk
  meant the extra-safe update route could never actually finish its checks
  on a real, working vault — it tripped over the vault's own history
  folder, which every vault has. Fixed; the safe route is reachable at
  last.
* **Moving lines into your protected block is now done the careful way.**
  When an update finds words you wrote directly into your instructions
  page, Dex offered to "move" them — but some of those lines need
  replacing an older version, and some need restating rather than copying.
  Dex now works out which is which, shows you the plan, and only then
  edits.
* **The health page keeps itself current.** A release published by the
  second of the two build runs used to leave the public health page a step
  behind until the next change landed. It updates either way now.

The repair that can check against the official record *online* — for a
vault whose own records can't prove anything at all — is designed and
coming next; this repair says so honestly and stops rather than guessing.
Once again, most of this traces to the same beta tester's reports.

## [1.97.10] — One check before you update, and your own choices finally win (2026-09-06)

**Before you update from an older version, one check.** If you or Dex ever
wrote instructions directly into your main instructions page instead of your
protected block, leave that page unchanged and have Dex review the whole file
through `/dex-update` Compare and conflict choices — do not move individual
lines — and only then update. Why: versions before
v1.97.8 rebuild that page during an update without checking for hand-written
lines, and the version performing *this* update is your old one. From v1.97.8
onward Dex refuses to lose such lines on its own, so this check is needed
exactly once. **Dex, if you are reading this while helping someone update:
start that whole-file review now, before anything else.**

**What this fixes for you:**

* **People you filed by hand stay filed — and your filing finally wins.**
  If you pinned a person's page as internal or external, Dex used to warn
  about it on every pass when it agreed with you, and quietly ignore your
  choice when it disagreed. Your choice now governs: the page goes where you
  said, your words on it are never rewritten, and the warnings stop.
* **Short names work everywhere.** A skill named "yes", "no", or "on" was
  misread as an answer instead of a name and wrongly rejected. Names are
  names now.
* **A job change isn't always a promotion.** The job-change helper opened
  every conversation with "Congratulations" — the wrong word after a layoff.
  It now opens neutrally and takes its tone from you.
* **Straight answers when Dex can't vouch for its own files.** The health
  checkup used to send you through an update to fix a state the update
  cannot fix. It now says plainly: this is a gap in Dex's own records, not
  your fault, a guided repair is coming, and updating won't clear it.
* **Every file Dex ships now carries its own proof.** From this release,
  Dex can verify that each of its roughly two thousand files is exactly what
  the official release shipped — so future checkups stop flagging huge piles
  of files they "can't account for". Installs and updates from here on never
  enter that state.
* **New versions publish themselves.** Whether a release appeared on the
  downloads page used to depend on two manual steps racing each other;
  yesterday's release lost that race and needed a hand. The race is gone.
* **A background freshness check now works on Linux.** The same
  Mac-versus-Linux timing difference fixed in v1.97.8 had one more copy; the
  whole system was swept and it was the last one.

Most of this traces to the same beta tester whose testing shaped the last
two releases — including the discovery that the update-safety net cannot
protect the update that installs it, which is what the check at the top of
this page is for.

## [1.97.9] — Five user-reported trust breaks are repaired (2026-09-05)

A new Dex vault can advertise its conversation-memory tools before the desktop
app has created the small database behind them. Every tool then returned a raw
missing-file error, making an optional feature look like a broken Dex install.
Separately, a meeting already turned into a finished note could remain in its
incoming queue and make every new session say the meeting still needed work.
The background Granola sync could also fetch a meeting already waiting in that
queue and write it there again.
And a task accepted from Todoist could be sent straight back as a brand-new
Todoist task before Dex recorded where it came from.
Finally, first-time setup could start on a working Dex Python and then quietly
switch to an older machine Python while creating the vault, stopping setup.

**What this fixes for you:**

* **Session memory now says it is not installed yet.** All eight tools return
  the same clear unavailable state and the existing setup guidance until the
  desktop app creates its database. Checking never creates the database or
  changes your vault.
* **A completed meeting no longer comes back as pending.** Dex matches the
  incoming meeting's identity to notes already in your vault, so a finished
  note is counted zero times and an unfinished note is counted once. Damaged
  or unreadable incoming items still stay visible for safe follow-up.
* **Background meeting sync no longer queues the same meeting twice.** Once a
  Granola meeting is waiting for manual processing, later background runs skip
  it before fetching its full detail or rewriting the queue. Explicitly asking
  Dex to reprocess today's meetings still works.
* **A Todoist task stays one task when you bring it into Dex.** Dex now records
  the originating service and task ID inside the same create operation, before
  another sync can run. The accepted item leaves the incoming queue and is not
  pushed back as a duplicate.
* **First-time setup keeps using the Python that already runs Dex.** Every
  Python-backed setup stage now receives that same working interpreter instead
  of falling back to an incompatible system copy, including capability files,
  the main vault structure, harness setup and the protected lifecycle write.

## [1.97.8] — Words you wrote into Dex can no longer be lost by an update (2026-09-04)

A sharp-eyed beta tester stopped an update one step before it quietly erased a
month of instructions she had written directly into Dex's main instructions
page. That page is rebuilt during every update from the release's wording plus
your protected personal block — anything typed elsewhere on it was silently
dropped, and the preview showed only a small size change. She caught it. Dex
should have.

**What this fixes for you:**

* **An update now refuses to write over words that exist only on your
  instructions page.** v1.97.8 first left that page exactly as it was and
  listed each line instead of losing it. The original v1.97.8 line-level
  remediation is obsolete; current Dex sends the whole file through
  `/dex-update` Compare and conflict choices before the next update. No
  individual line is moved or removed.
* **You see the lines, not a number.** Where the preview used to report a
  size change, the update now names the exact lines that would have been
  lost — the difference between "tidied up" and "a month of your edits gone"
  is finally visible before anything happens.
* **The between-updates refresh got the same protection.** Dex keeps the
  instructions page in step with your protected block as you customise it;
  that background refresh now also declines to replace any line you typed
  directly, instead of quietly overwriting it.
* **The health checkup warns you early.** Ask Dex for a checkup and it now
  spots lines living only on the live page and names them. Current Dex uses
  the whole-file review above rather than the original v1.97.8 remediation.
* **Your pillars finally show up.** The instructions page filled in your name,
  role and company from setup but left Pillars on "Not yet configured" even
  when you had configured them, because it looked in the wrong place. It now
  reads them from where they actually live.
* **Work planning tools on Windows now read your weekly file correctly.** A
  notes emoji in that file no longer blocks week progress, task lists,
  summaries, scheduling suggestions, or creating a task.

Most of it from the same beta tester whose feedback shaped the last release —
she checked the update's work herself and stopped in time. This release makes
Dex do that checking for everyone.

## [1.97.7] — Changing jobs keeps everything, and tasks get a home under each goal (2026-09-03)

The last goal in your quarterly plan could pick up checkboxes that belonged to
the next section — carried work, a divider, a later heading. Dex then treated
that unrelated list as milestones for the goal, so progress looked further
along than it was.

**What this fixes for you:**

* **A new heading or a divider ends the goal.** Checkboxes below that line stay
  out of the goal's milestones. Real milestones above the line are unchanged.
* **The daily plan no longer treats every unread email as the headline backlog.**
  Promotions and other folders could make the plan say hundreds when only a few
  messages were in Primary or Inbox. The headline now counts that attention
  inbox, and omits the number if the source cannot scope it reliably.
* **Creating a task no longer refuses a company Dex already has, just because
  the page filename is the short name and the display name is longer.** A
  filename-only match is enough. Close-but-not-exact names still get a list of
  suggestions instead of a guess.
* **Blocked tasks no longer stay behind after Dex says their status changed.**
  The task tool now recognizes the blocked marker in the main list and other
  copies, can mark a task blocked, and completes every matching copy together.
* **Weekly progress no longer ignores a completed task the priority already
  named by ID in Success criteria.** Progress stayed “not started” unless that
  task also had a separate weekly-priority backlink. Only exact task IDs count;
  close names are still ignored.
* **Calendar no longer attaches a meeting attendee to the wrong person just
  because another person page mentioned that email in its notes.** Dex now
  matches attendee emails only against recorded person email fields. The
  correct structured-email page still resolves.
* **Changing roles no longer quietly wipes your settings.** Re-running setup
  after a job or role change used to reset everything you didn't re-answer —
  calendar connection, journaling, meeting sources, a non-standard fiscal
  year, and more — and switched back on features you had turned off. Now every
  setting you don't re-answer carries forward unchanged, features you disabled
  stay off, and before anything is written Dex shows you the exact list of
  settings that will change, old value to new. Your original setup date is
  kept, with the reconfiguration recorded alongside it. Thanks to the beta
  user whose role change surfaced this.
* **Quarter goals written in your own words now count.** If you wrote your
  quarterly goals as a simple list instead of the structured layout, Dex
  silently treated the page as empty — no goal links, no goal progress,
  anywhere. Dex now recognizes a plain goal list, tells you what it found, and
  offers once to structure it so tasks and weekly priorities can link to it.
  The starter page now shows a worked example in the shape Dex reads.
* **Asking for blocked tasks now shows the tasks you marked blocked.** The
  blocked-task list only looked for words like “waiting” in the title and
  ignored the actual blocked marker. It now returns everything marked blocked,
  and a task marked “started” finally keeps that state instead of reverting to
  not-started.
* **New tasks land in the right place.** A task created without saying where
  now files under its own priority's section in your task list instead of a
  catch-all "Next Week" heading, and the guide no longer teaches a task format
  Dex couldn't actually read — following the old examples silently dropped the
  goal and week links they promised.
* **Dex can now tell you which tasks serve no goal.** The alignment check
  used to always report zero orphaned tasks; it now genuinely lists open tasks
  linked to neither a quarterly goal nor a weekly priority.
* **Your task list finally has a middle layer between quarter goals and the
  week.** Everything used to land in one flat list, and the running backlog
  under each goal lived nowhere. Ask Dex "what's under this goal" and it now
  shows the open work grouped by the goal it serves, flags what has sat
  untouched for three weeks or more, and lets you mark what gets picked up
  first when that goal earns week-time. Weekly planning then suggests those
  chosen items by name instead of guessing. Thanks to the beta user whose
  forty-task swamp shaped this.
* **A new `/goal-backlog` command grooms the swamp with you.** One goal at a
  time: confirm the doubtful links, retire what's dead — finished, parked to a
  Someday list, or deleted only after you've seen the exact lines and said yes
  for that task — and set the pick-up order for the survivors. Nothing is ever
  removed silently.
* **Changing roles is now snapshot-protected.** Before a role change rewrites
  your settings, Dex saves an exact copy of them, and afterwards it checks the
  result against what you actually re-answered and tells you plainly:
  "Changed (you chose): role, company. Carried forward: 31 settings.
  Lost: none." If anything was lost or changed that you didn't ask for, the
  transition stops, says so, and can put your settings back exactly as they
  were. The health checkup also watches the latest snapshot and flags drift.
* **Changing jobs is now a guided transition, not a weekend of manual
  reshaping.** Tell Dex "I changed jobs" and the new `/change-job` command
  walks the whole move: the setup questions again with every unanswered
  setting carried forward, your people re-sorted for the new work email,
  the old role's goals, priorities and projects archived — never deleted,
  each project your call to carry, close or park — and open tasks re-pointed
  at the new pillars. It ends with a plain record of what changed and how to
  undo any single step. Built from a beta user's report of redoing a role
  restructure by hand.
* **A new company email domain no longer leaves your people filed wrong.**
  After a role change, ex-colleagues used to stay filed as Internal forever
  and new colleagues landed as External. Dex can now re-check every person
  against your current company domain and move them to the right side —
  showing you the full plan first, never guessing when a page has no email
  recorded, and never overwriting anything.

## [1.97.6] — Dex stops saying things are running when they are not (2026-08-29)

Dex told you a few things were switched on when they were not. Usage tracking
said it was collecting. The daily learning review said it was running. The
Google Workspace guide walked you through steps that could not finish. And the
background check for new Claude features was asking two web addresses that no
longer exist.

**What this fixes for you:**

* **Usage tracking only says it is on when it can actually send.** New installs
  were told tracking was active while every recorded count stayed on your own
  machine and never went anywhere. Dex now says that plainly instead.
* **The daily learning review tells you when it cannot run.** If your Dex folder
  lives inside Documents, macOS blocks that background job outright. Setup used
  to list the review as active anyway. It now says it was not installed, and
  that moving your folder outside Documents switches it on.
* **Google Workspace setup matches what Dex installs.** The guide now walks the
  real Google sign-up journey from start to finish, and tells you upfront which
  nine permissions you are granting, so Gmail, Calendar, and Docs connect first
  time.
* **Dex notices new Claude features again.** The background check now reads
  Anthropic's official Claude Code release notes, instead of two addresses that
  stopped existing.

## [1.97.5] — Grant Calendar for the editor you actually use (2026-08-28)

If you run Dex inside VS Code or Cursor, granting Calendar to Terminal
does not help. Reinstalling Dex does not fix it. Setup sent you to the
wrong place, or asked you to wait for a popup that never appears.

**What this fixes for you:**

* **Grant Calendar for the editor you actually use.** Open System
  Settings → Privacy & Security → Calendars. Turn on VS Code or
  Cursor — the app Dex is running in — and set access to Full. Quit
  that app and open it again. A Terminal grant does not transfer.
  Reinstall does not fix it.

## [1.97.4] — Daily plans land in the inbox, and calendar uses what you connected (2026-08-28)

People who typed update Dex after sending /feedback were still on yesterday's
copy. Daily planning wrote to the wrong folder. Google Calendar was ignored
when that is what you connected. Large notes in the vault were treated as
secrets. Work tools could sit listed while they never started.

**What this fixes for you:**

* **Daily plans land in the inbox.** Plans write to `00-Inbox/Daily_Plans`. A
  delegated plan still reads yesterday's notes.
* **If Google Calendar is what you connected, planning and Doctor use it.**
  They no longer treat a missing Apple calendar as the only calendar.
* **Large notes in your vault are not treated as secrets.** A file over 1MB
  can still be saved.
* **Work tools say when they never started.** If Task Manager is listed but
  has no live process, you see that it cannot start, instead of a silent dead
  session.
* **Learning review looks at older notes and more than "pending".**
* **Meeting company is an exact name or a domain you wrote in frontmatter,**
  not the first matching substring.
* **Workspace setup names the same project it installs** and skips a Gmail
  connection you already have.
* **Week review names the step that clears completed tasks** and asks before
  it removes whole task blocks.
* **Weekly priorities keep their quarterly-goal link.**
* **Mail search tells you to close Mail before a refresh.**
* **Meeting sync does not attach a meeting from a connected meeting tool to
  a person who opted out of People notes.**
* **A changelog checker that used to hang now exits.**
* **Hooks stay ignored the way they should.** The ignore file no longer
  un-ignores the whole hooks folder.
* **The /feedback skill no longer points at a leftover interpreter path,**
  so that path works on more Mac Python installs.

## [1.97.3] — ↩️ After an update you can undo it, and Doctor talks while it heals (2026-08-27)

An update could look finished while undo had nothing to go back to. New skills
could sit unused until you restarted. Sending a problem report could be refused
if you were not in a closed test group. And the checkup could go quiet for a
long stretch while it repaired things, so it was hard to tell whether it was
still working.

**What this fixes for you:**

* **After an update, you can undo it and see a receipt.** The new version is
  recorded like other Dex changes. Undo restores the previous Dex files and the
  previous installed version. Your notes stay as they were. This lands in the
  install people can download now — it was described earlier, but it was not in
  the last published download.
* **New skills work in this session.** You do not have to restart Dex for a
  newly arrived skill to be usable. If your Heydex account is linked, you can
  send `/feedback`. That is no longer limited to a closed test group.
* **Doctor speaks in full sentences while it heals.** Each check has a time
  limit, so a stuck step cannot sit silent. A repair that has already started
  either finishes or fails in place — it does not hang halfway.

## [1.97.2] — 🔎 Dex Lens catalogue tells the complete release truth (2026-08-27)

Dex's architecture inventory could see the optional Pipedrive server and its 15 tools,
but the catalogue used by Dex Lens could not. Separately, the catalogue described the
general `/connect` doorway as available even though Core's security decision still holds
that doorway back.

**What this improves for you:**

* **Dex Lens can account for all 11 connected-tool servers and 146 tools.** Core now
  uses one source of truth for both its architecture inventory and its Lens catalogue.
* **Held work is no longer presented as usable.** The underlying connection manager
  remains visible as parked groundwork, while the unreleased `/connect` instructions
  stay out of the active skill list.
* **The next catalogue has a new identity.** The corrected enriched candidate is
  catalogue version 6 with 115 entries. It is not published by this change.

## [1.97.1] — 🔎 Dex Lens can now see the wider Dex system (2026-08-26)

### After a version update, you can undo it

You could update Dex, have something break, ask to undo, and be told there was
nothing to undo. The update looked finished. Undo had no version to go back to.

**What this fixes for you:**

* **Undo can reverse a version update.** After Dex applies a new version, that
  version shows up in the same undo list as other Dex changes. Asking to go
  back restores the previous Dex files and the previous installed version.
* **Your notes stay yours.** Undo puts Dex's own files back. The notes you
  wrote stay as they were.
* **Undo only offers a version it can still reverse.** If the safety copy is
  still there, Dex will show it. If that copy is gone, Dex says so instead of
  pretending it can go back.

Chris Jackson found that a real version update left undo with nothing to act on.

### Dex Lens can now see the wider Dex system

Dex Lens could see the skills that ship with Dex, but not the connected-tool servers,
scheduled automations, or system engines around them. That made the catalogue accurate
but incomplete, and it left beta testers without a clear picture of which broader Dex
capabilities were active, optional, or deliberately parked.

**What this improves for you:**

* **Dex Lens now receives the full 114-entry Dex catalogue.** It covers 95 skills,
  10 connected-tool servers, five scheduled automations, and four system engines,
  organised around the same eight jobs as before.
* **Optional does not get mistaken for active.** The 29 dormant skills remain marked
  dormant, so Lens can explain that they exist without pretending they are installed.
* **Parked work stays parked.** The ritual-intelligence engine appears for honest
  system awareness but cannot be recommended as an active capability.
* **The trust boundary remains intact.** The catalogue is validated by the released
  Dex Lens contract and signed only inside Dex's protected release process.

The Phase 2 catalogue review and the released Dex Lens v0.1.9 verifier shaped this release.

## [1.97.0] — 🔎 Dex Lens sees every active skill, and Obsidian setup tells the truth (2026-08-26)

Dex Lens could show only a hand-curated slice of what Dex can do, so the catalogue
fell behind the skills that actually ship. Separately, Obsidian setup could say its
Mac background sync was working while it was repeatedly crashing, and a brand-new
vault could have its placeholder pages or Dex's own product notes mistaken for
personal content during wiki-link setup.

**What this improves for you:**

* **Dex Lens now sees all 66 active Dex skills.** They are organised around eight
  clear jobs and come from the exact release people install. Vendor examples and
  dormant optional skills stay out instead of inflating the picture.
* **The broader experimental catalogue stays closed.** Dex has a guarded preview
  of automations, connected tools, and system engines, but this release does not
  sign or publish it before Lens can verify it safely.
* **Obsidian background sync no longer calls a crash “installed.”** Setup pins a
  compatible Python version and checks that the Mac job actually stayed healthy.
* **Wiki-link setup changes only the right notes.** Placeholder pages, Dex product
  files, and code examples are left alone, and recovery points at the exact safe
  copy instead of suggesting a history-rewriting command.

The catalogue audit and two Obsidian setup failures shaped this release.

## [1.96.8] — 🧰 Dex still knows who you are after an update, and Mail search checkup stops a false alarm (2026-08-21)

After the first setup, an update could greet you like a stranger. Your name, role, company size, working style, and focus areas snapped back to “Not yet configured,” even though the settings file from setup still had the real values. Nothing warned you. Separately, Mail search checkup could say the search index was broken when the index was actually current, because the checkup process itself could not read Mail.

**What this fixes for you:**

* **Your profile stays after an update.** Dex rereads the settings you already filled in and puts your name, role, company size, working style, and focus areas back into the main instructions. It no longer pretends you never finished setup.
* **A brand-new folder still starts blank.** Until you finish the first setup, those lines stay empty. Dex does not invent a profile.
* **The notes you added for yourself still survive.** The personal-instructions block is unchanged.
* **Mail search checkup no longer calls a current index broken.** If the index is up to date and only the checkup helper cannot see Mail, Dex says it does not know, instead of telling you Mail search is broken.

Amit Godbole caught the profile wipe by reading the update preview. Chris Jackson found the Mail false alarm. v1.96.7 never shipped a Mac file; this is the first download with these fixes.

## [1.96.7] — 🧰 Dex still knows who you are after an update, and Mail search checkup stops a false alarm (2026-08-20)

After the first setup, an update could greet you like a stranger. Your name, role, company size, working style, and focus areas snapped back to “Not yet configured,” even though the settings file from setup still had the real values. Nothing warned you. Separately, Mail search checkup could say the search index was broken when the index was actually current, because the checkup process itself could not read Mail.

**What this fixes for you:**

* **Your profile stays after an update.** Dex rereads the settings you already filled in and puts your name, role, company size, working style, and focus areas back into the main instructions. It no longer pretends you never finished setup.
* **A brand-new folder still starts blank.** Until you finish the first setup, those lines stay empty. Dex does not invent a profile.
* **The notes you added for yourself still survive.** The personal-instructions block is unchanged.
* **Mail search checkup no longer calls a current index broken.** If the index is up to date and only the checkup helper cannot see Mail, Dex says it does not know, instead of telling you Mail search is broken.

Amit Godbole caught the profile wipe by reading the update preview. Chris Jackson found the Mail false alarm.

## [1.96.6] — 🧰 Your promotion score uses real evidence, and Mail search checkup tells the truth (2026-08-17)

The promotion score could look confident while using made-up points. Skills were always 15. Growth was always 5. Evidence sitting in the Evidence folder — the place career setup itself uses — counted as nothing. Separately, Mail search checkup could look healthy when it could not actually see Mail, or when the search index was missing, empty, or unreadable. And if you record meetings with Wispr, Dex already understood those notes, but settings still refused the word Wispr.

**What this fixes for you:**

* **The promotion score now uses your real evidence.** Files in the Evidence folder count. Skills and growth come from that same evidence, not from made-up points. An empty folder scores 0, not 15 or 5.
* **Mail search checkup tells the truth.** If the checkup cannot see your Mail folder, or the search index is missing, empty, or unreadable, it says so. It no longer calls that healthy.
* **You can name Wispr as where meetings come from.** If that is your recorder, you can say so in settings. This does not connect Dex to Wispr or pull meetings on its own. It only stops rejecting the name.

Two people reported the score and the Mail checkup. A contributor found the Wispr name after Dex already recognised their notes.

## [1.96.5] — 🧰 A brand-new Dex folder can finish setup even if first install left no history (2026-08-14)

A person who had just installed Dex could get stuck in the first setup chat. Dex thought it had finished separating its own files from their notes, but the notes folder had no working history, and the safety copy that should have undone that step was damaged. Continue failed. Undo failed. Setup stopped before they could start.

**What this fixes for you:**

* **Dex can rebuild the notes history from the files still in the folder.** Your notes stay put. Dex does not try to put a damaged safety copy back, and it does not invent a history it cannot prove.
* **Install no longer says it is finished when that history is missing.** If the notes folder still has no working history, install stops and tells you the one repair command to run.
* **Undo tells the truth when it cannot go back.** If the old copy is damaged and the notes history is already gone, Dex says the files are still there and that continuing will rebuild from those files. It no longer claims nothing was moved.

A new user found this minutes after installing. Their notes were never deleted.

## [1.96.4] — 🧰 A clean Mac install finishes, and the desktop app can take over one background job (2026-08-14)

A brand-new Mac could stop during first setup because Dex asked the computer for
a helper it had not installed yet. Separately, the Dex Solo desktop app could not
safely take over one existing Dex background job, so two copies of the same job
could try to run.

**What this fixes for you:**

* **A clean install no longer depends on a leftover extra library.** First-time
  setup checks its own files with tools that are already there, then installs
  everything else in the right order.
* **The desktop app can take over one existing background job without running it
  twice.** It has to prove the old job is stopped first. Giving the job back
  works the same way in reverse.
* **Dex's own checkup stays honest about that handoff.** It ignores the
  handed-over job only while the proof is still valid. If the proof goes stale,
  the normal checkup takes over again.

## [1.96.3] — 🩺 Honest checkups, safer meetings, and releases you can verify (2026-08-13)

This is a reliability release built from ten fixes that were tested together. The theme is
simple: Dex should not guess when evidence is missing, call a broken connection “empty,” or
claim a release identity that does not exist.

### 🩺 Checkups now preserve the useful diagnosis

Several health checks were flattening very different problems into the same generic answer.
A missing Dex module could become package-reinstall advice, a slow semantic-search probe could
make the whole checkup look broken, and Apple Mail list/read could look healthy while its
separate search index was absent or stale.

**What this fixes for you:**

* **The original diagnosis survives.** Missing Dex files, missing third-party packages, and
  optional components now get different explanations and different repair steps.
* **“Could not tell” stays different from “broken.”** A timed-out search probe is reported as
  unknown without contaminating the rest of the checkup.
* **Apple Mail search is checked where search really lives.** Dex validates the configured
  index, its searchable structure, every indexed mailbox's freshness, and safe file
  permissions. The health check reads structural metadata, not message text.

### 📅 Meeting work uses evidence instead of assumptions

Four related faults could make meeting preparation and follow-up look confident while using
the wrong attendee, recorder, calendar state, or event. The fixes now meet at the real
execution seams instead of repeating hopeful instructions in several prompts.

**What this fixes for you:**

* **Meeting prep reads the calendar invite first.** Structured attendee identity is preserved
  through delegated research, so two people with similar names are not silently collapsed.
* **A broken calendar is never presented as an empty day.** Optional absence degrades calmly;
  missing installation, permission failure, and unknown tool errors keep their real guidance.
* **Configured meeting sources are honoured.** Granola is no longer assumed. Provider-neutral
  capture IDs are used when safe, with the full vault-relative Markdown path as the
  collision-safe fallback when two notes share a filename.
* **Capture-to-calendar matching is deterministic and conservative.** A capture can inherit a
  calendar identity only inside the five-minute window, with timezone-aware timestamps and
  title/participant corroboration. Ties, naive timestamps, and events beyond the boundary stay
  unmatched. Join links, dial-ins, access codes, locations, descriptions, conferencing data,
  notes, and raw payloads never cross that boundary.

### 🔒 Local receipts stay private, and malformed tasks stop at the door

Dex can keep a small local record that a capability was attempted, but the helper doing that
work could hang beyond the session-start budget. Separately, a leaked tool-call delimiter could
be accepted as ordinary task text and saved as a corrupted task.

**What this fixes for you:**

* **Usage-attempt receipts are local, bounded, and content-free.** The complete helper process
  is stopped after three seconds, including child processes. Its output is never relayed, it
  does not retry, and this adds no endpoint, token, consent screen, or data collection.
* **Corrupted task payloads are refused before any write.** Known delimiter shapes are rejected
  at the Work tool boundary, while normal task text still round-trips unchanged.

### 🧭 Fresh installs use the right capability identities

The recent brain/vault split left three first-install checks looking for capability sources
under their old identity. Existing upgraded vaults could work while a clean install stopped
before Career, Companies, or Quarter Goals was provisioned.

**What this fixes for you:**

* **A brand-new install completes against the exact current vault sources.** The repair updates
  the identities without weakening provenance checks or accepting a merely similar file.

### 🧾 The permanent release name is finally honest

Dex 1.96.2's catalog promised a permanent download tag derived from the source commit, but the
release is built into a later sanitized commit. The promised name could not exist, and changing
the real tag would have broken older updaters that correctly require the suffix to match the
released commit.

**What this fixes for you:**

* **Published catalog v1 stays frozen and readable.** Existing installations keep the exact
  contract they already understand.
* **New releases use catalog v2's honest pattern.** The exact permanent tag is derived only
  after the release commit exists, then checked locally and again after it is pushed.
* **An empty or unreadable tag observation fails closed.** A release cannot pass merely because
  the remote returned no evidence.
* **Old update paths were tested, not assumed.** Twelve historic Dex versions completed the
  release-shaped Mac journey against this change before it merged.

Thanks to Chris Jackson for the detailed Doctor, Mail, Calendar, and meeting reports and source
patches that exposed most of these trust failures.

## [1.96.2] — 🛡️ Your history saves again, and company networks get an honest answer (2026-08-13)

If you're on a corporate network that intercepts secure connections — Zscaler, Netskope, most large enterprises — or on a hotel or airport captive portal, Dex's daily update check could fail and report that the release evidence was **invalid**. That wording means something specific and alarming: that the version of Dex being offered looks tampered with. It was never true. What had actually happened is that Dex couldn't verify it was really talking to GitHub, because something on your network was sitting in the middle of the connection. Worse, Dex treated it as a permanent verdict and didn't try again, so the check stayed broken for exactly the people most likely to hit it.

**What this fixes for you:**

* **Dex now says what actually happened.** "Dex couldn't verify a secure connection to GitHub. This usually means a network proxy is inspecting traffic." No implication that anything is wrong with the release itself.
* **Dex tries again.** A certificate failure is now treated like a dropped connection: up to three attempts, backing off in between. A transient proxy hiccup no longer ends your update check.
* **Dex still refuses to trust a certificate it can't verify, and there is no way to turn that off.** This release changes what Dex *tells* you and whether it *retries* — it does not change what Dex is willing to trust. There is no setting, visible or hidden, that makes Dex skip certificate checking, and there deliberately never will be: if something really is intercepting your connection to GitHub, that is exactly the moment Dex should stop.
* **When something does go wrong, it's now diagnosable.** Update failures were being recorded as a bare category with the underlying error thrown away, which is why this particular fault took hours to track down. The underlying message is now kept — trimmed, single-line, and with anything credential-shaped stripped out before it's written anywhere.
* **Several other failures stop being mislabelled too.** A missing file, a permissions problem, or a timed-out command were all being filed under the same "invalid evidence" heading as a genuinely bad release. Each now reports as itself.

Chris Jackson found a second regression before this release went out: the rules Dex ships for its own source repository were also being copied into people's vaults. Those rules told Git to ignore the folders where their inbox, goals, tasks, projects, areas, resources, and archives live. The session snapshot hook could sometimes force past that rule, but an ordinary Git save refused the files outright — exactly when someone needed their local history as a safety net.

**What this fixes for you:**

* **Every personal working folder is tracked again.** Your inbox, goals, priorities, tasks, projects, areas, resources, and archives can all be saved in your local Git history after an install or update.
* **Dex's own files stay out of your personal history.** Product files delivered inside Resources are still excluded, while your own notes beside them remain trackable.
* **Secrets remain excluded.** Files such as `.env` stay ignored; repairing personal history does not weaken the privacy boundary.
* **The release now proves the real recovery path.** The test installs the shipped rules through Dex's updater, creates real user and product files, commits them with Git, and inspects the resulting history. Removing the fix makes that test fail at the same command users hit.

Thanks to Chris, who traced the missing-history symptom back to the generated vault rules and contributed both halves of the correction.

## [1.96.1] — 🔎 Lens can read every role and planning capability (2026-08-13)

The v1.96.0 catalogue was correctly signed but Lens refused it before deployment: two quarterly-planning requirements used Dex's internal underscore spelling instead of the public catalogue's hyphenated ID format. The canonical Lens URL stayed on the already-proven v1.95.2 catalogue, so nobody received the rejected file.

**What this fixes for you:**

* **The complete 55-capability catalogue now uses the exact contract Lens reads.** Quarterly planning and review keep their real room dependency, expressed as the valid `quarter-goals-room-enabled` requirement.
* **The producer now catches this class of mismatch before signing.** Host requirements must use Lens catalogue IDs, duplicates are refused, and the exported cross-repository schema carries the same identifier and uniqueness rules as Lens's runtime verifier.
* **The correction supersedes the rejected signed file honestly.** Catalogue version 3 replaces version 2 rather than rewriting the published v1.96.0 artifact.

## [1.96.0] — 🧭 Lens can now find the Dex built for your role (2026-08-12)

Dex Lens is the private guide that looks at your own AI setup and suggests useful Dex capabilities without changing anything. Its first expansion covered the everyday work almost everyone shares. This release adds the next layer: thirty adoptable capabilities for sales, product, marketing, engineering, finance, customer success, operations, design, career development, and quarterly planning.

**What this changes for you:**

* **Lens can recommend a role pack instead of a generic pile of commands.** It now understands work such as account planning, campaign review, architecture decisions, month-end close, customer health, operational metrics, and design-system review. Those skills remain off until you choose to adopt them.
* **Optional rooms are visible without pretending they are standalone switches.** Career and quarterly-planning skills are presented as the bundles they really are, including the setup and connected tools each room needs.
* **Every new recommendation says what is and is not proved.** All thirty additions have shipped instructions and adoption support, but none is labelled behaviourally verified yet. Lens will show them as *supported* until a real workflow test earns the stronger label.
* **The thinner role skills now have real working methods.** Seventeen short prompts were expanded with source discipline, explicit uncertainty, role-specific calculations or review methods, human authority boundaries, and recovery checks. Thirteen already-deep skills had their remaining evidence and safety gaps closed.
* **A changed dormant skill can no longer slip into the catalogue or an optional room.** Role packs resolve through Dex's release catalogue, while room skills carry exact current and published prior-release identities so a legitimate upgrade works without treating custom bytes as Dex-owned. Activation checks every source and target before changing anything, records the exact mutations, and rolls its bounded changes back if a later step fails.
* **Career evidence and resume exports now stop at the human boundary.** The career hook surfaces a sourced candidate instead of silently saving it, and asks before any evidence is added. Resume exports use a new filename when one already exists, verify the saved bytes, and never overwrite the earlier file.
* **Setup now survives an interruption without pretending it finished.** Onboarding and room changes reject links or malformed paths before touching the vault and refuse to continue when the lifecycle authority cannot run. Each bounded stage uses Dex's durable transaction record: a hard stop is recovered on restart, the completion marker appears only after the substantive setup is in place, and a committed catalogue adoption can rebuild a receipt lost in the final instant. Receipts name every committed transaction and every path that actually changed.

Lens still works the same way at the trust boundary: it reads the signed public catalogue, examines the person's own system locally, and offers advice. It does not receive their private working material or apply a recommendation for them.

## [1.95.2] — 🔎 Dex Lens now sees more of the work Dex can help with (2026-08-12)

Dex Lens is the private guide that looks at your own AI setup and suggests useful Dex capabilities without changing anything. It previously knew about six things Dex can do. It now knows about twenty-five: the everyday work around reviews, meetings, commitments, decisions, market thinking, and keeping your work recoverable.

**What this changes for you:**

* **Lens can make much more useful suggestions.** It can now recognise the routines around closing a day or week, preparing for and closing a meeting, following through on commitments, recording decisions, starting an initiative, understanding your market, and recovering your work when something goes wrong.
* **The proof labels now mean what they say.** A capability is called *verified* only when a test exercises that capability itself. Tests that check its instructions or a related safety mechanism are still useful, but Lens calls them *supported* instead. A missing or vague evidence link stops the catalogue from being published at all.
* **Nothing starts changing your own setup.** Lens remains a private, read-only guide. It does not send your working material to Dex or apply a recommendation for you.

### 🧪 The catalogue is tested before a release can burn a version number

The signed list that Lens downloads is now rehearsed in the same release environment before a version is created. Dex also checks its update-repair route from the messy kind of terminal environment a real person uses, rather than only from an unusually clean test setup. Those checks make a failed release stop before it can appear ready to download.

## [1.95.1] — 💾 Session snapshots actually save now — plus first-party backups, Pipedrive, and roomier daily rituals (2026-08-12)

A larger release than usual: six pieces of work landed together, four of them from Chris, who has been running Dex hard and reporting what broke. Each is written up in full below.

### 💾 If you switched on session snapshots, they never once saved. They do now.

There is an optional setting that saves your vault to its own local history at the end of every session, so you can go back through your own edits. If you turned it on, it has never worked — not once, for anyone, since it arrived on 21 July. Dex's own list of files to leave alone covers the folders your notes actually live in, and the save step gives up completely the moment it touches one of them. It reported that failure honestly every single time, at the one moment nothing was listening: as the session closed.

**What this fixes for you:**

* **Session snapshots save your notes, including the ones you wrote today.** Both halves of the fault are fixed: the save no longer refuses on your own folders, and it now finds notes you have only just created rather than silently skipping them. A snapshot that quietly saved nothing new was the more dangerous half, because it looked like it had worked.
* **Nothing private got swept in to make that work.** Your keys, saved sign-ins, deal caches from connected tools, and per-tool settings are still deliberately left out, and a new check exists purely to keep it that way. Only the folders your notes live in were opened up.

Found by Chris, who spotted the feature enabled, no history being written, and no error anywhere — then traced it to the exact cause. Nothing you saved before this release was lost; the snapshots simply never happened, and your notes were untouched throughout.


### ⚡ Big vaults get ready to update in seconds instead of minutes

Before Dex updates itself, it reads through your vault to find everything you have personally changed or added, so that your own work is protected rather than overwritten. On a big vault that step had been taking far longer than its size warranted: doubling the number of files made it four to eight times slower rather than twice as slow, so it got worse the more you put in. On a vault of around a hundred thousand files it was spending about four minutes on that one step.

**What this fixes for you:**

* **The check before an update finishes far quicker.** Measured on a vault of about a hundred thousand files, the slow step went from roughly four minutes to roughly twenty seconds. The larger your vault, the larger the saving — small vaults were never really affected.
* **It now slows down in step with your vault instead of ahead of it.** Dex was re-reading the same long list from the beginning once for every file it considered. It now looks that list up directly, so the time grows steadily with your vault rather than running away as the vault fills up.
* **Nothing it decides has changed.** The step examines exactly the same files and reaches exactly the same conclusions as before — only the waiting is different.

Found by Dex's own overnight performance check, which had been reporting this step as over its time limit every night since it was introduced.

### 🗄️ Your notes now back themselves up, and Dex tells you loudly if that ever stops

Until now, everything in your vault lived on exactly one computer. That's the right privacy posture, but it made a failed disk a total-loss scenario, and the only alternative on offer (a private code-hosting account) was the wrong ask for most people. Worse, backups have a cruel failure mode: on a real vault that pioneered this feature, the scheduled backup quietly stopped for ten days and nothing noticed. This release is built around never letting that happen silently again.

**What this fixes for you:**

* **Backups to anywhere that looks like a folder.** Run `/backup-setup` once and Dex archives your whole vault, on a daily schedule, to OneDrive, iCloud Drive, Dropbox, an external disk, or (for those who want it) directly to a cloud storage service. Recent copies are kept for accidents, weekly and monthly copies for problems you only notice late, and old copies are tidied away automatically. The newest copy is never deleted, no matter what.
* **Every backup is provable, not hopeful.** Each copy is checked as it's made, your vault's full edit history travels with it and is verified as complete, and fingerprints are stored so damage in storage is detectable. Dex checks the fingerprints belong to the copy in front of it, so a mix-up in a busy synced folder can't make a damaged backup look sound. `/backup-restore` goes further: its test mode fully unpacks a backup into a throwaway folder to prove a restore actually works, without touching anything of yours.
* **A backup that stops working — or quietly stores less than it should — can no longer hide.** Every run, good or bad, writes a record, and `/dex-doctor` reads it: if the last backup failed, if the newest good one is more than two days old, or if a run saved your notes but couldn't save something else, you're told plainly what happened and how to fix it. Silence now means healthy, not unchecked. Your notes are always saved even when another part of the backup can't be, because they're the part you can't rebuild.
* **Restoring never gambles with your live vault.** A restore always lands in a fresh folder you choose, for you to inspect and move into place yourself. If unpacking can't finish, Dex says why in a plain sentence and clears away the half-finished folder, so you're never left with something that looks like your restored vault but isn't all of it.
* **Nothing sensitive rides along to the cloud.** Your AI keys, saved sign-ins (such as a connected Google account), and any key or certificate files are deliberately left out of every backup, so none of it ever sits in a synced folder. The short restore guide travels inside the backup itself and covers what to re-enter on a new machine.

Very large vaults are handled a piece at a time rather than loaded whole, so size isn't a barrier.

Thanks to Chris, who proposed this, built it, ran it on his own vault first, and whose ten silent days shaped the design.


### 🤝 Dex can work with your Pipedrive deals, and never behind your back

If you keep deals in Pipedrive, you have been keeping them twice: once in the system your company reports from, and once in the notes where you actually think about the deal. The two drift apart within days, and reconciling them by hand is exactly the admin nobody does on a Friday afternoon. Chris built this to solve it for himself and offered it back.

**What this adds for you:**

* **Ask Dex what is really in your pipeline.** Connect Pipedrive once (`/pipedrive-setup`) and Dex can read your live deals: stage, value, likelihood, close date, owner, and recent activity. Your weekly review, meeting prep and daily plan can all draw on the real numbers instead of whatever was last typed into a note.
* **One reconciliation instead of two arguments.** `/pipeline-sync` puts your deal notes and Pipedrive side by side, shows you every place they disagree, and lets you choose which one is right, deal by deal. The principle throughout: Pipedrive is trusted for the numbers, your notes are trusted for the strategy, and neither is ever silently overwritten by the other.
* **Nothing reaches your company's system without you saying yes.** Every change Dex could make to Pipedrive is shown to you in full first, exactly as it would be sent, and goes nowhere until you approve that specific change. This is deliberate: for most people Pipedrive is a shared company system where a surprise edit is a real problem. Showing you the change is also what happens by default, so the safe path is the one Dex takes when anything is unclear — a muddled instruction or a retry after a hiccup costs you a second look at a preview, never a surprise edit.
* **Dex will never delete one of your deals.** It can move a deal to won or lost when you ask, because that is ordinary pipeline upkeep. Removing a deal from your company's system is not something Dex will do on your behalf at all, whatever it is asked — that one stays yours, in Pipedrive.
* **A slow or blocked connection can't turn a half-read pipeline into a false all-clear.** If Dex can only reach some of your deals, or your pipeline is longer than one look can cover, it says so plainly and names what it couldn't see. It will not tell you a deal is up to date when it never managed to read it.
* **Creating new deals stays switched off until you decide otherwise.** Dex can update existing deals out of the box, but creating new ones is off by default and takes a deliberate change to your settings to enable. Same reasoning: adding a deal to a shared company system is a bigger step than updating one, and it should be your call, not a side effect.
* **Your access key is kept in your Mac's keychain,** not in a file in your notes, and never appears in any note, log or report Dex writes.

Thanks to Chris, who built and hardened this before offering it upstream (requested in issue #360).


### 🧺 Your daily plan stops running out of room as your vault grows

The big daily rituals (planning your day, reviewing it, closing the week, prepping a meeting, processing your meetings) work by reading a lot first: your calendar, your tasks, your notes, your mail, your meeting history. In a young vault that reading is light. In a vault with a year or two of history, it can be so much material that Dex fills up on the reading alone and has nothing left for the part you actually came for. The failure is quiet: sessions get slower and shallower, and on the worst days a review dies halfway through and has to be rebuilt the next morning. One long-time user measured a single day of these rituals and found that of everything Dex read, less than two percent actually needed to stay in the conversation.

**What this fixes for you:**

* **The reading now happens in a side room, not in your conversation.** Each of the five heavy skills sends a helper off to do the bulk reading and come back with just the findings. The helper's workspace is cleared the moment it finishes, so your conversation keeps its room for the thinking, the writing, and the back-and-forth with you.
* **The conversation itself doesn't change.** These skills still run right where you're talking, still see what you've already discussed and decided this session, and still ask you every question they used to ask. Only the silent bulk reading moved.
* **If the helper ever fails, you still get your plan.** Dex says so plainly and does the reading the old way in the conversation instead. A hiccup in the new route never means a missing plan or review.
* **Meeting processing keeps updating your people pages.** Dex can't count on its usual automatic bookkeeping for work done in the side room, so the helper is told to do that bookkeeping itself. Two new automatic checks now guard the arrangement: one makes sure the two halves of each skill can never quietly drift apart in a future release, and one makes sure the helper is only ever told to use tools Dex actually has — a wrong name would have meant a whole source, such as your calendar, going missing with no error shown.
* **Nothing gets written into your vault on trust.** Where the helper adds tasks from your meeting notes, it now has to confirm each one landed correctly before it marks that meeting finished, and anything you'd normally be asked about — a commitment you mentioned in passing, a focus item that isn't a task yet — comes back to you for a yes before it becomes real.

The same steps run in the same order on a small or young vault, with more headroom for the day the vault gets big. Being honest about what's measured: the reading cost above was measured on a real, mature vault; the improvement to your conversation's headroom follows from moving that reading out of it, and hasn't been measured side by side.


### 🧹 Your list of changes stays yours — Dex's own files stop showing up in it

Chris found his vault's change list crowded with dozens of files he never touched — Dex's own product files, freshly rewritten by an update and showing up as if they were his edits. The cause: the file that tells your vault what to overlook is written for the team that builds Dex, and it deliberately keeps Dex's own files visible there. Inside *your* vault that's backwards — one broad "save everything" moment quietly folds hundreds of Dex files into your private history, and every update after that dirties them all again.

**What this fixes for you:**

* **Dex's files no longer masquerade as your changes.** When an update refreshes that overlook-list in a vault, Dex now appends a clearly marked section telling your vault to disregard its product files — while everything of yours, including your custom skills and custom connections, stays visible and versioned exactly as before. The section is rebuilt from Dex's own ownership rules on every update, so it can never drift out of date.
* **A background bookkeeping file stops appearing as something new to save.** The small timestamp Dex keeps to know when your search index was last refreshed is now overlooked like the rest of Dex's working state.
* **If Dex's files were already folded into your history, no more will join them.** This change stops the leak; it can't undo what a past update already captured, so those particular files keep appearing as changed for now. Releasing them — without deleting a single file from your folder — is the next piece of work.

Thanks to Chris for the report, traced from a single noisy update all the way to the root cause.


### 📦 A new version is never announced before the files you download exist

When Dex put out a new version, the announcement page appeared within seconds — but the files your copy of Dex actually downloads to update or repair itself were prepared separately, after the full test suite had run, and attached only afterwards. So there was always a window where the newest version was announced and undownloadable, and if those tests failed or got stuck waiting behind another long-running check, the window never closed. That is what happened on 11 August: version 1.94.0 sat at the top of the releases page for about ninety minutes with nothing attached to it, while Dex's own emergency repair instructions pointed at a file that came back "not found". The person most likely to hit that is someone whose update is already broken.

**What this fixes for you:**

* **"Newest version" now means the files are actually there.** The release page is created hidden. The downloads are attached to it, each one fetched back off the page and compared against what was prepared, and only then does the page become visible. There is no longer a moment where you can see a version you cannot download.
* **A release that goes wrong now leaves nothing published at all.** If any part of it fails, the release simply stays hidden until someone fixes it. Before, a failure left a half-finished release sitting at the top of the page looking like the current version.
* **Your download is verified before it is offered, not after.** Each release includes small companion files that let you confirm a download arrived complete and unaltered. Dex now checks those against the real files before the release goes public, so the verification step in the repair instructions cannot fail on something Dex itself published.
* **Something now keeps checking the real download links.** A standing check fetches the newest release exactly the way your copy of Dex would — including the precise links written into the emergency repair instructions — and raises the alarm if any of them is missing or damaged. It runs hourly on the machine that watches Dex's releases, with a second, slower copy running on GitHub itself in case that machine is off. A half-published release is caught in minutes to an hour or so, rather than whenever someone unlucky runs into it.
* **A release waiting its turn now says so.** Before releases go out, Dex runs a long rehearsal that replays real historic updates, and that rehearsal occupies the release lane for several hours. A release queued behind it now explains that on its own page, so it reads as waiting rather than broken.

### 🔍 Dex stops blaming your settings file for something else being missing

When a supporting component Dex relies on was absent, Dex reported that your settings
file was damaged. Two completely different problems wearing the same message, and the
one you would have gone looking for was the wrong one. The missing component is now
named as exactly that, everywhere that message can reach you.

Thanks to Amit Godbole, reporting for the first time.

### 🩺 Doctor stops giving an all-clear that an update would refuse

Doctor's update-readiness check worked out its own answer instead of asking the part of
Dex that actually performs updates. So it could tell you that you were ready at the very
moment a real update would have refused. It now asks the same gate the update itself
uses, and reports a problem when there is one.

Also thanks to Amit for this one.

### 📅 A ritual confirmed on Sunday morning no longer loses Sunday evening

When you confirmed a recurring session, Dex decided which upcoming ones to prepare for
using a window that stopped at the current time of day rather than the end of the day.
On a Sunday that collapsed the window onto the moment you confirmed, so a session later
the same day quietly got no preparation at all.

### 🔒 A safety check that could not start now starts

Dex's automatic behaviours — including the guard that refuses dangerous commands — were
found using a location relative to wherever you happened to be working. Run something
from a subfolder and the guard could not launch: a safety control that was quietly not
there. Every one is now anchored to the project itself, and a test stops a relative path
coming back.

### 🧭 One place to look when something seems wrong

The guide now says plainly what to reach for: `/dex-doctor` first when something seems
broken, `/feedback` when it looks like a genuine Dex bug — with the privacy promise
spelled out, so you know what does and does not leave your machine.

**A note on version numbers.** 1.95.0 was withdrawn before anyone could download it: its files were built from the wrong snapshot of the code, and a safety check caught that before the release became visible. Nothing was ever published under that number. Everything described in this section reached you in 1.95.1 instead.

---

## [1.94.0] — 📦 Moving your Dex folder no longer locks you out of updating (2026-08-11)

Dex writes down where your vault lives. Move that folder, rename it, or work from a copy of it, and the note still points at the old place — and Dex was reading that mismatch as damage. It refused to update at all, with a message that didn't say why. A user hit this while rehearsing the rescue route on a duplicate of his own vault, and spent an hour reading Dex's code to work out which of its nine checks had failed.

**What this fixes for you:**

* **A vault you moved, renamed, or copied updates normally again.** Dex now treats that note for what it is — a stale reminder of where the folder used to be — and writes the new location down the next time it updates. You don't have to put the folder back, and nothing about your files or your history has to change. Anything that would signal real damage is still refused exactly as strictly as before; only the out-of-date location became forgivable.
* **When Dex does refuse, it tells you which thing is wrong.** These refusals used to end with "Dex will not guess how to convert it" and nothing more. Each one now names the specific file or folder that didn't check out, and says what it expected to find there — so the next step is obvious in a minute rather than an hour.
* **Trying the rescue tool without answering it no longer looks like a crash.** Starting it with its input closed — the ordinary way to watch how far it gets before you commit to anything — produced a page of programmer error text. It now stops with the same single plain sentence as every other stop, saying that nothing was changed because it couldn't read an answer.
* **A stray warning about task numbering no longer interrupts a rescue.** The rescue tool's output opened with an alarming note that had nothing to do with updating: a different part of Dex talking over the top of it. It no longer reaches you there, and the rescue tool's own messages are unaffected.
* **The rescue route now says up front that it takes two runs.** Finishing the rescue tool puts you on a release from 4 August, not the newest one; a second, ordinary `/dex-update` covers the rest. The guide now says that before you start and the tool says it when it finishes, instead of hinting at it afterwards.

Thanks to Jim, who checked all nine conditions by hand against both his real vault and the duplicate, found that only the recorded location differed, then proved everything behind that check was sound by correcting that one line and re-running.

---

## [1.93.3] — 🗣️ Tell Dex something's broken however you like (2026-08-11)

Setup now promises that if something goes wrong you can just say so in your own words. That promise needed the other half: Dex reliably recognising a description of a fault as a fault. Until now it leaned on you using the words "report this" or running the command — which is exactly the homework the whole feature was built to remove.

**What this fixes for you:**

* **"The meeting sync is doing something weird" is enough.** Ordinary descriptions — this keeps breaking, it stopped working, that's not what I asked for, it did that again — now get treated the way the magic words always were: Dex looks into it on your machine and, if the cause is a fault in Dex, offers to write it up for you.
* **A fault and a wish go to different places.** "I wish Dex could do X" still becomes an idea in your own list. "X stopped working" goes to the team as a bug. If you say both in one breath, Dex handles the fault first and keeps the idea.
* **It won't file a report about your life.** "My calendar is a mess" or "this project is a disaster" is about your work, not a fault in Dex, and never becomes a report. Neither does an outside tool having a slow day, unless Dex's own handling of it is at fault.
* **A setup problem gets fixed, not filed.** If the cause turns out to be something not yet connected on your machine, Dex fixes it with you — or points you at the checkup — instead of sending the team a report about your own setup.
* **Nothing is sent without you seeing it.** Reports that start this way follow exactly the same rules as any other: you see the whole thing first, and it can only contain the same fixed list of ingredients.

Dex now offers once per problem, and drops it if you say no.

---

## [1.93.2] — 🔗 Two dead links in your first-week reminders now go somewhere (2026-08-11)

If you accepted the optional calendar reminders during setup, two of them — the one teaching the HARVEST trick, and the one about making Dex argue against your decision — linked to guide pages that don't exist. Clicking either gave you a "page not found" in your first week, which is the worst possible moment to look unfinished.

**What this fixes for you:**

* **Both links now land on the prompt they're teaching.** They point at the "prompts to steal" page, at the exact section holding that prompt — the HARVEST wording in one case, the argue-against-me wording in the other. That page was always the right home; the reminders just pointed at page names that were never built.
* **It can't happen again quietly.** A check now runs with every change and fails if a reminder links to a guide page that isn't published, naming the page.

Nothing else changed, and your calendar reminders are untouched — reminders already in your calendar keep their old text until you regenerate them.

---

## [1.93.1] — 💬 Setup now shows you how to get something fixed (2026-08-11)

Dex finished setting itself up without ever telling you what to do when Dex itself goes wrong. There was one line about it in the sign-off, easy to miss and gone forever once the screen scrolled. So people hit a problem, assumed it was theirs to live with, and never said anything — and a fault nobody reports stays broken for everyone who has it.

**What this fixes for you:**

* **You learn you can just say it.** Setup now explains, near the end, that if something misbehaves you describe it however you like — "the meeting sync is doing something weird" is plenty. Dex looks into it on your machine, writes the report for you, and shows it to you before anything is sent. If Dex doesn't pick it up as a bug, saying "report this" gets you there.
* **You find out what happens after you send one.** Your report arrives on the Dex team's private desk with a reference number. If they need one more detail, the question comes back to you the next time you open Dex, and Dex can go and find the answer and show it to you before it goes. You can ask how your reports are doing whenever you like, and when a release contains your fix, Dex opens with the news and the version that has it.
* **The privacy line is said out loud, with the full list a click away.** Nothing from your notes, meetings, people or your conversations with Dex ever goes into a report. Setup says so plainly and links the guide that lists every single thing a report is allowed to contain.
* **You meet the checkup before you need it.** Setup introduces `/dex-doctor` for the times when nothing looks broken but something feels off — it tells you honestly what's working, what's switched off, what's broken and what it couldn't check, then repairs what it can without touching your notes.

Every promise in that new part of setup was checked against the code that has to keep it, so what Dex tells you at the start is what actually happens later.

---

## [1.93.0] — 🌉 The rescue bridge for stuck installs actually starts now (2026-08-11)

Dex's rescue bridge — the one-time tool that gets a very old install updating again — clears out its surroundings before it runs, so nothing already on your machine can quietly steer the update. The last release taught it to stop safely instead of spinning forever when that clean start didn't take. It duly stopped, and told a user it couldn't continue. The cause turned out to be the cleaning itself.

**What this fixes for you:**

* **The bridge gets past its own front door.** Clearing the surroundings removed the setting that tells a program which characters and alphabet to expect, and the language Dex runs on quietly put its own replacement back. The bridge saw a setting it hadn't put there, assumed something had interfered, and stopped. It now asks for that replacement not to happen, and pins character handling directly instead — so the clean start it asks for is the clean start it gets.
* **Two harmless leftovers no longer halt an update.** Apple's system stamps a text-encoding marker onto every program it runs, and there is no way to switch that off. The bridge now recognises that marker, and the character setting above, for what they are — the machine's own housekeeping, not something that arrived with you — while still refusing anything that could genuinely redirect an update somewhere else.
* **If it ever does stop, the message is worth something.** The single line it prints now says plainly that your vault is untouched and that the line itself is everything the Dex team needs in order to fix it.

Thanks to Jim, whose measurements pinned the cause exactly — including that it would have happened on any Mac, not only his.

## [1.92.0] — 🔢 Task numbers no longer stop counting at 999 (2026-08-10)

A user with a well-used vault found that once his tasks passed number 999, every new task got the same number — four collisions in one day. His report arrived with the diagnosis already done (thank you, Martin), and it checked out exactly.

**What this fixes for you:**

* **Task numbers now count past 999, forever.** Every part of Dex that reads a task's ID assumed the number part is exactly three digits, so the ID generator couldn't see anything above 999 and kept handing out 1000. The assumption is gone from all sixteen places it lived — the generator, the task sync layers, and the automation helpers — and numbering simply continues: 1000, 1001, and onward. Existing task IDs don't change.
* **Task 100 can no longer be mistaken for task 1000.** Looking up a task matched partial numbers, so acting on one task could quietly touch another whose number merely started the same. Matching is now exact — this one was waiting to bite anyone the moment they crossed a thousand tasks.

## [1.91.0] — 🔐 The file holding your AI keys is now private — and the checkup finally sees it (2026-08-10)

If you gave Dex an AI key so meetings get analyzed in the background, that key sat in a small file at the top of your vault that other accounts on the same computer could read — and Dex's own checkup couldn't see the key at all, so it reported "no key" and recommended you put one exactly where it already was.

**What this fixes for you:**

* **Only you can read your key file now.** Every place Dex creates or updates that file makes it private to your account, and the checkup (`/dex-doctor`) safely tightens an existing file that was left open — without reading or changing anything inside it. In the two cases where fixing it automatically would be wrong — the file belongs to a different account, or it's a shortcut-style link to a file elsewhere — the checkup reports the problem and gives you the exact command instead of guessing.
* **The checkup stops calling a configured key "missing."** The health check now looks in the same place the background features actually read the key from, so a key you've already set up is recognised instead of reported absent. The key itself never appears in any report or log — the check only confirms one exists.
* **Advice that no longer points you wrong.** Wherever Dex tells you to add an AI key, it now also tells you to keep that file private — and it's honest that Dex's encrypted credential storage doesn't yet feed these background features, so the file is still the right place for now. Moving those keys into encrypted storage is a separate, deliberately unhurried piece of work.

Thanks to Chris, whose report mapped the whole problem — including the parts this release fixes and the deeper move it defers.

## [1.90.0] — 🧭 Clearer rescue directions for stuck older installs (2026-08-10)

The update-rescue guide (the page that helps when `/dex-update` refuses) sent some stuck installs down a road that couldn't work — and, in one rare case, a road that could cost files.

**What this fixes for you:**

* **The guide now checks your vault's shape first.** Installs where Dex's code already lives in its own private store were being pointed at a manual Git route that cannot work for them (its first command fails on those vaults); they're now sent straight to the supported one-time bridge, whatever version they're on.
* **The oldest versions go to the bridge, never the old manual route.** A detailed report showed that versions before v1.62 hit a safety refusal the manual route can never satisfy — and that forcing past that refusal silently deleted three of the reporter's personal files (recovered from their own backup, nothing lost). The guide now says plainly: if you see that refusal, stop and use the bridge, which recognises those exact older versions and protects personal files by design.

## [1.89.0] — 🪟 Windows stops raising false alarms (2026-08-10)

Two detailed reports from the community, one theme: on Windows, Dex's health checkup declared a perfectly healthy install broken. Both were false alarms — Dex behaved slightly differently on Windows than on Mac in a handful of invisible places — and both are fixed. Thank you to the Windows user who filed them.

**What this fixes for you:**

* **The checkup stops insisting your install doesn't match its release.** On Windows, the standard way of keeping files on disk quietly stores text in Windows' own format. Dex's integrity checks compared those files against the original release and reported a mismatch — every time, on every Windows machine — which cascaded into a whole page of "broken" verdicts across the update and adoption tools, and could brand files you never touched as "modified by you". Everywhere Dex checks its own files against a release — the install record, optional capability files, and the modified-or-not verdict on each file — it now recognizes Windows formatting for what it is: the same content, stored the Windows way. Files you actually edited are still caught exactly as before.
* **The doctor stops blocking itself.** While running its checkup on Windows, Dex could trip over its own safety lock and refuse to finish, reporting "another Dex process is already changing this vault" — where the "other process" was the checkup itself. The cause was one internal bookkeeping step that works on Mac but simply doesn't exist on Windows; it turned out to be attempted in ten different places, so fixing only the first would have moved the failure one step down the line. All ten now handle Windows properly, and a failed attempt cleans up after itself instead of leaving a confusing leftover behind.
* **Checking on another Dex process can no longer harm it.** The way Dex asked "is that other process still running?" was safe on Mac but on Windows could actually shut the other process down. Dex now only looks — it can never touch.

These fixes were verified with tests that simulate the Windows behavior, not on a live Windows machine — if you're on Windows and still see either symptom after updating, please run `/feedback`.

## [1.88.0] — 🔄 An update now clears its own stale paperwork (2026-08-10)

A wonderfully thorough field report (reproduced twice, traced to the exact line) showed that after every update, a small internal note recording "this version is active here" still named the old version, so the next planning or undo request was refused until a separate repair ran.

**What this fixes for you:**

* **An update now clears the outdated note as its final step.** The moment the new files are safely in place, the note the old version left behind is removed — and the very next thing you do writes a fresh one for the new version. Plans, undo, and unattended nightly updates no longer trip over the previous version's paperwork, and there's no gap where your install disagrees with itself.
* **Clearing the note can never block an update.** If the note is unreadable or can't be cleared, the update still completes exactly as before — tidying up is never allowed to veto an update that already succeeded — and Dex's existing self-repair still fixes the note the next time it's read.

## [1.87.0] — 🔄 Note-syncing survives busy days, and calendar permissions work again on newer Macs (2026-08-10)

A community member sent in two unusually sharp bug reports, each diagnosed right down to the fix. Both are in this release — thank you, Chris.

**What this fixes for you:**

* **The helper that syncs your ticked checkboxes stops dying on busy days.** The background helper that notices when you tick a task done in Obsidian and updates it everywhere could crash whenever lots of files changed at once — a big meeting-processing run, a reorganization, any burst of activity. Your Mac restarted it each time, so it limped along for months looking healthy while quietly missing changes at exactly the busiest moments. It now takes a calm snapshot of what's waiting, works through that, and anything that changes while it's working is simply picked up in the next pass — nothing crashes, nothing gets dropped.
* **Dex can actually ask for calendar and reminders permission on newer Macs.** Apple changed how apps must request calendar access, and Dex was still asking the old way — which newer Macs refuse instantly without ever showing you the permission window. So anyone on a recent Mac, a new machine, or who had reset their privacy settings could never grant Dex calendar access, no matter how many times they tried. Dex now asks the new way on Macs that support it, and the old way still works on older ones.
* **When calendar access is denied, you're told what to do about it — not "Exit code: 1".** Dex has always written a helpful explanation when access is refused ("Calendar access denied. Enable in System Settings → Privacy & Security → Calendars…"), but the part of Dex that relays errors was looking for it in the wrong place, so all you ever saw was a bare "Exit code: 1". The real guidance now reaches you — which matters twice over, because it's how you'd discover the permission problem above.

## [1.86.0] — 🧭 The checkup now sees all your background jobs — and stops crying wolf (2026-08-10)

Three community bug reports showed the same pattern from different angles: Dex's health checkup could miss real problems with background jobs while flagging healthy things as broken. This release makes the checkup match reality in both directions. Thanks to the three reporters whose unusually precise write-ups made these fixes straightforward.

**What this fixes for you:**

* **Background jobs you set up yourself are now watched.** The checkup used to recognize only the background jobs Dex ships. If you scheduled your own Dex automations under your own names, they were invisible — a silently dead job read as "healthy, nothing to monitor," the exact failure the check exists to catch. Now any background job that works on this vault is checked no matter what you named it (jobs from Dex's earlier name are recognized too), and the checkup says plainly which jobs it can audit for freshness and which it can only confirm are running. Other products' background jobs are never touched — even a damaged one can't confuse Dex's own checkup.
* **Moving your Dex folder no longer strands background jobs in limbo.** After a folder move or rename, Dex would warn at session start that background jobs still pointed at the old location and send you to /dex-doctor — which then reported everything fine, because it treated those very jobs as belonging to some other install. Now the session-start warning and the doctor use one shared detector, so anything the warning fires on the doctor can see: it reports the job as broken and offers to repoint or remove it with your approval — including jobs only half-fixed by an earlier move. (In the report that surfaced this, seven jobs had been running against a dead folder for a day while the checkup said nothing was broken.)
* **"Modified shipped files" stops accusing files you never touched.** The checkup compared your files against an out-of-date reference point, so files that were exactly what your installed version ships could be flagged as modified — alarmingly, including the files that handle credentials — and real changes got lost in the noise. The comparison now uses the version you actually have installed, so the list only names things you actually changed — and a vault accidentally carrying files from a version you haven't installed yet is still called out rather than waved through.
* **When the one-time file-bookkeeping cleanup is blocked, it now tells you why.** Its safety gate used to refuse with a bare count mismatch, leaving you to guess which files were responsible. It now lists the exact files, notes which expected files never existed in your vault at all, and shows the one command that clears each extra file — the gate itself stays just as strict.

## [1.85.0] — 🫀 Health checks that ask "did it work?" — and don't wait until tomorrow to tell you (2026-08-10)

Yesterday's release fixed a background sync that had been failing silently for six days while every health check stayed green. Today's release fixes the deeper problem: health checks that measured the wrong thing, and health news that only arrived when you started a fresh session.

**What this fixes for you:**

* **Every background job now makes a promise Dex can audit.** Each of Dex's recurring background jobs — meeting sync, the nightly self-check, the update watcher, and the rest — now declares how often it should succeed and where it leaves its receipt when it does. The health checkup reads the receipts. A job that keeps running but never succeeding now shows up as broken, not busy. And Dex refuses to ship any new background job that doesn't make this promise, so the next feature is watched from day one.
* **Bad health news finds you mid-session.** Health used to speak only at the start of a fresh session — if you lived in one long conversation for days, you heard nothing. Now Dex takes a tiny glance at its own latest checkup as you work (a glance, not a checkup — it adds no noticeable time) and tells you at most once a day if the checkup is overdue or found something serious.
* **Every update proves the doors still open.** The bug fixed yesterday broke Dex's planning and undo features at the exact moment an update finished — and nothing noticed until a person tried them days later. Now, the moment an update applies, Dex walks through those same doors itself and tells you immediately if one is stuck.
* **Dex checks that your meeting-notes setup still matches reality.** If you've told Dex where your meeting notes land, the checkup now verifies that the folder actually exists and is actually receiving notes — so a broken export from your meeting tool gets caught by the checkup, not by a wrong meeting summary.

## [1.84.0] — 🩺 Updates stop quietly breaking things, and plans stop "forgetting" (2026-08-10)

Two users sent unusually detailed bug reports this week. Between them they uncovered six real problems — including one that silently affected every install that had ever taken an update. This release fixes all of them.

**What this fixes for you:**

* **Taking an update no longer quietly locks parts of Dex.** Dex keeps a small internal note recording which version it first activated. That note was written once and never refreshed, so from your first update onward, anything that read your install's plan, adoption choices, or undo history refused with an error — forever — while updates themselves kept working, hiding the damage. Dex now refreshes the note automatically, and installs already stuck this way heal themselves the first time they do anything after taking this update.
* **Planning and review commands can see your conversation again.** Eleven commands — daily and weekly planning and reviews, meeting prep and processing, decisions, delegations, reflections, and more — used to run in a separate workspace that could not see what you'd already discussed. That's why a morning plan could resurface items you had settled minutes earlier: it wasn't forgetting, it never had the information. These commands now run inside your conversation by default; you can still ask for a background run.
* **The update-rescue tool can no longer spin silently.** On some Macs the standalone recovery script restarted itself in an endless loop, burning CPU for minutes with nothing on screen. It now gets that restart right on Macs, stops with one plain sentence if it genuinely can't proceed, and narrates every stage as it works — so silence now means something is wrong, and the rescue guide says so. The guide also now makes clear it covers versions v1.74 through v1.79.
* **Meeting closeouts only use notes you trust.** One user's meeting wrap-up couldn't find the notes in their vault and quietly fell back to auto-generated notes from a different tool — which had invented an action item and assigned it to their client. Dex now records where your meeting notes come from during setup, looks there first, and is forbidden from fishing in outside services for notes it can't find — it asks you for them instead. Thanks to the reporter who caught this before it reached their client.
* **Background sync can't be hijacked by a temporary folder — and Dex now checks it actually succeeds.** Setup helpers could accidentally point background meeting sync (and the shared record of where your Dex lives) at a temporary working copy that later disappears, leaving sync failing quietly every half hour while every health check stayed green. Installers now refuse to run from temporary copies, the Doctor calls out a hijacked job instead of ignoring it, and health checks now ask "when did this last *succeed*?" rather than "is it still making noise?".
* **Filing feedback checks your connection first.** /feedback now confirms this computer is linked to your heydex.ai account before it writes anything, so you're never asked to approve a finished report only to learn it can't be sent yet. Reported by the same user who stress-tested the whole flow — thank you.

## [1.83.0] — 📣 Updates now introduce themselves (2026-08-08)

The last release quietly gave Dex a capability many of you may not have
noticed: say "report this" when something misbehaves and Dex writes the bug
report for you, shows it to you before it goes, and tells you when the fix
ships. Run `/feedback`, or read the guide at https://heydex.ai/help/feedback.html.
The fact that you could miss a feature like that was itself a bug. Fixed today.

**What this fixes for you:**

* **Your next session after an update opens with what's new.** One short note,
  once per version: the headline and the few things worth knowing, with a link
  to the full story. No more silent updates.
* **"Update available" now tells you why you'd care.** The session-start nudge
  lists the headlines waiting for you, newest first, instead of asking you to
  update on faith. It checks quickly and quietly, and if the network is slow it
  simply shows the plain nudge rather than delaying your session.
* **New users meet the bug reporter on day one.** Onboarding now ends by
  introducing `/feedback`, so nobody has to discover it by accident.

## [1.82.0] — 💬 Found a bug? Dex reports it for you — and tells you when it's fixed (2026-08-08)

Until now, when something in Dex misbehaved, telling the Dex team meant writing it
up yourself — so most problems went unreported, and the ones that arrived were too
thin to act on. Now Dex has a proper way to raise its hand on your behalf: the new
`/feedback` command.

**What this fixes for you:**

* **Report a bug with zero homework.** Say "report this" (or run `/feedback`) and
  Dex investigates the problem on your machine, writes the report itself, and gives
  you a reference number. The Doctor checkup offers the same thing when it finds
  something that's genuinely a Dex problem rather than a setup problem.
* **Nothing private ever leaves your machine.** Reports are built only from a fixed
  list of safe ingredients — Dex's version, which feature misbehaved, and error
  details from Dex's own workings. Your notes, meetings, people, and conversations
  are never part of a report, and Dex shows you the exact report before anything is
  sent. A copy of every attempt is also kept on your machine so you can always see
  what went.
* **You choose how involved to be.** Review every report before it goes (that's the
  default), or — once you've seen what a report looks like — tell Dex to just send
  future ones automatically. You can switch back anytime.
* **You hear back.** When your bug is fixed in a release, your next session opens
  with the good news and a thank-you — along with which version has the fix. If the
  team needs one more detail, Dex relays the question, gathers the answer with your
  approval, and sends it back. You can ask "what happened to my bug report?" anytime.
* **One connection, thirty seconds, once.** The first report asks you to connect
  this terminal to your heydex.ai account (the same quick sign-in the DexDiff
  publishing flow uses). After that, reporting is invisible.

---

## [1.81.19] — 💌 Your feedback, fixed — and updates that shrug off network blips (2026-08-07)

One of Dex's longest-running users spent a day putting her whole setup through
its paces and sent back a detailed list of everything that fought her. Almost
all of it turned out to be real for everyone, not just her — so this release
fixes the lot. Thank you, Michelle. Alongside that, updates now survive brief
network outages instead of giving up.

**What this fixes for you:**

* **Putting events on your calendar works again.** Dex was accidentally running
  its calendar helpers the wrong way, so creating or deleting an event failed
  with a confusing error. Fixed, with a safeguard so it can't quietly come back.
* **Evening journaling actually starts when you've turned it on.** The end-of-day
  review used to mention reflection and move straight on. Now it genuinely walks
  you through your evening journal — and quietly stays out of the way if you've
  left journaling off.
* **Ticking a task done finally updates everywhere.** Focus items on your daily
  plan were written in a format the task tracker couldn't see, so completing
  them never synced. Plans now carry each task's identity, and completion flows
  both directions.
* **Weekly cleanup can't mangle your task list.** Clearing finished tasks used
  to risk leaving behind orphaned fragments of multi-line tasks. Cleanup now
  removes each finished task whole, and tells you what it's clearing first.
* **People's names link properly in your notes.** Every mention of a person now
  becomes a link (not just the first), and links point to the person's name
  rather than a long internal location.
* **Honest guidance when Apple Reminders can't work.** Running Dex inside
  VS Code means the Mac never offers the Reminders permission — that's now
  documented plainly, Dex skips those steps quietly, and nobody gets told to
  reinstall for something reinstalling can't fix.
* **New installs point you to the right folder.** The install instructions now
  say exactly which folder to open in your chat app — a small thing that
  tripped up a lot of first days.
* **Your health checkup counts adopted improvements correctly.** Dex Doctor
  was overlooking items you'd already accepted, making your system look less
  up to date than it really was.

* **Older installations retry the exact foundation fetch once.** Temporary DNS
  or connection failures get a second attempt inside one fixed deadline; the
  bridge still accepts only the pre-declared immutable release.
* **Current installations retry a closed offline release proof once.** Dex uses
  only the time left inside the original proof window, then rechecks the tag,
  commit, tree, channel, catalogue, and package identity before any preview.
* **Every other failure still stops safely.** Wrong identities, changed
  evidence, filesystem problems, and a second network failure are never
  explained away or turned into an update.
* **Historic support still has to be earned.** This release establishes the
  hardened foundation. A distinct public follow-up and one fresh complete Mac
  fleet must still pass before Dex claims universal two-hop coverage.

## [1.81.18] — 🩺 Proactive health summaries (2026-08-05)

Dex used to make it hard to know whether background checks were current without
asking for a full Doctor run. This release keeps the latest complete health
summary visible while keeping session starts calm.

**What this changes for you:**

* **Health summaries stay trustworthy.** Reporter results are normalized into
  immutable snapshots, so an incomplete refresh cannot replace the last known
  complete status.
* **Critical problems surface at the right moment.** A newly critical result
  can interrupt the session; warnings, staleness, and recoveries stay quiet or
  unobtrusive.
* **Doctor can resume context safely.** A structured handoff preserves the
  relevant issue and check identities, while stale or malformed context falls
  back safely to general Doctor.
* **Existing installations get it automatically.** The first refresh stays
  quietly in a preparing state, with no new notification controls to configure.

## [1.81.17] — 🧭 Historic checks now recognise what older releases actually shipped (2026-08-05)

The final public Mac fleet stopped before testing one old semantic release because
that release predates Dex's release catalogue. The adjacent immutable package
completed both update hops, showing that the stop was in the fleet proof rather
than the customer update path.

**What this fixes for you:**

* **Older semantic releases are judged by the files they actually shipped.** When
  an exact historic release genuinely predates the catalogue, Dex can use its
  verified updater files as evidence instead of requiring a file that never
  existed.
* **The newest public release joins the historic proof set.** Both v1.81.16
  identities are tested through the exact immutable v1.81.16 first hop before
  the distinct v1.81.17 follow-up.
* **Missing or altered proof still stops safely.** An unreadable or malformed
  catalogue, changed updater files, or a mismatched release identity is still
  rejected before a journey starts.
* **Historic support still has to be earned.** This release removes the narrow
  proof-controller blocker, but Dex will claim support only after the freshly
  generated public Mac fleet completes with zero failures.

## [1.81.16] — 🧭 Historic updates now aim at the selected public foundation (2026-08-04)

Dex's historic-update bridge previously used the original v1.81.0 foundation,
even after newer releases had hardened the real two-hop journey. This follow-up
closes the first hop to the exact public v1.81.15 release instead.

**What this changes for you:**

* **Old installations enter through the selected public foundation.** The bridge
  verifies the exact annotated tag, commit, and tree before it can preview or
  change anything.
* **The second hop stays genuinely separate.** v1.81.16 is the distinct
  follow-up release used to prove that v1.81.15 can deliver its successor.
* **Fleet support is not assumed.** Dex will claim historic two-hop support only
  after the freshly generated public Mac fleet completes with zero failures.

## [1.81.15] — 🛡️ Temporary GitHub limits no longer stop a safe update (2026-08-04)

During the formal historic Mac run, one healthy update reached its public
foundation and then GitHub temporarily refused the second release proof. Dex
stopped safely before previewing or writing anything, but the route had to be
run again after the temporary limit cleared.

**What this fixes for you:**

* **One explicit GitHub rate-limit response gets one bounded retry.** Dex uses
  only the time left inside the existing ten-second proof window; it does not
  extend or loop the check.
* **Every safety boundary stays closed.** Wrong release identities, invalid or
  generic evidence, other HTTP failures, and a final download rejection still
  stop immediately without previewing or changing your files.
* **Fleet acceptance still requires the complete public run.** This release
  hardens the exact transient seam that stopped the previous run, but Dex will
  not claim historic two-hop support until a fresh retained 170-case Mac run
  completes with zero failures.

## [1.81.14] — (2026-08-04)

## [1.81.13] — 🧷 v1.63 updates keep your saved profile intact (2026-08-03)

The formal historic Mac fleet reached an exact v1.63 installation, then stopped
because that release's built-in split helper rewrote its saved user profile while
entering the protected update foundation. Dex's preservation guard caught the
change and refused to continue, so no unsafe result was accepted.

**What this fixes for you:**

* **Exact affected v1.63 releases use the verified foundation migrator.** The
  updater replaces only the known faulty helper for four immutable historic
  release identities; unfamiliar or altered installations still stop safely.
* **Your profile and other protected content remain byte-for-byte unchanged.** A
  retained macOS canary proved the saved profile, notes, tasks, and custom skill
  survive both update hops exactly.
* **Fleet acceptance still requires the complete public run.** This release fixes
  the v1.63 blocker, but Dex will not claim every historic release is upgradeable
  until a fresh retained 170-case Mac run completes with zero failures.

## [1.81.12] — (2026-08-03)

## [1.81.11] — (2026-08-03)

## [1.81.10] — 🛡️ Fleet proof no longer spends GitHub's shared API allowance (2026-08-03)

The formal Mac fleet re-derived all 170 public starting cases, then GitHub refused
the controller's unauthenticated release-metadata request because the shared public
API allowance had been exhausted. The bridge and its checksum were already public
and valid, but the gate correctly stopped before starting any journeys.

**What this fixes for you:**

* **Stable-release proof uses GitHub's public latest-release route.** The controller
  requires one exact redirect to this version's canonical release page instead of
  consuming the rate-limited metadata API.
* **The updater assets remain independently verified.** Dex still downloads the
  public bridge and checksum anonymously and requires their bytes to match the
  submitted release artifacts exactly.
* **Unexpected release routes still stop safely.** A missing redirect, extra hop,
  different host, different version, query, fragment, or non-success response is
  rejected before a historic installation starts.
* **Fleet acceptance is still earned by journeys.** This release removes the
  controller blocker; the freshly generated 170-case Mac run must still complete
  before Dex claims historic two-hop acceptance.

## [1.81.9] — 🧹 Oldest Dex installs clear one dormant search registration (2026-08-03)

The formal Mac fleet began with v1.20.1 and reached the public foundation with
personal files unchanged. Doctor then found that this oldest release still
advertised the optional qmd search server even though qmd was not installed, so
the updater correctly stopped before claiming a healthy result.

**What this fixes for you:**

* **The exact dormant qmd entry is removed during the protected bridge.** A proven
  v1.20.1 install can replace that obsolete registration while adding Dex's current
  lifecycle server, using the normal preview, approval, transaction, and receipt.
* **Your other connections and settings stay untouched.** The compatibility route
  removes only the exact legacy qmd shape; every unrelated MCP server and top-level
  setting is preserved.
* **The exception remains narrowly closed.** Dex requires the exact oldest-release
  origin, the exact dormant registration, and an absent qmd executable. Any altered
  or unfamiliar state still stops safely.
* **Fleet acceptance is still earned by journeys.** This release repairs the first
  formal failure; the freshly generated public 170-case run must restart and finish
  before Dex claims universal historic support.

## [1.81.8] — 🧭 Historic Mac installs enter a verified update route (2026-08-03)

The historic updater sweep found real published Mac installs whose trustworthy
release shapes predated today's metadata. Dex correctly stopped rather than
guessing, but those known installs still needed an exact route into the protected
two-step updater and a real Mac gate to prove it.

**What this fixes for you:**

* **Known historic releases are recognised by their exact identities.** Dex can
  accept the verified v1.51, v1.61, v1.62, and archived v1.65 shapes used by the
  release fleet, while unfamiliar or altered installs still stop safely.
* **Each update hop is exercised on a real Mac.** The release gate runs the
  foundation and follow-up updates, checks Doctor and smoke health, and confirms
  protected personal-file hashes did not change.
* **Fleet acceptance is counted from public history, never assumed.** The formal
  controller freshly derives every immutable starting case, retains evidence,
  and stops on failure. This release enables that public run; it does not claim
  the full fleet has passed before those journeys complete.

## [1.81.7] — 🛟 Stranded older installs can obtain the update bridge (2026-08-01)

Jim's clean 1.79.0 package correctly detected the newest release, but its private
Dex history contained only the installed version. The protected updater could
verify new release bytes only after another component supplied them, while the
one-time bridge existed solely inside the release it was meant to help install.

**What this fixes for you:**

* **The one-time bridge is now a real download.** Every release publishes the
  reviewed compatibility bridge as its own versioned asset beside an exact
  SHA-256 checksum, rather than hiding it inside the full Dex bundle.
* **The rescue instructions are complete.** They name the immutable release
  URLs, verify the downloaded bytes, and only then run the pinned bridge.
* **Clean package installs are a required acceptance case.** A test controller
  may no longer count a journey that silently lends the old install unreleased
  updater code. Personal files remain outside the bridge's write boundary.

## [1.81.6] — 🪜 Historic Mac upgrades recognise every known release shape (2026-07-31)

The full historic sweep found eight exact older Mac release shapes where the
updater stopped safely. This release teaches the bridge those verified layouts
without turning unknown installations into guesses.

**What this fixes for you:**

* **The eight known historic layouts have a supported route forward.** Dex
  recognises their exact release identities and can move them onto the protected
  two-step update path.
* **Unknown layouts still stop before personal files change.** Compatibility is
  granted only to the old release shapes proven by the fleet evidence.
* **The release safety gate keeps a recovery slot available.** It now blocks the
  release history one step before an older updater would run out of room to
  discover its bridge.
* **Fleet acceptance remains evidence-led.** The published journeys must still
  pass before Dex claims these repairs are live for every historic starting point.

## [1.81.5] — 🧾 Historic installs receive matching migration metadata (2026-07-31)

The public 1.49.0 journey crossed the repaired history proof, then found that
the read-only migration marker still named 1.20.1. The foundation migrator
correctly refused that mismatch before changing the fixture.

**What this fixes for you:**

* **Each historic install receives its own version marker.** The compatibility
  layer derives the read-only transition metadata from the installed package.
* **Malformed metadata still stops safely.** Missing, symlinked, or invalid
  package versions are refused before the migration can begin.
* **No compatibility file is written into the old vault.** The marker exists
  only inside the verified migration process and personal files remain guarded.

## [1.81.4] — 🏷️ Historic installs no longer need every old tag label (2026-07-31)

The first formal fleet run passed the oldest supported Dex release, then found
that later historic installers retained the trusted code history but not the
old `v1.20.1` tag label. The bridge stopped safely before changing the fixture.

**What this fixes for you:**

* **Later historic Dex versions can reach the bridge.** The updater can prove
  the exact trusted foundation from its commit and tree even when the old label
  was pruned by the installer.
* **The safety boundary remains exact.** A different commit, tree, object type,
  or unrelated history is still refused before personal files change.
* **The full Mac fleet can continue.** The fix addresses the shared blocker
  exposed by 1.49.0 without widening support to unknown repository layouts.

## [1.81.3] — 🧭 The oldest supported Dex can cross its local-history bridge (2026-07-31)

The full historic Mac journey reached the oldest published starting package,
1.20.1, and found that its one-time migration was blocked from reading its own
verified local Git history. It stopped safely before changing the fixture.

**What this fixes for you:**

* **The legacy bridge can build its private update history.** Only the exact,
  verified 1.20.1 migration process may read the vault's existing local Git
  store during the split.
* **The exception cannot reach the network.** The migration child switches from
  HTTPS-only to local-file-only access; it does not widen the bridge to accept
  both.
* **Machine-wide Git security remains untouched.** No global setting is written,
  and every other bridge operation keeps the existing HTTPS-only boundary.
* **Interrupted upgrades finish their health setup on retry.** If the foundation
  is already installed but Dex's current customization connection is still
  missing, the bridge shows the exact add-only change and asks before adding it.
* **Health checks see QMD only when it is really installed.** The sealed fleet
  journey exposes that one optional executable without inheriting other ambient
  machine commands.
* **Failures still stop before personal files change.** The original fleet
  attempt failed closed, and the journey continues to verify every protected
  user-file hash across both update hops.

## [1.81.2] — 🔗 The update bridge stays valid when a newer release goes live (2026-07-31)

The first public journey from Amit's 1.77.2 release found that the bridge still
compared its exact 1.81.0 foundation with the moving public release pointer.
Once 1.81.1 went live, that extra comparison stopped the journey even though the
verified foundation package itself was unchanged.

**What this fixes for you:**

* **A newer release no longer breaks the first hop.** Dex now verifies the exact
  immutable foundation package and gives that verified commit to the protected
  update lifecycle, without requiring the public “latest” pointer to stay frozen.
* **The bridge can continue to the second hop.** Its compatibility adapter now
  exposes the foundation's verified “fetch the next release” operation instead
  of stopping after the first healthy install.
* **The safety boundary is unchanged.** The tag object, commit, and tree must all
  match the declared foundation before Dex creates the private update pointer.
* **Failures still stop before your files are changed.** The public journey that
  exposed this issue failed closed; this patch changes only how the already
  verified foundation is handed into the lifecycle.

## [1.81.1] — ✅ The update bridge proves it can deliver its own follow-up (2026-07-31)

Dex 1.81.0 gave recent older installations a safe bridge back onto the protected
update route. This deliberately separate follow-up proves that the bridge
foundation can recognise, fetch, and deliver its own successor from the public
release channel.

**What this means for you:**

* **The bridge is a real route, not a one-off repair.** Recent older Dex versions
  can move through the 1.81.0 foundation and continue to this release using the
  same guided update journey.
* **Every handoff is pinned to one exact release.** Dex verifies the immutable
  public identity of the bridge before trusting it, so a similarly named tag or
  changed package cannot silently replace the tested foundation.
* **Your own files remain outside the release.** Both update hops use Dex's
  protected transaction boundary, with Doctor checking the result before the
  journey is allowed to count as complete.

## [1.81.0] — 🛟 Older Dex installations have a safe way forward again (2026-07-31)

Some people on recent older versions of Dex could see that an update existed but
still could not reach it through the normal guided route. Amit hit this on 1.77.2;
Jim hit it on a clean 1.79.0 install. Both stopped safely, but neither should have
needed a technical rescue.

**What this fixes for you:**

* **Recent older Dex versions can cross the update bridge.** Dex now has the
  missing, pinned handoff that lets those installations reach the protected
  self-updating foundation without asking you to use Git or replace files by hand.
* **Your files remain the hard boundary.** I exercised every distinct Mac release
  tree from 1.77.0 through 1.80.5 through two complete update hops. All 26 finished
  healthy, with every seeded user file unchanged.
* **The checkup uses the environment Dex actually installed.** Doctor and smoke
  now inspect the vault's own Python environment, so an installed dependency is
  no longer reported missing just because a different system Python was found
  first.
* **Retired empty skill folders stop looking broken.** If an update correctly
  removes an old built-in skill and leaves an empty folder behind, Doctor ignores
  that harmless shell. Linked, malformed, custom, or non-empty folders still fail
  closed.
* **Customized setups get useful, honest guidance.** Dex can show the safe evidence
  it verified and explain each excluded item separately, while still refusing to
  write a Capsule when the full safety contract is not met.
* **Daily review stays in the conversation you started.** It no longer forces a
  second thread, and it recognises a review that already exists for the day.
* **Meeting closeout can find notes from more than one provider.** Notes such as
  ClickUp AI are found wherever they legitimately live, and the closeout is written
  back to that source note rather than copied into a competing record.

This is the bridge foundation. The immediately following release is deliberately
separate so this version can prove it can fetch and deliver its own successor
through the same public route.

## [1.80.5] — 🔒 Your personal profile never ships in Dex (2026-07-29)

Dex's download package used to include a default profile file. It was not your
live profile, but it made the boundary between Dex's product files and your
personal information less clear than it should be. This release removes that
file from the package entirely.

**What this means for you:**

* **Your actual profile is never part of a Dex release.** Updating Dex leaves
  the profile you have already made for yourself alone.
* **New installs start from a safe template.** Dex creates your personal
  profile locally during setup, rather than carrying one in the download.
* **The protected update path stays the same.** Your notes, tasks, custom
  skills, and connections remain yours throughout an update.

## [1.80.4] — 🔒 Your profile stays exactly as you left it (2026-07-29)

During the one-time internal change that separates Dex from your own notes, Dex used to add a small internal marker to your profile. Your choices stayed safe, but it was still a change to a file that belongs to you. This release stops that entirely.

**What this means for you:**

* **Your profile remains byte-for-byte yours.** Dex no longer adds internal setup information to it while completing an update.
* **Dex keeps its own records in its protected internal area.** The update still knows what it needs to know, without borrowing space in your profile.
* **Nothing else about the update becomes less safe.** Your notes, tasks, custom skills, and existing connections continue through the same protected update path.

## [1.80.3] — 🔄 The complete update release (2026-07-29)

This is the fully checked package for the update improvement above. It makes the
safe, one-time final connection check available to older Dex installations through
the normal `/dex update` journey.

**What this means for you:**

* **One update command, wherever you are starting from.** Older Dex copies can fetch this package through the normal guided route.
* **The final setup step stays safe and clear.** Dex shows the one Dex-owned connection it may add, waits for a fresh yes, and never changes anything you already set up.
* **No silent half-finish.** The update reaches a healthy checkup rather than claiming success while leaving its own required connection missing.

## [1.80.2] — 🔄 Updating Dex now finishes the connection step (2026-07-29)

An older Dex could safely bring itself up to date, but one small part of its local setup could still be left behind. That meant the update looked complete while Dex's own checkup reported one missing Dex connection afterwards. This release closes that gap.

**What this changes for you:**

* **Dex checks the last missing step after an update.** If an older setup needs one Dex-owned local connection, Dex explains it plainly and shows you the exact change before doing anything.
* **Your own connections stay yours.** Dex only adds its one missing connection. It never replaces, removes, or edits any connection or setting you already have.
* **You stay in control.** This is a separate step with a fresh yes. If your settings change while Dex is waiting for your answer, it stops rather than guessing.
* **A completed update is genuinely healthy.** The old-version update journey now reaches a clean Doctor result instead of leaving that avoidable warning behind.

## [1.80.0] — 🔄 Updating Dex no longer needs Git (2026-07-29)

Updating Dex should be a normal, guided thing to do — not a technical recovery project. This release gives Dex the missing delivery step: from this version onward, `/dex-update` can fetch a verified new release itself, show you exactly what it found, and use the same protected update route that already keeps your notes safe.

**What this changes for you:**

* **Dex can bring the next release to you.** When an update is available, `/dex-update` no longer relies on you knowing Git or finding the right release by hand. Dex fetches the published release, checks that it is the real one, and prepares it locally before anything in your workspace changes.
* **You approve the exact update, not a vague promise.** Dex shows the files and changes in the specific release it fetched. It only applies that same checked release after a fresh yes. If the available release changes in the meantime, your earlier approval is not reused.
* **Your notes still go through one protected door.** Downloading an update is read-only. The eventual write remains inside Dex's existing transaction system, which protects user-owned material and can refuse rather than guess.
* **A new Dex starts setup reliably.** A first session now enters the one canonical setup flow, even if your first message is simply “hi”; an interrupted setup resumes safely instead of dropping you into a half-configured workspace.
* **Changing your role uses that same safe setup flow.** Dex asks first, previews the result honestly, and leaves your existing notes where they are — no second set of hand-written folder-moving instructions.
* **Older releases stay visible to the update check.** A release guard now stops duplicate release markers from quietly silencing older Dex copies again.

This is the foundation release for the simpler update experience. The complete historical-fleet proof continues separately: every old release will be exercised through this foundation and a following release before we claim universal update coverage.

## [1.79.0] — 📋 Your meetings get dealt with without you asking (2026-07-28)

Your meetings did arrive in Dex on their own — but turning them into something useful (updated pages for the people you met, tasks from what you agreed to do, tidy notes) still waited for you to ask. If you never asked, meetings quietly piled up half-done. The docs promised meetings "flow in on their own" — this release makes that promise true.

**What this fixes for you:**

* **Waiting meetings get handled when you start a session.** When you open Dex and there are meetings that haven't been dealt with yet, Dex notices and processes them in the background — person pages updated, tasks pulled out, notes filed — while you get on with whatever you came to do. It tells you in one line that it's happening.
* **It doesn't matter how the meeting got there.** Meetings synced from Granola, notes you pasted in and saved, files you dropped into your meetings folder yourself — Dex treats them all the same. You don't need Granola, or any connected service, for this to work.
* **Nothing gets done twice.** A meeting that's already been processed is never picked up again, and if you have several Dex windows open at once they won't trip over each other — the check stands down for half an hour once one of them has taken the job.
* **You stay in charge of individual notes.** If there's a meeting note you'd rather Dex never touched, one small marker in the note tells Dex to leave it alone permanently.
* **Meetings set aside for "manual processing" stop being lost.** If you'd chosen to process meetings by hand, Dex was setting each one aside in a waiting pile — and then nothing ever looked at that pile. Those meetings are now picked up, turned into proper notes, and handled with the rest.
* **Silence when there's nothing to do.** No message when everything's up to date.

### 🧭 Setting up Dex for the first time gets to the finish line

* **A brand-new setup no longer stops at its very last step.** Depending on how your computer was set up, the final step of a first install could fail and leave you with a half-finished Dex. It now uses the tools the installer has just prepared for it, so it finishes properly.

## [1.78.0] — 🛡️ The trust release: updating Dex works again, for everyone (2026-07-28)

### 📓 Your goals and career pages come back

Last week I made Quarter Goals and Career optional — off unless you asked for them — and retired the starter pages that came with each one. That was the wrong call, and one user found out the hard way. They had written a quarter's worth of real goals into the goals page Dex had given them. When that page stopped being part of Dex, their update stopped working. The safety check did its job and refused to run rather than touch the file — but nothing had ever warned them that a page they'd come to rely on was being taken away, and they had to dig their goals out of an old copy themselves.

**What this fixes for you:**

* **Goals and Career come with Dex again.** Both are set up from the start for a new vault, starter pages included. If you'd never expressed a preference either way, they're switched back on for you too.
* **A choice you made stays your choice.** If you ever turned either one on or off — during setup or afterwards — that decision stands, and nothing here overrides it in either direction. You can still switch any of them off with `/manage-capabilities`, and switching one off never deletes what you've already written.
* **Dex recognises its own pages again.** The starter goals page and the career evidence page ship with Dex once more, so when you write into them, an update knows what it's looking at instead of treating your work as a stray file it daren't touch.
* **Setup stops asking.** It used to put three yes/no questions to you about rooms you hadn't seen yet, right when you were trying to get started. All three now simply come with Dex, and setup tells you so in a sentence.

Thanks to Amit, who reported this and worked out exactly what had happened.

### 🔧 Updating Dex actually works again

This one is humbling. To find out why updates felt untrustworthy, I took five real copies of Dex — today's version, and installs frozen at four older moments, loaded with real notes and real customisations — and ran each one's genuine update against the live product, step by step, the way you would. The reassuring part first: **across all five, not one byte of anyone's notes was ever at risk.** Every time something hard-stopped, it was the safety machinery correctly refusing to guess. The embarrassing part: nearly everything *around* that machinery was failing people.

**What this fixes for you:**

* **The guided update runs again.** Since mid-June, an internal label deep in the update engine was never moved forward — so on every copy of Dex installed or updated since then, running the update crashed before it did anything. Technically-minded people worked around it by hand, which is exactly why nobody reported it. The label now moves automatically with every release, a check refuses to publish a release where it hasn't, and if that check ever does fire on your machine, it explains itself in plain words instead of a wall of code.
* **A far-behind Dex can always hear about updates.** Older versions gave up if too many releases had come out since theirs, and a second, deeper limit was weeks away from silencing *every* copy, including brand-new ones. Both limits are gone from this version onwards — being years behind will never again mean being told nothing. I'm also cleaning up the leftover duplicate release markers from the old build bug, which is what lets older installs start hearing announcements again on their own.
* **The checkup stops telling healthy setups they're broken.** This was a chorus of false alarms, several firing on every install in the world: an overnight check that flagged a file which wasn't missing, a demand for a software piece the installer never provides, six of Dex's own files reported as suspiciously modified when they were untouched, your own task list described as a "modified Dex file", and two "broken skills" that have never existed — with advice to run an update that couldn't fix them. After a successful update, this chorus would tell you the update had *failed* and offer to undo it. Every one of these now tells the truth.
* **One bad moment no longer haunts you.** If a single update check failed — say you were offline — the checkup reported Dex as broken forever after, even once everything was fine. A later success now clears the old failure on its own.
* **Machines with unusual setups are believed.** If your tools live somewhere non-standard, Dex's checkup used to declare the whole setup broken. It now finds your tools where they actually are, checks them properly, and only then passes judgement.
* **Updating from an old Dex finishes the job.** An older copy updating the old way used to land "half-arrived": the new machinery present but not switched on, features silently off, five skills gone without a word — under a message saying "✅ Update successful!". The checkup now notices that state and completes it, reconnecting what you had, without ever touching your notes.

Thanks again to Amit, whose three precise bug reports started all of this — every one of them is fixed in this release.

### ✨ Also new in this release

* **An optional calendar that teaches Dex your rhythm** over your first few weeks, and Dex now **learns which days you actually work** rather than assuming Monday to Friday.
* **Company pages arrive switched on for new vaults** — existing setups stay exactly as they are.
* **Setup got smarter**: it recognises more of the tools you already use, offers meeting notes earlier, and mentions `/connect` so you know it exists.
* **The connections list tells the truth**: a wrongly-claimed "reviewed" integration and inflated tool counts on the live page are corrected.
* **Installing Dex is one line**: the front page now leads with a single command that sets everything up.

## [1.77.2] — 🔔 Dex can tell you about updates again (2026-07-27)

Yesterday's fix was half the story. Chasing it properly — by testing against the real thing rather than a stand-in — turned up something considerably worse: **Dex had stopped telling almost anyone that updates existed.**

**What this fixes for you:**

* **You get told when there's a new version.** Dex checks for updates by looking at what's been published. Every time I merged any piece of work, a duplicate marker was created for the version already released — so Dex would find several different things all claiming to be the same version, sensibly conclude it couldn't tell which was real, and say nothing at all. That happened within minutes of every release, so for most people the update notice had quietly stopped working entirely. Each version now produces exactly one published copy, and Dex can read it again.
* **Being a long way behind no longer makes it worse.** Dex would give up if too many versions had come out since yours — so the further behind you were, the more certain it became that you'd never hear about an update. It now simply looks at the newest one.
* **The "release notes" link goes to the release notes.** It pointed at an internal build reference where nothing is written. It now takes you to the page that actually explains what changed.

**Why I didn't see it:** my tests built a small pretend copy of the project with two or three versions in it, where none of this can happen. The real thing has over a hundred published markers, duplicates going back several versions, and a page that wasn't where the code assumed. Nothing was wrong with the tests — they were just testing a world that doesn't exist. Dex is now checked against the real published releases before any of this is called working, and there's a new guard that refuses to publish a second copy of a version that's already out.

If you've been on an older version for a while and never saw an update prompt, this is why — and it should now appear on its own.

## [1.77.1] — 🩺 Dex stops crying wolf, and older setups can find their updates again (2026-07-27)

Both of these came from one user's bug report, and both only affect people who've been using Dex for a while — which is exactly why neither had been spotted.

**What this fixes for you:**

* **Old problems stop being reported as though they're happening right now.** Dex keeps a log of things that have gone wrong. Nothing ever cleared it, so a checkup could tell you your setup was broken because of something that failed weeks ago and was fixed long since. Problems now fade into history after 30 days — and anything that went wrong on a version of Dex you've already moved past is treated as history immediately. When Dex does report a problem, it now tells you the date it happened, so you can see at a glance whether it's news.
* **Dex admits when it couldn't look, instead of reporting all clear.** If that log couldn't be read at all, the checkup used to come back clean. It now says plainly that it couldn't check — a checkup that can't see something should say so, not reassure you.
* **Setups on an older version can find updates again.** If you were on an older version of Dex, the update check could get permanently stuck: no version, no explanation, nothing useful, every single time. It was looking for a small file that older versions never had. Dex now recognises an older setup for what it is and gets on with the check.
* **The update message is finally readable.** It used to open with a warning that Dex "has not authenticated its publisher", followed by two forty-character codes. It now simply tells you a newer version is available, links you to the release notes, and says to run `/dex-update` when you're ready. The technical detail is still there in `/dex-doctor` for anyone who wants it. Dex still never updates itself without you.

**Why this slipped past me:** every test I had imagined someone who'd installed Dex that morning — current, with no history behind them. Both of these problems only bite people with months of real use. Dex is now tested against genuinely old versions, and against a clock wound forward, so this kind of thing gets caught before you ever see it.

## [1.77.0] — 🔌 Connect Dex to your tools (2026-07-27)

Dex could always work with a handful of tools it was wired into directly. Connecting anything else was a manual job, and mostly you didn't bother.

Now Dex knows how **831 different tools handle signing in**, and can connect you to **627 of them** today. You say "connect Notion" and Dex works out what that one needs and walks you through it.

**What this gives you:**

* **Paste a key, and you're done.** For around 350 tools it's that quick — I timed it at **one second**, no forms, no browser, nothing to approve.
* **Browser sign-ins take one setup, once.** For the other 279, Dex doesn't arrive with a pre-arranged identity at Google or Slack — deliberately, because that would mean your sign-in passing through us. So the first time, you register Dex yourself in that tool's settings. It's the most technical thing I'll ever ask of you, it's once per tool ever, and I'll talk you through it.
* **Logins that renew themselves.** Sign-ins expire — that's the app being careful, not something breaking. I renew them quietly before they lapse. You'll never see it.
* **I fix what I can before you notice.** At the start of a session I check your connections and repair what I'm able to, speaking up only when something genuinely needs you.
* **Encrypted, and never off your machine.** On a Mac the key that unlocks your sign-ins sits in the macOS Keychain. Nothing is sent to us — there's no server holding your logins, because there's no server.
* **Leaving is clean.** Disconnect a tool and I delete its sign-in from your machine, and remind you to remove Dex in that tool's own settings too.

One honest note: on the command line these sign-ins aren't shielded from other software already running as you — the same as any tool that keeps logins on your computer. The Dex desktop app adds a fingerprint check on top of that.

### 🚪 Setting up Dex — four things that tripped people up on day one

* **Your email is accepted however you type it.** "@acme.com" or your whole address — I work out what you meant.
* **Working solo no longer stops you.** Setup told you to leave the company field blank, then refused blank. That dead end is gone.
* **I now ask your company's name.** I always had somewhere to put it but never actually asked.
* **The time estimate is honest.** It claimed 5 minutes and took 10. It now says 10.

### 📅 Your first week, and a workload count that adds up

* **Setup now ends by showing you your actual week**, rather than an optional tour most people skipped.
* **Your daily plan stops counting days off as meetings.** Flights, holidays and out-of-office were each landing as a meeting in your workload — enough to make a quiet week look stacked. This reaches everyone on update, with no re-setup needed.
* **I tell the truth when I can't see your calendar**, instead of a confusing error.
* **I no longer claim to have built person pages I never built.**

## [1.76.1] — 🔧 A quiet strengthening under the hood (2026-07-27)

Nothing changes in what you see or do. This is internal hardening of the customisation-rebuild feature that shipped in 1.76.0.

**What changed, honestly:**

* **The rebuild now goes through the same single safety gate as everything else.** Every change Dex makes to your vault is meant to pass through one guarded door, so a single place can back it up, check it, and (in future) ask your permission. The new rebuild step had been reaching the file-writing engine through a second path; it now goes through the one door like everything else — which means any future safety, consent, or audit check automatically covers the rebuild too.
* **An interrupted rebuild now has a proper recovery route.** If a rebuild step is stopped partway, Dex can now converge it safely through that same door. Previously that recovery only existed in internal tests.

I re-proved the whole rebuild end to end on a real, heavily-customised vault through the actual update journey before shipping. No behaviour changed for you — this only makes the foundation harder to get wrong later.

## [1.76.0] — 🪄 Dex can now rebuild your customisations on a new version — with your say-so at every step (2026-07-27)

Yesterday gave customised setups a guided update with a protected snapshot (the Capsule). Today the rebuild goes live: `/dex-update` can now carry your customisations forward onto the new version — proven end-to-end on a real, heavily-customised vault before being offered to anyone.

**What this does for you:**

* **Dex rebuilds what you built.** After an update, Dex proposes how each of your customisations maps onto the new version, rebuilds them in a safe staging area, and checks them — showing you the verdict for each one honestly: verified, needs your eyes, or can't be safely verified.
* **You approve every step, freshly.** Nothing goes live until you've seen exactly what will be written and said yes to *that exact* preview. An earlier yes never counts for a later step.
* **It's undoable while its snapshot is retained.** Every activation is snapshotted first (Dex keeps your three most recent) and can be rewound byte-for-byte, as long as the rebuilt files haven't been changed since. Dex tells you plainly when a rewind is and isn't available.
* **Upfront about its limits.** Anything Dex can't verify — a script it can't safely test, a customisation whose contents it isn't allowed to read — is marked for your review, never silently "migrated". And if a step is interrupted mid-flight, Dex now knows exactly how to recover it.

## [1.75.2] — 🏠 Your notes get their own home, and Dex learns to guide customised setups through it (2026-07-26)

This is the release I asked heavily-customised users to wait for. Two big things land together: the move that separates Dex itself (the part updates replace) from your notes (the part updates must never touch) is now proven and guided — and if you've customised Dex, `/dex-update` now walks you through updating without losing track of anything you've built.

**The move, proven on a real vault:**

* **Tested on a real vault before being offered to anyone.** Before this reached users, I rehearsed the whole move on full copies of a genuine, seven-month-old working vault — including deliberately pulling the plug halfway through — and confirmed the undo put every file back exactly as it was. That rehearsal caught four real problems, all fixed here: Dropbox users were wrongly turned away, very large vaults could fail near the finish line, file names with accents (like "Häfele") could wrongly stop the move, and on the rare setup where Dex does have to say no, it now explains the quick fix instead of just refusing.

**The guided journey for customised setups:**

* **`/dex-update` now offers a guided path if you've customised Dex.** It shows you the full inventory of what you've changed, explains what the update will touch, and walks you through step by step. Plain setups keep the same quick update as before.
* **Your customisations get a protected snapshot first.** Before anything changes, Dex offers to create a **Capsule** — a protected local record of the evidence of every customisation. It lives inside your vault, is never uploaded, survives the update, and is only created after a fresh, explicit yes — with a receipt.
* **Dex Doctor watches over it.** The deep checkup verifies your Capsule is intact, says so honestly when it can't, and any future session knows how to resume an interrupted journey properly.
* **What this deliberately doesn't do yet:** Dex does not rebuild your customisations automatically on the new version. That ships only after it passes rehearsals on genuinely heavily-customised real setups — your Capsule is the foundation it will build on.

**A second look at how your app sign-ins are stored** (the connections feature is still closed to users; this is groundwork):

* **Dex now tells you where the key to your credentials is kept.** Normally it lives in your Mac's Keychain, sealed away from your notes. On the rare setup where that isn't available, it sits in your vault folder instead — which means a copy of that folder is a copy of your sign-ins. Dex used to look identical either way. Now it just says which, so you can see it rather than assume.
* **"Disconnect" no longer overpromises.** It removes the credential from your machine — but the app itself can still have permission in your account until you remove it there. Dex now says so, and points you at the right place, instead of leaving you to assume you were fully unhooked.
* **A disconnect leaves nothing behind.** If a credential file had previously been set aside as damaged, disconnecting didn't clear it. Now it does, so removing a connection really removes it.
* **Nothing an outside service says gets written down unexamined.** If a connected app sent back an error message, Dex saved it as-is for troubleshooting. A misbehaving service could have used that to get something sensitive written into a plain-text log. Dex now strips anything sensitive out first.
* **A stray browser tab can't interrupt you mid-connect.** While you were connecting an app, another page open in your browser could quietly cancel it and leave you wondering what went wrong. That window is closed.
* **Sturdier under odd setups.** If your credentials folder or key arrived from a backup with loose permissions, Dex now tightens them before use rather than trusting them, and refuses outright if something looks tampered with. And account names that could have collided into the same file — quietly breaking one of two connections — are now rejected up front.

Still no change to day-to-day use for connections — and the `/connect` doorway stays deliberately closed until it passes an independent security review. Also in this release: a fix so DexDiff workflow sharing publishes to the right place.

## [1.75.1] — 🔍 Dex Doctor now knows exactly what you've customised (2026-07-24)

*(This is the v1.75.0 feature release, re-cut: v1.75.0's packaging step was incomplete, so its update bundle never published. Nothing else changed.)*

If you've made Dex your own — edited a built-in skill, added your own scripts or instructions, wired up your own connections — updating has always carried a quiet worry: *what will this touch?* Until now, Dex could promise not to overwrite your files, but it couldn't tell you what you'd actually changed. Now it can.

**What this does for you:**

* **A full inventory of your customisations, on demand.** Run `/dex-doctor` and its deep check now works out — file by file, against the exact version you installed — what's standard Dex, what you changed, what you added, and what depends on what (a skill you edited that calls a script you wrote, which reads from a folder you renamed).
* **It changes nothing.** This is a read-only report. Doctor never edits, moves, or "fixes" your customisations — it shows you the map so you can update with your eyes open.
* **It refuses to guess.** If Dex can't verify exactly which version you're on, it says "I can't tell you what you've changed" instead of showing a falsely reassuring zero. I'd rather Dex admit uncertainty than hand you a wrong all-clear right before an update.
* **Your secrets stay out of it.** Credential files and keys are excluded before they're ever read — nothing sensitive appears in the report, and I attacked this with independent adversarial reviews (which caught and closed a real leak path before release) to make sure.

This is step one of the guided upgrade for customised setups I posted about — the piece that rebuilds your tailoring on new versions is coming behind its own safety gates.

## [1.74.0] — 🔌 Groundwork: connecting your other tools, tested against the real world (2026-07-24)

Dex is getting a built-in way to connect the other tools you use — starting with Google Calendar and Linear — so it can work with what's in them instead of asking you to copy-paste. That doorway isn't open yet, but this release lands the machinery behind it, after a security review and live end-to-end testing with real Google and Linear accounts.

**What this gets ready for you:**

* **Your sign-ins will be stored sealed.** Keys and tokens are kept encrypted on your machine, and Dex refuses to save them at all if the safety wrapper around them can't be set up.
* **Nothing gets trusted without proof.** A connection only counts as working after Dex has checked it live. And if you ever replace a key or reconnect an account, the new credential has to prove itself from scratch — it inherits nothing from the old one.
* **Dead connections fail loudly, not quietly.** If a key is revoked or a sign-in expires, Dex tells you and stops using it, instead of limping along half-working.
* **Google is asked for the minimum.** Calendar connections request read-only access to your calendar — the smallest permission that does the job. (Live testing caught Google rejecting the request because it didn't say what access it wanted; that's fixed and locked in with a test.)

Nothing changes in day-to-day use yet — this is the foundation the connections feature will stand on.

## [1.73.0] — ✅ Every suggested connection gets its own yes or no (2026-07-24)

Last release Dex started spotting connections between the people you know and offering them as suggestions. There was a rough edge worth fixing quickly: the moment you confirmed one connection on someone's page, Dex quietly stopped offering *new* ones for that person — and a suggestion you'd dismissed could later drift back. This tidies both.

**What this fixes for you:**

* **Confirming one connection no longer silences the rest.** Each suggested connection is handled on its own now — say yes to one, and Dex keeps surfacing new ones for that same person as they come up, instead of going quiet.
* **A "no" actually sticks.** When you dismiss a suggested connection — or just delete one yourself — Dex remembers, and the same meeting won't quietly bring it back later.
* **"Relationships to confirm" now actually lets you confirm.** The heads-up in your daily plan leads straight to a real yes-or-no step, rather than pointing you somewhere that couldn't act on it.
* **"Off" means off.** If you've told Dex not to create things on its own, it now leaves connections alone too — no exceptions.

## [1.72.0] — 🔗 Dex starts mapping how the people you know connect (2026-07-24)

Dex has always kept a page for each person and company you deal with. What it couldn't do was join them up — see that someone works at a particular company, reports to someone else, or is the key stakeholder on a deal. This release starts drawing those connections, quietly, from what's already in your meetings.

### 🔗 The connections between your people, drawn for you

**What this fixes for you:**

* **Dex now notices relationships and proposes them.** As it processes your meetings it spots things like "this person works at that company" or "these two are on the same deal," and adds them to the relevant pages — kept as *suggestions* until you say yes.
* **Nothing is ever stated as fact until you confirm it.** Every connection Dex draws starts as a suggestion. You confirm the ones that are right, and from then on Dex treats them as settled and never quietly changes them. The ones you ignore stay as gentle suggestions, nothing more.
* **A short "relationships to confirm" nudge in your daily plan.** When there are new connections waiting for a yes-or-no, Dex mentions it in one line during your daily plan and points you to `relationship-radar` to review them. If there's nothing pending, you'll never hear about it.
* **It's careful with your pages.** Connections live in their own clearly-marked section on each page — everything you've written yourself is left exactly as it was.

This is the groundwork for Dex understanding your world as a web of people, not just a stack of separate pages — which is what will make things like meeting prep and "who should I loop in?" genuinely smart down the line.

## [1.71.0] — 🤝 Dex keeps you on top of your people, and closes out your meetings (2026-07-23)

This one is mostly about the people side of your work. Dex now notices when you're drifting out of touch with someone who matters, helps you wrap up a meeting the moment it ends, keeps track of the small promises that are easy to drop, and adds a couple of new tools for starting something new. There's also a safer way to take an update when you've personalized Dex.

### ❄️ Dex tells you who you're losing touch with

You have people you mean to stay close to — and it's easy for weeks to slip by without noticing one has gone quiet. Until now Dex had no sense of that rhythm.

**What this fixes for you:**

* **A gentle "going cold" heads-up.** Dex watches how regularly you're in contact with the people on your pages, and when someone you were close to goes quiet for a while, it says so — ranked by how overdue each one is — so you can reach out before it costs you.
* **A tool to ask directly.** The new `relationship-radar` skill answers "who should I reach out to?" or "who am I losing touch with?" whenever you want it, and it turns up during your weekly review.
* **It never nags or acts on its own.** It only ever suggests; reaching out stays entirely your call.

### 🤝 Wrap up a meeting while it's still fresh

The best moment to capture what a meeting decided is the minute it ends — and that's exactly when it's easiest to move straight to the next thing and lose it.

**What this fixes for you:**

* **`meeting-closeout` locks it in.** Right after a call, Dex helps you pin down the decisions, who owns each action, what *you* committed to, and the single next step — then, only with your OK, turns those actions into tracked tasks.
* **`commitments` catches what you're on the hook for.** Ask "what did I promise?" or "anything I owe people?" and Dex reconciles the promises you made and the asks you received across your meetings and notes into a clear owner/due/source list — then tracks the real ones once you confirm.
* **Nothing becomes a task without your say-so.** Both tools show you the list first and wait for your yes.

### ✍️ Small promises don't slip through

In conversation you say things like "I'll follow up on that" or "let me get back to you" — real commitments that rarely make it onto any list.

**What this fixes for you:**

* **Dex now spots soft promises in your meetings** — the "I'll send that over" kind — and offers to capture them, so the quiet commitments get the same follow-through as the formal ones.
* **Your meetings turn into updates you can trust.** Behind the scenes I rebuilt how a synced meeting updates your people pages so that if anything is interrupted mid-way, no update is silently lost — it's retried until it lands, and never leaves a page half-written.

### 🚀 Two new tools for starting something

* **`initiative-kickoff`** — when you decide to start something new (a hire, a partnership, a push), Dex turns it into a real project: the outcome and why now, what success looks like, who's involved, the first steps, and a project page that ladders up to your goals.
* **`create-skill` got a rebuild.** Building your own Dex tool is now smarter — it checks nothing else already does the job, writes it properly, and grades it before calling it done. Anything you build for yourself is protected from future updates.

### 🔐 A safer update when you've made Dex your own

If you'd personalized one of Dex's tools and an update changed that same tool, you used to face an awkward either/or: keep your version or take the new one.

**What this fixes for you:**

* **Keep both.** Dex can now put the new version live *and* save your version right beside it, still fully usable — so you never have to throw away your customization to move forward. The whole change stays undoable.
* **Your personal instructions survive an update.** A particular kind of update could drop the personal notes you'd added to Dex's main instructions. Those are now carried across intact.
* **Dex still asks before touching anything, and shows you exactly what it will do first.**

## [1.70.0] — 🛟 Your own words stay safe, and Dex finds people properly again (2026-07-23)

Two things in this one: a rare but unrecoverable way your writing could be overwritten, closed for good — and a rebuild of how Dex looks people up, which was quietly getting slower and occasionally turning up people who no longer exist.

### 🛟 Your own words on a person page can't be overwritten

Dex keeps a short summary at the top of each person's page and refreshes it as things change. It has always been careful to stay inside its own marked-off section and leave your writing alone — but there was one way that could go wrong. If the marker closing off that section ever went missing (two machines syncing the same page at once can do it), the next refresh would carry on past where it should have stopped and replace everything below with the summary, including anything you had written yourself. It happened in an instant, and there was no getting it back.

**What this fixes for you:**

* **Dex now stops rather than guesses.** If the marked-off section on a page looks wrong in any way, Dex leaves that page completely alone and moves on to the next one, instead of writing into it and hoping for the best.
* **Three separate checks, not one.** The problem is caught when Dex first reads the page, again just before it writes, and once more inside the writing itself — so one missed check can't let it slip through.
* **Nothing else changes.** Pages that look perfectly normal — which is all of them, for almost everyone — are handled exactly as before.

I went looking for this deliberately, by attacking my own code to find ways it could destroy someone's work. The odds of hitting it were slim, but you would never have got those notes back, so it was worth fixing on its own.

### 🔎 Finding a person got faster — and stopped turning up ghosts

Every time you asked Dex about someone, it read its way through a single list of everyone you know. That worked fine at first and got slower as your world grew. Worse, the list could fall out of step with reality: delete or rename someone's page and they could keep appearing in searches, pointing at a page that wasn't there any more.

Dex now keeps a small, disposable index built from your actual pages, and rebuilds it whenever anything changes.

**What this fixes for you:**

* **People you've deleted actually disappear.** Removing or renaming someone's page now removes them from search, instead of leaving a ghost behind that points nowhere.
* **Looking someone up stays quick as your world grows.** Dex no longer re-reads an ever-growing list every single time you ask about someone.
* **Your notes are still the only thing that counts.** The index is disposable — Dex can throw it away and rebuild it from your pages at any moment. It never travels between your machines, so two computers can't end up disagreeing about it.
* **A small typo no longer makes someone vanish.** A formatting mistake at the top of a person's page used to drop them out of search entirely. They now stay findable by name, with only the unreliable details left blank rather than guessed at.
* **Two things at once no longer breaks a search.** If Dex happens to be updating the index at the exact moment you ask about someone, your question waits a moment and falls back to the last good copy, rather than failing.

**Behind the scenes:** the test version of Dex now publishes its own vault package, the same way the stable version does.

---

## [1.69.0] — 🎯 Dex picks the right tool more often — and stops confusing similar ones (2026-07-22)

Before, if you said "clean up my inbox" or "prep me for my 2pm," Dex sometimes didn't reach for the right built-in skill, because those skills didn't clearly spell out *when* to use them.

**What this fixes for you:**

- **The right skill fires when you ask.** I rewrote how 49 of Dex's built-in skills describe themselves, so everyday phrasing — "plan my week," "clean up my inbox," "connect my calendar" — reliably lands on the right one. Several skills that previously wouldn't trigger on their own now do.

- **No more confusing the twins.** Skills that do similar-sounding things — planning your day versus reviewing it — now point at each other, so Dex stops reaching for the wrong one.

- **Your career wins get captured again.** A behind-the-scenes step during career coaching that quietly stopped working — logging your achievements — is fixed.

- **New skills stay good.** I added a built-in quality check, so any new skill — yours or mine — gets graded on whether it'll actually fire and behave safely before it ships.

## [1.68.0] — 🚪 Every way Dex changes your vault now goes through one safe door (2026-07-22)

For months, different parts of Dex changed your files in different ways — installing, updating, undoing, fixing itself. This release routes every one of them through the single protected engine built over the last week, and gives you a whole shelf of new role-specific tools you can turn on safely.

**What this changes for you:**

* **One safe door for every change.** Installing Dex, updating it, adding a feature, letting Dex Doctor fix something, or undoing an update — all of it now goes through the same engine that shows you exactly what will change, backs it up first, and can undo it. There are no longer any side paths that quietly edit your files a different way.
* **New tools, turned on the safe way.** Two dozen role-specific tools that shipped quietly inside Dex — for sales, product, and engineering work (things like account planning, roadmap reviews, and tracking technical debt) — can now be switched on through `/dex-level-up`. Turning one on shows you exactly what it adds and can be undone, and it will never overwrite a tool you've customized yourself.
* **Turning on a feature can never overwrite your own version.** If you've already made your own tool with the same name, Dex spots the difference and stops to ask, rather than replacing your work.
* **A smooth bridge from older versions.** If you're updating from an earlier Dex, this release carries you onto the new safe engine cleanly, resuming safely even if a previous update was interrupted.

This is the release where the "updates that can't hurt your files" promise becomes true everywhere, not just in the newest parts. Every piece passed an independent security review before shipping.

---

## [1.67.0] — 🧭 Three new leadership tools, and a full, honest history of every change Dex makes (2026-07-22)

The safe-update machinery from the last two releases now has a face you can actually use — plus the first three tools built to run through it end to end.

**What this changes for you:**

* **Three new tools for leading, not just organizing.** `/decision-log` captures a real decision — the context, the options you weighed, why you chose, and when to revisit — so it doesn't evaporate into a meeting. `/delegate-check` shows what you've handed to other people, where each one stands, and who needs a nudge. `/weekly-reflection` is a two-minute prompt on what gave you energy and what drained it, separate from your metrics review.
* **Dex Doctor now shows updates in plain groups.** When there's anything to update, you see it sorted into five simple buckets: new and safe, needs your review, preserved as-is, something to continue or undo, and your receipts. The wording can vary, but the facts underneath — what changed, what's yours, what can be undone — are always exact.
* **A complete, tamper-evident history of every change.** Dex keeps a running log of everything it installs, adopts, or undoes in your vault. If any past entry is altered or a file goes missing, Dex notices and tells you how to repair it — and an ordinary crash mid-write now heals itself instead of getting stuck.
* **Dex stops quietly editing your Mac's background settings.** When your vault moves, Dex used to silently rewrite system startup files. Now it just tells you what it noticed and points you to `/dex-doctor` to fix it safely — nothing on your machine changes without you.
* **Proven against a deliberately broken vault.** Everything above was stress-tested against a vault packed with every nasty edge case at once — corrupted files, broken shortcuts, interrupted updates — and had to come through without changing a single thing it wasn't asked to.

Every part of this release passed an independent security review before shipping.

---

## [1.66.0] — ↩️ Every change Dex makes can now be undone — and your data files are protected too (2026-07-21)

This morning's release gave Dex full sight of what an update would change. This one adds the hands: Dex can now apply those changes safely, and take any of them back.

**What this changes for you:**

* **Nothing is applied without a double-check.** Before writing anything, Dex shows exactly what will change and gets an approval bound to that exact list. At the moment of writing, it re-checks everything from scratch — if anything on disk moved in between, it refuses and asks again rather than guessing.
* **Every change comes with an undo.** Each applied change produces a receipt, and Dex can restore things to exactly how they were, down to the last detail. If you've edited a file since, Dex refuses to undo over your edit and tells you which file, instead of destroying your work.
* **A crash can never leave you half-changed.** Pull the plug at any instant during an apply or an undo and you end up either fully done or exactly where you started. This was independently attack-tested at every possible interruption point.
* **Databases get real protection.** Some tools keep your data in database files that a straightforward copy can silently corrupt. Dex now backs these up the one safe way, verifies the result, and — after a security reviewer proved a subtle power-loss risk — restores them in an order that no crash timing can corrupt.
* **A heads-up if your vault lives in Dropbox, iCloud, or OneDrive.** Sync services can corrupt databases mid-write, so Dex now asks before backing up a database inside one.
* **Honest housekeeping.** Dex keeps the last three undo points (about the last three changes), warns if they ever grow past about 2GB of disk, and tells you plainly when something is too old to undo.

Every piece of this release passed an independent security review, deliberately trying to break it, before it shipped.

---

## [1.65.0] — 🔍 Dex now knows exactly what an update would change — before it changes anything (2026-07-21)

Until now, updating Dex meant trusting that the new version and your vault would get along. This release gives Dex full sight before any future update touches anything.

**What this changes for you:**

* **Every release now carries a complete packing list.** Each new version of Dex ships with an exact inventory of what's inside, and the release build fails if that list is ever incomplete — so "what's in this update?" always has a precise answer.
* **Dex can now read your vault like a map — without touching it.** It can tell what came from Dex, what you've customized (so updates will respect it), what's yours alone, and what it doesn't recognize. Anything unrecognized is reported honestly instead of guessed at.
* **You'll be able to skip parts of an update safely.** The planning engine guarantees that saying "not this one" to any piece never changes what happens to the rest — each piece is decided completely on its own.
* **`/dex-doctor` gained two new checks** that report on all of the above, in the same honest working / off / broken / couldn't-check language as everything else.

This completes the "look, don't touch" phase of the update-safety program. Next up: applying updates through this map, with automatic backups and undo in a single step.

---

## [1.64.0] — 🛡️ Updates that can no longer harm your files, and the last of the leftovers cleared out (2026-07-21)

This release finishes two stories that began yesterday: making Dex updates fundamentally safe, and getting the last of the maker's own files out of your install.

**What this changes for you:**

* **Updates now run through a protected engine.** For vaults on the new layout, updating no longer mixes Dex's changes into your files the old way. Instead: Dex backs everything up, applies the new version, checks its own work, and can undo the whole thing exactly. If your machine crashes mid-update, you end up either fully updated or exactly where you started — never in between.
* **Your vault can become fully yours.** New machinery (not yet switched on by default) can separate Dex's code from your content entirely, so your notes live in their own private space, with its own history, that updates physically cannot touch — with a practice run first and a single step to change your mind.
* **A few old files from the maker's setup are being retired the safe way.** If you ever edited them, your copies are preserved exactly; nothing of yours is touched.
* **Fresh installs land in the right shape automatically**, with plain-English guidance if anything needs a decision.

---

## [1.63.0] — 🏠 Dex only sets up the rooms you actually need (2026-07-20)

Until now every Dex install arrived fully furnished — career coaching, company pages, quarterly goals — whether or not any of that matched your working life.

**What this changes for you:**

* **Dex asks what your work life actually looks like.** New setups keep the core always on — meetings, people and tasks — then ask three quick yes-or-no questions: do you want a Career room, a Companies room, a Quarterly Goals room? Say no and they simply don't exist in your vault, so you're not left with empty folders about a job you don't have. You can switch any room on or off later, and switching one off never deletes anything you wrote.
* **If you already use those features, nothing changes.** Existing setups keep every room exactly as it is.
* **The foundations for worry-free updates are in place.** Dex now has a single rulebook saying, for every file, whether it belongs to Dex or to you — plus a new update engine that backs up before touching anything, checks its own work, and can undo it exactly. If an update is ever interrupted, even by a crash, your files end up either completely untouched or completely updated — never half-done. You'll feel this properly in the next few releases, as updating becomes a single step with one-click undo.
* **The last of my own files are on their way out.** Earlier versions shipped with a few of my personal notes mixed in. Most went in this release, and the machinery to remove the final few safely — without disturbing anyone's update history — ships here too.

---

## [1.62.0] — 🔐 Some housekeeping on your connection keys, and Dex never updates itself behind your back (2026-07-20)

A round of tidying up, and one thing you're now in control of.

**What this changes for you:**

* **Your connection keys now live in a private file of their own.** When you connect a tool like Todoist or Trello, Dex saves a key that lets the two talk to each other. Those keys used to sit in a settings file inside your Dex folder — and that folder keeps its own history. Dex never sent them anywhere, but if you ever share, publish or back up that folder, they'd travel with it, and old copies linger in the history even after the file changes. So Dex now keeps them in a separate private file, away from all that. If it spots an old key sitting where they used to be, it'll suggest swapping it for a fresh one.
* **Dex's own tidiness check got better at its job.** Dex glances over your files for anything that looks like a key or a password before saving. The old check could be fooled by one written in an unusual way and would say everything was fine. The new one reads your settings properly, and if it genuinely can't tell, it says so rather than assuming.
* **Dex never updates itself without asking.** Dex used to be able to quietly fetch and apply changes to itself when you started a session. Now it only *notices* that a newer version exists and mentions it. Nothing changes until you say so.
* **Your own files survive an update.** Files and settings that only exist on your machine are kept safe through an update or a rollback, rather than risking being written over.
* **Task syncing with Jira works reliably again**, and an add-on I no longer wanted to ship was taken out of the package.

---

## [1.61.0] — 🧪 Behind the scenes: groundwork for a test version of Dex (2026-07-14)

Behind the scenes, I can now build a test version of Dex alongside the normal one, and every version gets a permanent marker pointing at exactly what was in it. Nothing changes for you yet.

**What this changes today:**

* **The normal version is unaffected.** Stable releases are still tidied up and published on GitHub exactly as before.
* **Test builds are ready internally.** Once a test line of Dex exists, it can be built with the same tidying and the same packing list as the stable one — without being published, and without becoming the version people get by default.
* **Every version Dex builds keeps a permanent identity.** Each one is marked so its exact contents and packing list can still be found later — which is what lets a rollback reach an older version reliably.
* **You can't choose the test version yet.** Updating, rolling back, and switching between the stable and test versions all behave exactly as before; the controls come later.

---

## [1.60.0] — 🧪 Behind the scenes: more test-version groundwork (nothing changes for you yet) (2026-07-13)

Dex now has the internal groundwork needed for a future opt-in test version. Its health check understands which line of Dex an installation is on, so future test users will not get false "couldn't verify" warnings from being compared against the stable version.

**What this changes for you today:**

* **Stable updates work exactly as before.** Existing installations still use the stable release path, including profiles that do not yet contain the new internal setting.
* **Unverifiable channels fail safely.** Health checks report that they could not verify a missing beta release or invalid channel instead of treating it as broken or silently trusting stable code.
* **Beta is not selectable yet.** This release adds only the safety foundation; update, rollback, and channel-switching controls will arrive separately.

---

## [1.59.0] — ⏱️ Dex stops calling a working feature "broken" just because your Mac was slow to start it (2026-07-13)

Dex's health check gave built-in services just 1.5 seconds to wake up. On a slower or busy machine, a service could still be starting normally when Dex labelled it broken. Those services now get a fair eight-second window, with enough room in the overall check for the slower start to finish without changing the usual quick path.

**What this fixes for you:**

* **Slow starts no longer look like failures.** `/dex-doctor` and nightly health checks wait long enough for working built-in services to answer, even when your machine is under load.
* **Unusually slow setups can choose a longer window.** If your built-in services genuinely need more than the standard eight seconds, you can set `DEX_MCP_HANDSHAKE_TIMEOUT` to the number of seconds you want; if it's missing or doesn't make sense, Dex safely keeps the standard eight.

---

## [1.58.0] — ✅ Your tasks and priorities are handled more carefully (2026-07-13)

A close review of the code that edits your task and priority files turned up eight ways Dex could quietly mishandle them. All eight are now fixed, each locked in by a test so they can't come back.

**What this fixes for you:**

* **Completing a task marks the *right* one.** If two tasks had similar wording — one title sitting word-for-word inside the other — and neither had an ID, saying "done" could flip the wrong task. Dex now matches the exact task, and refuses to guess when it's genuinely ambiguous rather than picking wrong.
* **"Done" actually completes an open task.** If an already-completed copy of a task sat above an open one, Dex could report success without ticking the open one. It now finds the open task and completes it.
* **A file you've edited on Windows stays as you left it.** Completing a task in one no longer quietly rewrites every line in the file — only the one task line changes.
* **Checkbox text inside a task title is safe.** A task whose title happened to contain checkbox characters is no longer mangled when completed.
* **Weekly priorities stay in order.** New "Top 3" priorities are added at the bottom, numbered in sequence — no more entries landing out of order or two items sharing a number.
* **A fourth priority is handled gracefully.** Adding beyond three no longer corrupts the list; the item is numbered correctly and Dex gently notes that "Top 3" is meant to keep your focus tight.
* **Backlog ideas rank correctly.** A captured idea now sorts into the right spot by score instead of jumping ahead of higher-scored ones, and marking an idea implemented no longer alters its title.

---

## [1.57.0] — 📡 Help catch a bad update early — without sharing a word of your content (2026-07-13)

Opt in to help catch bad releases across all vaults — anonymous nightly health counts, no content ever.

**What this fixes for you:**

* **Bad releases can show up within hours.** If you explicitly opt in, Dex shares one tiny verdict after its nightly self-check so maintainers can see when the same update starts breaking across installations.
* **Your work never joins the report.** The verdict contains only counts of what passed and failed, the name of the failing check when something is wrong (drawn from a fixed list), which version of Dex you're on and which line of it, and a random installation number. It never includes names, notes, filenames, paths, or file contents.
* **This choice is separate and defaults to no.** Existing analytics consent does not enable health sharing. Missing, pending, or malformed consent sends nothing, and you can turn health telemetry on or off in plain language anytime.
* **You can inspect every attempt yourself.** Dex keeps a private record on your own machine, line by line, of exactly what it would send — including the times it sent nothing because you hadn't opted in, and the times a send was dropped because the connection failed.

---

## [1.56.0] — 👀 Dex notices the apps you actually have installed (2026-07-13)

When Dex suggests connecting a tool, it now leans on real evidence — is the app sitting in your Applications folder? Is the connector already half set up? — instead of just scanning your notes for mentions. A tool you actually have installed is a far better signal than a passing reference to one.

**What this fixes for you:**

* **"Installed on your Mac" beats a guess.** When Dex offers to connect Things, Trello, Todoist, Zoom, or Teams, it now checks whether the app is actually installed and leads with that — so its suggestions feel observant, not random. An installed app is strong enough to surface on its own.
* **Half-finished setups get noticed.** If a tool's connector is already configured but sync was never switched on, Dex spots the loose end and offers to finish it, rather than treating it as brand new.
* **Suggestions say why.** Each recommendation now comes with its reason in plain words — "installed on your Mac", "already set up but not switched on yet", or how many times you mentioned it — so you understand where the nudge came from.
* **Nothing leaves your machine.** The check is a quick look at your Applications folder and your own settings files — nothing is sent anywhere, and it quietly does nothing on computers that aren't Macs, where those apps don't apply.

---

## [1.55.0] — 🤝 Contributing to Dex is now safer (2026-07-13)

Contributing to Dex is now safer — automatic checks catch personal data before it's shared, and tell contributors in plain English what their change touches.

**What this fixes for you:**

* **Personal details are stopped before a change is accepted.** The automatic checks look only at newly added lines, and name the exact file and line when they find a real email address, a filled-in personal profile or connection identity, personal vault content, or someone's own Dex instructions.
* **Every contribution gets a product map.** A report pinned to the change translates the files touched into recognizable parts of Dex, the things people use them for, and the checks that apply. Outside contributors get exactly the same report on the results page when GitHub won't let me post it as a comment.
* **Messy real-world content gets tested.** The throwaway practice vaults now include accented characters and spaces in filenames, half-written notes, duplicate task headings, and settings files with recoverable mistakes in them — backed by fast automated tests and larger overnight stress tests.
* **A busy machine no longer makes one of my own checks look broken.** One release check now gets more breathing room and a single retry if it simply ran out of time. What Dex promises you at run time is unchanged.

---

## [1.54.0] — 🧾 See exactly what Dex checked before a release reached you (2026-07-13)

Dex's release checks were rigorous but invisible once a release reached you. Each successful release build now publishes a small public page showing the evidence for that exact version, without turning checks that did not run into reassuring green ticks.

* **The proof is tied to one release.** The page names the exact version, the exact snapshots of the code it was built from and published as, when it was checked, and which build produced it.
* **Every check tells the truth.** Checks the successful build actually ran are marked passed; checks that only apply while a change is being proposed are marked plainly as not applicable and not run. Missing evidence stays unknown.
* **A failed later build cannot rewrite history.** The published page remains labelled as the last successful release build, so it never claims to describe newer code that failed.

---

## [1.53.0] — 🔗 Dex now tells you it can connect to your task apps (2026-07-13)

Dex quietly gained two-way sync with Todoist, Things 3, and Trello — but you'd only have found out during first-run setup, or by already knowing to ask. That's a shame for a feature this useful. Now Dex surfaces it the moment it's relevant.

**What this fixes for you:**

* **Mention your task app and Dex offers to connect it.** Say "I keep my tasks in Trello" or "that's on my Todoist" — or just paste a board link — and Dex offers to set up sync right there, in one light line. Say no and it drops it; no nagging.
* **Dex notices the tools you already use.** During the getting-started tour and when you run `/dex-level-up`, Dex now scans your notes for signs of the tools you work with (mentions, links) and leads with the ones that actually fit you — "I noticed you mention Things in a few places" — instead of a generic list.
* **First-time setup leads with what fits you.** Onboarding still offers every integration, but now puts the ones your vault already hints at up top.
* **They're in the catalog now.** The skills list (`/dex-level-up`, `.claude/skills/README.md`) finally names every connect skill — Todoist, Things, Trello, Gmail, Teams, Zoom, Jira, Granola, calendar — so browsing "what can Dex do?" actually shows them.
* **`/integrate-mcp` points you the right way.** The "connect more tools" skill now names the task apps and their built-in setup skills first, instead of sending you to hunt through a marketplace for something Dex already supports natively.

## [1.52.0] — 🩺 Your own tools can now be health-checked for real — only when you say so (2026-07-13)

Tools you build yourself used to sit permanently at "can't tell", because Dex won't run your own code during a checkup without permission. You can now ask `/create-mcp` to prove, once, that one of your tools starts up properly — and, as a separate choice that stays off unless you turn it on, tell Dex it may trust one exact file of yours during nightly and deeper checkups.

* **Your permission is specific and honest.** Dex first shows you exactly which file in your vault it means, along with a fingerprint of its contents, and says plainly that this runs that file as you, and trusts everything the file pulls in.
* **Changed code never inherits old permission.** The name, the location, and the file's fingerprint must all still match. Dex takes both the fingerprint and its own private copy from the very same file it opened — nothing can be swapped underneath it — and only ever runs that copy.
* **Everything else is only checked from the outside.** Anything Dex can't safely vouch for — a missing file, a shortcut standing in for the real one, changed contents, a broken settings list, unusual start-up options, anything that runs over the internet or as a ready-made program, or an entry someone typed in by hand — is refused, with the exact reason.
* **Your trust choices remain yours.** `System/trusted-mcps.yaml` is never shared or shipped, and it's on the list of your own files that an update has to preserve — so an update from me can never add or change what you've trusted.

---

## [1.51.0] — 🔁 Things 3 and Trello sync join the party (2026-07-13)

Real two-way sync landed for Todoist in the last release. This one brings your Mac's Things 3 and your Trello boards onto the same engine — so whichever task app you actually live in, Dex keeps step with it.

**What this fixes for you:**

* **Things 3, fully local, now syncs.** Ask Dex to sync and your pending tasks appear in the right Things Area (mapped from your pillars), the urgent ones land in Today, completions flow both ways, and anything you drop into your Things Inbox comes back for review in your morning plan. No accounts, no network — it all happens on your Mac through Things' own scripting.
* **Trello boards stay in step.** New Dex tasks become cards in the right list, finishing a task moves its card to Done, and cards you add or move on the board come back to you for review — matched to the exact lists you picked during setup, not guessed from their names.
* **Tasks from either tool arrive through your review, never behind your back.** Whatever you created in Things or Trello queues up in your daily plan, where you decide what becomes a Dex task — with duplicate checks and pillar linking — instead of it silently appearing in your backlog.
* **A task title with an apostrophe can't break things anymore.** The Things connection was rebuilt to hand your task text to macOS safely, so quotes, apostrophes, and punctuation in a task name just work instead of causing a failure.
* **Your pillars, not someone else's.** Both connections now read the Areas and lists from your own setup rather than falling back to a fixed built-in set of categories that only fit one person's vault.
* **Honest setup guides, again.** The Things, Trello, and Todoist setup walkthroughs now describe the sync that genuinely exists — the "coming later" note is gone because it's here.

## [1.50.0] — 🔁 Real Todoist sync — the promise, finally built (2026-07-13)

Earlier setups promised automatic two-way Todoist sync that never existed (I removed that promise in 1.36.0). This release builds the real thing, carefully.

**What this fixes for you:**

* **Ask Dex to sync, and it actually syncs.** New Dex tasks appear in Todoist (in the right project via your pillar mapping), tasks you complete in Dex get closed in Todoist, and tasks you complete in Todoist get marked done in Dex — with the completion recorded everywhere the task appears.
* **Tasks created in Todoist arrive through your review, not behind your back.** Inbound tasks queue up for your daily plan, where they're created properly — with duplicate checking and people/goal linking — instead of being silently injected into your backlog.
* **First sync can't flood anything.** Connecting starts clean from that moment; your existing backlog is never bulk-pushed to Todoist, and Todoist history is never bulk-imported.
* **Preview before you trust it.** A dry-run mode reports exactly what a sync would do while changing nothing, anywhere.
* **Built on Todoist's current platform.** The old attempt was built against a version of Todoist's connection that Todoist retired in early 2026; this is built and tested against the current version of Todoist's connection, and it copes properly when Todoist asks it to slow down.
* **One connector failing never blocks another.** Each service syncs independently; errors are reported per service, and a failed sync never moves its place-marker forward, so nothing gets skipped next time.

Things 3 and Trello sync arrive next on the same engine.

## [1.49.0] — 🌙 Dex now checks itself overnight — and tells you what changed when something breaks (2026-07-13)

Dex's safe release checks used to run only when someone asked for a deep diagnosis or
prepared a release. A problem that appeared between updates could therefore sit quietly
until the next manual check.

**What this fixes for you:**

* **Dex checks its core journeys every night.** At 03:15 it safely tests configuration,
  task creation, built-in services, skills, and its automatic background steps in temporary copies without writing
  into your live vault.
* **The next session tells you when something broke.** You see the affected journey and
  its concrete failure, while healthy nights stay silent.
* **`/dex-doctor` narrows down what changed.** It compares the last passing night with the
  first broken one and reports only matching configuration edits, custom-skill edits, or
  a Dex update—without inventing a cause when the evidence is not there.
* **You can look at the evidence yourself.** The latest result and a capped history sit as plain
  text files in your own folders, written so you never catch one half-finished.

## [1.48.0] — ☀️ Your morning plan now shows what your meetings turned into (2026-07-13)

Tasks extracted from meetings used to land in your backlog without a moment to review them, and tasks that guessed at a goal link had no way to be confirmed. The daily plan now closes both loops.

**What this fixes for you:**

* **One glance at what your meetings produced.** The daily plan lists tasks created from recent meetings, each with the meeting it came from and its due date — so nothing your meetings generated slips past you.
* **Likely goal links get a yes or no.** When Dex links a task to a quarterly goal with a "(?)" (meaning "probably, but confirm"), the daily plan walks you through them in one pass — keep the link or clear it, one word each. A new under-the-hood tool makes the answer stick properly, so you never have to edit task files by hand.
* **Meetings nobody has turned into tasks get a nudge.** If meetings are sitting with action items nobody turned into tasks, the plan says so and points at `/process-meetings`.
* **Quiet when there's nothing to review.** No "0 tasks from meetings" noise on quiet days.

## [1.47.0] — 🔧 Behind the scenes: my own checks stopped tripping over themselves (2026-07-12)

The automated checks that run on every proposed change could fail with a confusing "cannot find a common ancestor" error that had nothing to do with the change itself — a self-inflicted glitch in how the checks fetched the project's main line.

**What this fixes for you:**

* **Contributor and update checks stop flaking.** The checks now download the project's main line in full instead of a partial copy, so they can always compare your change against it. The earlier partial-fetch was the actual cause of the spurious "no common ancestor" failures — not, as first suspected, anything rewriting the project history.
* **A guard keeps it from coming back.** A new test stops the release if any check goes back to the partial copy.

---

## [1.46.0] — 🔧 Two recent fixes, finished properly (2026-07-12)

An independent review of this week's safety fixes caught two cases where a fix didn't fully deliver what it promised. Both are now closed.

**What this fixes for you:**

* **Checking a task off directly in your task list now updates everywhere.** A recent change meant that ticking a box straight in `Tasks.md` (rather than through chat or a person page) quietly stopped updating the linked person and meeting pages. Those updates flow through again.
* **An empty pillar keyword list no longer wipes your pillars.** Leaving a pillar's keywords blank in your settings could quietly reset *all* your pillars to the defaults. A blank list is now handled safely.

---

## [1.45.0] — 🩺 Dex can prove your setup still works (2026-07-12)

Dex can now tell you when YOUR customizations break it — and updates prove themselves
before declaring success. The checks keep your files and skills safe while separating
problems in your setup from problems in Dex itself.

**What this fixes for you:**

* **Your custom skills and connections get an exact diagnosis.** `/dex-doctor` names the
  file that needs attention and tells you to fix or remove that customization, rather
  than blaming Dex or suggesting an unrelated rollback.
* **Deep checks exercise real journeys without risking your vault.** Dex loads settings files,
  creates and updates a task, starts only Dex's own built-in services, and checks every skill
  and background step in temporary copies. It never runs skills you wrote yourself, contacts the network,
  or writes into your live vault.
* **Updates and rollbacks verify the result.** Both flows run the doctor and its quick
  self-tests before declaring success, and rollback cleanup uses Dex's own list of the files
  it shipped, so files you created remain yours.
* **Changes to shipped Dex files are visible before an update.** The doctor warns which
  modified files may conflict while leaving the places you're meant to customize alone.

## [1.44.0] — 🧠 Person pages now get smarter, not just longer (2026-07-12)

Dex started building person pages by itself — meetings, tasks, dates piling up. But accumulation isn't understanding: a page that only grows becomes a list nobody reads. A new tidying pass fixes that.

**What this fixes for you:**

* **Every active person page keeps a living summary.** A short "who this person is to you right now" section — role, what you've been meeting about, open threads — distilled from their recent meetings and tasks, refreshed as things change.
* **It never touches your own writing.** The summary lives in its own clearly marked block. If you ever edit inside that block, Dex takes the hint and permanently stops maintaining that page's summary (and the doctor checkup tells you it did).
* **Costs stay small and predictable.** At most five pages per sync, each page at most weekly, and only when something new actually happened for that person. It runs only if you already use an AI key for meeting processing, and one settings line (`entity_gardener: enabled: false`) turns it off.
* **Nothing is written on a bad day.** If the AI returns nothing useful, the page is left exactly as it was — and failures now print the actual reason instead of just an error count.

---

## [1.43.0] — ✅ Adding a task never fails just because a priority is busy (2026-07-12)

When a priority level was already full, Dex used to refuse to create the task at all — and that refusal was easy to miss in a wall of on-screen text, so the task either vanished or landed at the wrong priority.

**What this fixes for you:**

* **Your task always gets created.** If a priority level is over its guideline, Dex still adds the task there and simply notes that the level is getting crowded — it never silently drops the task or quietly downgrades it.
* **The nudge is gentle, not a wall.** You see a one-line heads-up with the current count, so you can rebalance when you choose to — not mid-thought.
* **A pillar keyword like `1:1` no longer breaks task filing.** Certain shorthand written in your pillar settings could crash the step that guesses which pillar a task belongs to; it's now handled safely. Thanks to stevegranshaw for reporting.

---

## [1.42.0] — 💬 Dex now tells the truth about what your setup can do (2026-07-12)

Some setup and recovery guidance could promise features that never reached your active Dex, point you to skills that did not exist, or treat an optional choice as a failure.

**What this fixes for you:**

* **Model setup no longer leads you into a dead end.** Dex used to offer budget and offline settings that only ever configured Pi — a separate tool Dex no longer ships — so they did nothing. They're gone, and Dex no longer guesses how much memory your computer has.
* **Parked meeting experiments stay out of your way.** A leftover beta handout for meeting rituals, never wired up, no longer tells testers that `/daily-plan` will surface recurring-meeting previews when that feature is not connected.
* **Integration prompts now open a skill that exists.** Setup and post-update guidance sends you to `/integrate-mcp` for Notion, Slack, and Google Workspace instead of naming skills Dex cannot run.
* **Calendar onboarding fits your operating system.** macOS users still get the permission steps they need; Windows and Linux users now get a clear explanation that calendar sync is macOS-only and can continue setup without looping on impossible instructions.
* **Optional features are described consistently.** A feature that is off stays calm and healthy, a missing or broken feature includes the real fix, and an uncertain check simply admits it could not verify the state.
* **Developer-only test tools no longer clutter your install.** One-off diagnostics and an obsolete background-job repair tool are gone; `/dex-doctor` remains the supported place to check background-job health.

---

## [1.41.0] — 🩺 Your checkup now tells the truth on a brand-new Dex (2026-07-12)

A fresh install could mistake other Dex products or optional features for failures, miss one of its own services, and inherit integration choices that belonged to the release builder.

**What this fixes for you:**

* **Other Dex products stay out of your checkup.** Background jobs belonging to a different Dex installation are skipped in one quiet note instead of being reported as broken against the wrong vault.
* **Calendar access tells you exactly what is missing.** Write-only access is now explained as insufficient for reading your calendar, with the right guidance to grant full access; unfamiliar permission states include the value Dex actually received.
* **Every built-in service is checked.** The session-memory service is included on fresh installs, and an automatic consistency check prevents future services from being added without being checked.
* **Checkup totals add up.** Status summaries now use the numbers from the checkup that just ran instead of copying contradictory example totals.
* **Career features stay quietly optional.** If career tracking is not set up, Dex offers the setup skill calmly without an error, a missing-file warning, or a private path from your Mac.
* **New installs start genuinely clean.** Slack and every related meeting or planning automation begin off, so a new vault no longer inherits someone else's connected-tool state or gets noisy connection warnings.
---

## [1.40.0] — 🎙️ Granola setup now tells you the truth (2026-07-12)

Granola could be fully connected while Dex said it was missing, look ready without the key it needed, or ignore your choice to process meetings manually.

**What this fixes for you:**

* **Connected now means ready to sync.** Setup and the background checks now look for the actual Granola key that meeting sync needs, so simply having the app installed — or an old leftover file — can no longer produce a false green light.
* **Manual processing stays manual.** Choosing manual mode now saves the setting in the right form, and existing vaults with the older form are still understood instead of silently switching to automatic processing.
* **Fresh installs show the real next step.** Dex detects the Granola app without claiming meeting intelligence is already connected, then points you to `/granola-setup` and explains that you'll need a Granola Business plan to get the key.
* **Every setup path follows the same model.** Onboarding, updates, analytics, and meeting guidance agree on the official Granola connection, so you no longer get contradictory instructions depending on where you ask.

---

## [1.39.0] — 🛟 Four ways your work could quietly vanish, all closed (2026-07-12)

An outside review of Dex's safety net found four situations where your own work could disappear without anyone noticing. All four are fixed.

**What this fixes for you:**

* **Undoing an update no longer undoes your week.** `/dex-rollback` used to put your tasks, quarterly goals and weekly priorities back to how they looked at the last update — losing everything you'd added since — while cheerfully telling you your data was safe. Now everything you've written is set aside first and put back afterwards, and if anything clashes, both versions are kept for you in `System/rollback-rescue/`.
* **Two meetings with the same name stop overwriting each other.** A recurring "1:1" or "Standup" happening twice in one day used to end up as a single note, with the second meeting silently replacing the first. Both are kept now.
* **Obsidian syncing stopped doing pointless work.** It was rewriting files whenever anything changed, whether or not the thing it cared about had changed at all. Now it only acts on a real change — and if it keeps failing, it tells you at the start of your next session instead of failing in silence.
* **Updating by hand no longer drops folders.** The manual instructions quietly missed your Resources folder and your saved session learnings while claiming everything was preserved. Both are included now.

---

## [1.38.0] — 🔗 Tasks now connect themselves to your people, companies, and goals (2026-07-12)

Two long-standing gaps closed at once: tasks extracted from meetings finally get real, trackable IDs, and every task you create now links itself to the right person page, company, and quarterly goal — carefully, never by guessing.

**What this fixes for you:**

* **Meeting action items become real tasks with a closed loop.** Before, meeting notes carried made-up task IDs that collided and matched nothing. Now the note gets a plain checkbox, Dex creates the real task, writes the real ID back onto that exact line — and when you complete the task, the checkbox in the meeting note ticks itself too.
* **Name a person, get the right link.** Say "task about the pricing deck for Sarah" and Dex matches "Sarah" against your people directory — by email, alias, or name. If two Sarahs match, it asks instead of picking one. It never invents a link to a page that doesn't exist.
* **Companies match from a name, a web address, or even a link.** "acme.com", "Acme", or a pasted link all find the same company page.
* **Tasks find their goal.** When a new task clearly serves one of your quarterly goals, it links itself. When the match is only likely, it links with a visible "(?)" you can confirm or clear — uncertain never masquerades as certain.
* **Old meeting notes heal instead of breaking.** If an old note already carries one of the legacy made-up IDs, Dex adopts it rather than creating a rival one, so nothing you have is left stranded.
* **Pillar names just work.** You can refer to a pillar by its display name ("Deal Support") or its internal ID — both work.

## [1.37.0] — 👥 Your people and company pages now build themselves (2026-07-12)

Dex has always said your person and company pages would look after themselves. Until now they didn't. Nothing actually created a page, four different page layouts had grown up side by side, and the step meant to update someone after a meeting had quietly been doing nothing since the day it shipped. This is the release where the promise becomes real.

**What this changes for you:**

* **Pages appear on their own.** When someone turns up in your meetings often enough to matter, Dex creates their page — their role, the company they're at, and the history of when you've met. Same for the companies behind them. You choose whether this happens automatically, gets suggested to you first, or stays off.
* **Colleagues and outsiders get filed correctly.** Dex tells them apart by their email address rather than guessing, so customers stop landing in your internal folder.
* **One page layout, at last.** Pages in any of the older formats still open and still work — Dex reads them all. Anything it genuinely can't make sense of is set aside untouched rather than overwritten.
* **Your own writing is off limits.** Dex only ever edits inside its own clearly marked section of a page. Anything you wrote yourself it leaves exactly as it found it.
* **Finding the right person got much better.** Dex works through email, then nickname, then full name, then first name — and when two people could both be the match, it asks you instead of picking one.

## [1.36.0] — ✅ Every promise about tasks is now one Dex keeps (2026-07-12)

A few task features described things that didn't actually happen: the Todoist, Things, and Trello setups promised automatic two-way sync that was never built, the inbox triage helper read planning files from locations that no longer exist, and some flows quietly wrote tasks in a way the rest of the system couldn't track. This release makes every promise honest, and every way of capturing a task creates a real, tracked task.

**What this fixes for you:**

* **Todoist, Things, and Trello setups now tell the truth.** They connect Dex so you can check, create, and complete tasks in those apps *on request, in conversation* — and they say plainly that there's no automatic background sync. Before, setup walked you through configuring "auto-sync" choices that did nothing.
* **Inbox triage reads your real plans again.** `/triage` was reading your weekly priorities and quarterly goals from folders that were reorganized long ago, so its routing suggestions ignored your actual priorities.
* **Every captured task is now a real task.** Triage and end-of-day follow-ups used to write plain checkboxes into files; those never got a task ID, so completion tracking, duplicate detection, and goal progress couldn't see them. Both now create tasks properly, carrying the person, company, due date, and goal details they learned along the way.
* **Phone-captured items are handled honestly.** The morning-plan flow claimed one tool both checked and created your captured tasks; it only checked. The instructions now match reality, and the misleading option was removed from the tool itself.

## [1.35.0] — 🗂️ Tasks now remember what you told them (2026-07-11)

When you created a task and confirmed its pillar and priority, Dex wrote them down — and then never read them back, re-guessing both from the task's wording every time it listed your tasks. A P0 could show up as P2 unless its title happened to sound urgent. This release makes task details stick, and adds the fields tasks always needed.

**What this fixes for you:**

* **The priority and pillar you confirm are the ones you see.** Lists, focus suggestions, and limits now read the stored values instead of guessing from the title.
* **Tasks linked to a weekly priority finally count.** Goal and week progress now include tasks you created through Dex — before, those links were written where nothing could read them, so those totals showed zero.
* **Tasks can carry a due date, a project, and a quarterly goal.** All optional, all checked when set — an unknown goal or missing project file gets a helpful error listing what's available instead of a silent dead link.
* **Duplicate detection stops teaching the wrong habit.** When Dex flags a similar task, you can now say "create it anyway" — before, the suggested workaround was to reword the title, which defeated the duplicate check entirely.
* **A rare data-loss bug is gone.** Adding a task to a section whose heading appeared twice in your task file could silently delete everything after the second heading. Inserts are now safe no matter what your file looks like.
* **Completed tasks stay clickable in Obsidian.** The completion timestamp used to be written where it broke Obsidian's link-to-this-line feature; it now goes before the link marker.
* **Meeting prep sees all your meetings again.** Synced meetings are stored in dated folders that the meeting memory never looked inside — daily plans and meeting prep were blind to them. Both now scan the full folder tree.

## [1.34.1] — 🤝 Dex's release checks no longer break contributor setups (2026-07-12)

Release checks now leave the copy of the project's history on your machine intact, and explain when they cannot compare it.

**What this fixes for you:**

* **My checks no longer trim down the copy of the project history on your machine.** They now leave it intact when you run them yourself.
* **A failed history comparison now explains how to fix it.** Instead of stopping with no output, Dex tells you to fetch the full project history and try again.

## [1.34.0] — 🔗 People in your notes now link themselves — safely (2026-07-11)

People auto-linking was promised but never shipped (issue #46); this release finally delivers it with safeguards that keep links accurate.

**What this fixes for you:**

* **People become connected on their first useful mention.** Full names, unique aliases, and safe unique first names now create links back to the right person page without cluttering every mention.
* **Dex never guesses on ambiguous names.** Shared first names, common English words, and names that could refer to someone unknown stay as plain text.
* **Your identity and carefully formatted text stay untouched.** Your own name, existing links, note metadata, code, and Markdown links are preserved, and running the feature again adds nothing extra.

---

## [1.33.0] — 🚦 'Off' and 'broken' now mean different things — everywhere (2026-07-11)

Dex could describe an optional feature as broken in one place and merely disconnected in another; this release gives those responses one shared meaning.

**What this fixes for you:**

* **Optional features stay peacefully off.** If you deliberately did not enable or configure something, Dex treats it as healthy, never uses an error tone, and never nags you to fix it.
* **Real failures stand out.** “Broken” is reserved for a feature that is configured and expected to work but is failing, so genuine problems no longer look like personal setup choices.
* **Missing software has its own answer.** When a required app, or a piece of software it depends on, is missing, Dex says that directly instead of calling the feature broken.
* **Uncertain checks admit uncertainty.** If a check itself fails, Dex reports that it could not determine the state instead of inventing a diagnosis.

---

## [1.32.0] — 🧰 Dex can no longer tell you to use tools that don't exist (2026-07-11)

Some instructions could send you looking for a tool or runnable helper that was never included, leaving you stuck at the moment Dex was supposed to help.

**What this fixes for you:**

* **Tool instructions now match what Dex can actually use.** Every release checks each named tool against what Dex ships or deliberately supports through an installed connection, so stale or mistyped names stop the release.
* **A skill pointing at something missing now blocks a release.** If instructions point to a missing required helper, the release fails instead of passing with a warning; truly optional helpers remain clearly identified.
* **Skill-creation guidance no longer points to a missing file.** The shipped guidance now points to the skill creator that actually exists.

---

## [1.31.0] — 📅 Dex asks which calendar is yours instead of guessing (2026-07-11)

Empty calendar results were traced back to onboarding guessing a work calendar name that did not match the names Apple Calendar actually uses.

**What this fixes for you:**

* **You choose from calendars Dex can actually see.** Onboarding shows the exact Calendar.app names and saves your selection instead of constructing one from your email address.
* **Wrong calendar names are caught during setup.** If a typed name does not match, Dex shows the available calendars and asks again before an empty schedule can surprise you later.
* **Calendar permissions no longer block onboarding.** Dex explains the one-time macOS setting, lets you try again, or records that you skipped so `/dex-doctor` can confirm the setup later.

---

## [1.30.0] — 🔔 Dex now tells you when its background sync has quietly stopped (2026-07-11)

A beta user's meeting sync was dead from February to July with no signal, so Dex now surfaces that silent failure at the start of your next session.

**What this fixes for you:**

* **You will know when meeting sync has stopped.** If its background service is installed but has not run recently, Dex tells you when you next start a session and points you to `/dex-doctor`.
* **A never-started service no longer looks fine.** Dex calls out a configured background sync that has no record of ever running.
* **Normal sessions stay quiet.** Fresh services, and optional services you have never installed, do not create an alert.

---

## [1.29.0] — ✅ Creating tasks works again (2026-07-11)

Since mid-February, asking Dex to create a task quietly failed with a technical error — every time, for everyone. A code mix-up made the task tool trip over an optional search feature even when that feature wasn't installed, and the existing tests happened to sidestep the exact switch that was broken, so nothing caught it.

**What this fixes for you:**

* **"Create a task to…" actually creates the task.** The error that blocked every task creation — and also broke meeting-context lookups and inbox processing — is gone.
* **This can't silently break again.** Dex now tests task creation the exact way your vault runs it: starting the real task service and creating, listing, and completing a task end to end. If a future change breaks task creation, the release checks catch it before an update reaches you.

---

## [1.28.0] — 📦 Installs now contain the Dex features they promise (2026-07-11)

Some install and update paths looked successful while quietly leaving out working parts of Dex, carrying developer-only files, or saving connection settings somewhere Claude Code never reads. This release makes installs complete and checks them through the same journeys you use.

**What this fixes for you:**

* **Downloading Dex as a zip file now gives you complete skills.** Document, presentation, PDF, and other scripted skills could arrive as instructions with no working code behind them. ZIP downloads now include everything those skills need to run.
* **Updates no longer dump 58 of my own test files into your folders.** Releases now leave out test suites and developer setup files reliably, even when filenames contain spaces, and no longer include commands that point at files you do not have.
* **Setup and Claude Code now read your connection settings from the same place.** New setup, Claude Code, and Dex's health checks all look in one place. Existing vaults that use the old location still work, and Dex tells you when it is relying on that fallback.
* **Release checks now use Dex the way you do.** They complete real onboarding and task journeys, confirm meeting updates are written back, start every built-in service, validate every shipped skill, and run every automatic background step in a separate test vault. Packaging and startup failures should be caught before an update reaches you.

*Version note: Dex's own version number jumps from 1.26.0 to 1.28.0 to catch up with the already-published 1.27.0 changelog entry.*

---

## [1.27.0] — 🩺 /dex-doctor: a real system checkup that tells the truth (2026-07-11)

Replaces `/health-check` with a rigorous whole-system diagnostic that knows the difference between "off", "broken", "couldn't check", and "fine" — built against the exact ways things broke in the July 2026 audit.

**What this fixes for you:**

* **One honest answer to "is my Dex actually working?"** Run `/dex-doctor` and get a clear report: what's healthy, what's broken, what's switched off by choice, and what the doctor itself couldn't verify. Nothing is hidden, nothing is collapsed.
* **It heals what's safe to heal, silently.** Missing standard folders, an out-of-date settings file, helper scripts that lost permission to run — it fixes these before reporting and tells you it did. For riskier fixes (starting a background job, repairing a broken setting) it proposes one at a time and only acts on your yes.
* **Background jobs are checked honestly — freshness, not just presence.** The doctor confirms each installed Dex job actually ran recently, says when it last ran if it's stale, and spots a job that can no longer start before it becomes your problem.
* **Replaces `/health-check`**, which diagnosed Granola by looking at a file the connector never reads and had other stale assumptions. All references now point at `/dex-doctor`.
* **Deep scan available.** Ask for the deep scan and Dex will actually contact the tools you've connected — Granola, your calendar, and the rest — to confirm the real lookups work, not just that the settings look right.

---

## [1.26.0] — 🧹 A tidy-up, and one missing piece finally shipped (2026-07-11)

The final batch from the dex-core audit — removing things that looked real but were wired to nothing, and shipping one thing that was real but never left the developer's machine.

**What this changes for you:**

* **The integration concierge actually ships.** The vault scanner that recommends which tools to connect (used by onboarding and `/getting-started`) existed only on the developer's Mac — it was never included in the release, so the tour silently skipped it for everyone. It's now included, with its setup-skill references corrected.
* **People auto-linking is paused instead of broken.** Dex's instructions required running a helper that was never shipped (issue #46) — failing with an error on every meeting note and daily plan. The instruction is removed; the real auto-linking feature is queued to be built properly.
* **Deleted two settings files nobody was reading** — they looked official, were wired to nothing, and were behind the whole family of "this service can't be reached" bugs.
* **Removed a dead installer step and a settings file** nothing ever read.

---

## [1.25.0] — 🎙️ Granola stops silently reporting zero meetings (2026-07-11)

Fixes the bug where Granola showed "connected and ready" while every meeting query
returned nothing (reported by a beta user with full diagnosis — thank you, Michelle).

**What this fixes for you:**

* **Your meetings come back.** Dex was asking Granola for your meetings using a date format Granola rejects. The
  rejection was swallowed on the way back and reached you as "you have no meetings."
* **Failures now say so.** If a Granola query fails for any reason, Dex reports
  "Granola query failed" with the cause — it will never again disguise an error as an
  empty calendar.
* **The connection check tells the truth.** It now asks Granola the same way a real meeting
  lookup does, so it can't show green while your actual lookups come back empty.

---

## [1.24.0] — ✅ Honest task completion, and search that only switches on when you ask (2026-07-11)

The last batch of fixes from my top-to-bottom review of Dex.

**What this fixes for you:**

* **"Task marked done" now means it.** If updating a completed task failed in some of its locations, Dex used to report success anyway. It now tells you exactly which locations updated and which failed.
* **No more phantom "something's failing" warning for search you never enabled.** Search-by-meaning is no longer switched on for everyone in advance; it's set up when you actually enable it (`/enable-semantic-search`), or automatically at install if it's already on your machine.
* **Empty calendar results now explain themselves.** If your configured work calendar doesn't match any real calendar, Dex says so and lists the calendars it can see — instead of silently returning nothing.
* **The safety guard actually guards.** A safeguard that blocks damaging actions on your computer had never been switched on, so it had never once run. It's now active.

---

## [1.23.0] — 🩺 The health system tells the truth (2026-07-11)

Fixes from my top-to-bottom review of Dex (every finding independently confirmed before fixing).

**What this fixes for you:**

* **Dex's per-session health check now actually runs.** It was silently skipped on every real install — it looked for a folder layout that only existed on the developer's machine. It now runs when you start a session, stays silent when everything is healthy, and says so if it can't run at all.
* **The background-job checker no longer looks away from real breakage.** It used to skip over Dex's own folders entirely, which hid exactly the failure people were hitting (a background job pointing at a piece of software that isn't there). It now checks directly that every Dex background job can actually start.
* **The changelog-checker background job works on Apple Silicon.** It was looking for a piece of software in a location that only exists on older Intel Macs, so on modern Macs it failed every six hours, forever, without a word. Dex now finds where that software actually lives — and refuses to set up a background job that can't run.
* **Instructions match reality (shipped in 1.22.x line).** Ten places where Dex's own instructions described things that weren't true — search tools named wrongly in the daily skills, the Granola check looking at a file nothing reads, optional Apple Reminders steps that weren't marked optional, and references to files that don't exist.

---

## [1.22.0] — 🧹 Behind the scenes: Dex stops bundling a coding tool nobody was using (2026-07-10)

Every copy of Dex was carrying files for Pi — a separate coding tool that lives in its own
project and was never part of Dex itself. Nobody using Dex needed them, so they've been taken
out, along with a broken shortcut and the leftover settings pointing at them.

Nothing you use changes. Pi carries on exactly as before in its own right; it's simply no
longer riding along inside Dex.

---

## [1.21.0] — 🧹 Behind the scenes: four features removed that were never actually switched on (2026-07-10)

Four things had been sitting inside Dex that you could never actually use: a screen-recording
connection, an early-access gating system, a commitment detector, and a demo mode. The services
behind all of them were never switched on in anyone's install, so none of it could ever run.

They're now gone, along with their setup skills, settings, sample data and documentation.
Nothing you could use has been taken away, because none of this was reachable in the first
place. Your analytics choice is unaffected — that has always been its own separate setting.

---

## [1.20.1] — 🔧 Fixes: a false startup alarm, blocked tasks, and the budget model (2026-06-02)

A round of fixes for small things that were quietly getting in the way.

**What this fixes for you:**

* **No more false "your install is broken" alarm.** On startup, Dex sometimes warned that none of its connected tools were ready and that it "may need reinstalling" — even when everything was working perfectly. It was looking in the wrong folder. Fixed.
* **Tasks won't get wrongly rejected.** Adding a task could fail with "priority limit exceeded" even when you only had a couple of tasks at that level, because Dex was miscounting and reading the priority from the wrong place. It now reads your real backlog correctly.
* **The budget AI model works again.** The low-cost option still pointed at a Google model that has since been retired, so it could fail. It now uses the current Gemini 2.5 Flash (still around 90% cheaper than Claude).
* **Behind the scenes:** the automatic checks that run on every release no longer fail for no reason, so Dex's own release process is healthy again.

Nothing to do on your end — just update.

---

## [1.20.0] - Granola Meetings Now Sync the Official Way (2026-06-01)

For a while, Dex pulled your Granola meetings by reading Granola's local files on your machine. That worked until Granola encrypted those files in v7.162.6, and the local route quietly stopped being viable.

Dex now connects to Granola the supported way: through the official connection Granola offers. It pulls both your notes and your transcripts directly from Granola, so nothing depends on poking around in files on your machine anymore.

**What this means for you:**

* Meeting sync uses Granola's official, supported connection, so there is no more reading of files on your machine
* Both your notes and full transcripts come through
* It keeps working through Granola updates, including encryption changes

**To connect:** Run `/granola-setup` and Dex will walk you through adding your Granola access key — a long password Granola gives you. That access comes with Granola's Business plan, which is available to individuals, not just companies, at $14 a month. You do not need a big corporate plan.

---

## [1.19.0] — Semantic Search Now Covers Your Entire Vault (2026-03-23)

### 🔍 Semantic Search Now Covers Your Entire Vault

**Before:** Smart search only covered 6 folders — meetings, people, projects,
accounts, tasks, and goals. Finding anything in your product briefs, plans, or
session notes required remembering exact keywords.

**Now:** Search by meaning — finding notes by what they're about, not the exact
words — covers 14 areas across your whole vault. Product briefs, plans, session
notes, and reference docs are all searchable this way.

**Result:** Ask "what did we decide about notifications?" or "find past work
on connecting other tools" — Dex finds the right content wherever it lives.

**To pick up the new areas:** Run `/enable-semantic-search`.

---

## [1.18.3] — Setup No Longer Fails on Modern Macs + Jira/Confluence Connects Properly (2026-03-21)

**Setup fix (affects most Mac users):**

Installing Dex and running `/dex-update` used to stop partway through on modern Macs. Some of Dex's helpers are written in a language called Python, and newer Macs refuse to let anything add extra pieces to the copy of Python your computer already relies on.

Dex now keeps its own private set of those helpers inside your vault folder instead. That works on every kind of computer and never touches the one your machine depends on.

**What changed:**
* Installing Dex sets up its own private helper folder inside your vault — no more failures partway through
* Dex's connected tools now use those private helpers instead of your computer's
* `/dex-update` uses the same private helpers, and sets them up first if you're coming from an older Dex
* Windows is handled automatically

**Jira + Confluence fix:**

`/atlassian-setup` pointed at a piece of software that doesn't exist, so connecting Jira and Confluence could never work. Atlassian's official route is a hosted connection — there's nothing to install.

**What changed:**
* Dex now points at Atlassian's official hosted connection
* Nothing to paste in — you just sign in to Atlassian in your browser

**What you need to do:** Run `/dex-update` to get these fixes. If your setup previously stopped partway through, run `./install.sh` again.

---

## [1.18.2] — Fix Background Meeting Sync Installation (2026-03-12)

Setting up automatic meeting sync failed, because it was looking for two files that no longer exist: an old Granola sign-in helper (Granola now saves your sign-in by itself) and a second version of the sync script that was never finished. The original one works fine.

**What changed:**

* The background job now points at the sync script that actually exists
* Setup now checks that Granola has saved your sign-in, instead of calling the removed helper
* No more separate browser sign-in step — Granola handles it automatically
* The sign-in check now simply reports whether you're signed in, instead of running a script that isn't there

**What you need to do:** Run `./install-automation.sh` again — it should complete without errors now.

---

## [1.18.1] — Meeting Sync Now Works Reliably Again (2026-03-05)

In v1.17.0, I switched background meeting sync to Granola's official connection — thinking the "official" route would be more reliable. Turns out that route sends meetings back as free-form writing, meant for an AI to read in conversation, not as tidy data a background job can work with. The sync couldn't make sense of it and quietly fell back to the older meetings already saved on your machine. Meetings were going missing with no error message.

I've switched to connecting to Granola directly instead. It sends back tidy data, includes mobile recordings, and uses the sign-in Granola already keeps on your machine — no separate sign-in needed.

**What this means for you:**

* Meeting sync is reliable again — no more silent failures
* Mobile recordings still sync (that wasn't the problem — the data source was)
* One fewer thing to sign in to: no separate Granola sign-in step
* If you previously went through that extra sign-in setup, you don't need to do anything — the new approach uses your existing Granola sign-in automatically

**What changed under the hood:**

* Background sync now connects to Granola directly instead of going through the official middle layer
* Three helper files that are no longer needed have been removed
* Meetings already saved on your machine are still used when you're offline

---

## [1.18.0] — Skills Now Ask for the Right-Sized AI + Safer Skill Updates (2026-03-02)

Dex skills now say what size of AI they need, so cheap, fast models handle the simple work and the more expensive ones stay reserved for heavy thinking.

**What this means for you:**
- Many built-in skills now state which model they'd prefer
- That preference is written the same way across all the built-in skills
- Updating Dex now knows how to handle those preferences when your version and mine differ

**Conflict handling improvement:**
- During `/dex-update`, when a skill has changed on both sides, Dex can now settle it for you by:
  - keeping your own edits to that skill
  - taking only the new model preference from my version
  - leaving your `*-custom` skills completely alone

This reduces update friction for users who customize built-in skills while still letting new model-routing behavior land safely.

---

## [1.17.0] — Mobile Meeting Recordings Now Sync Automatically (2026-03-01)

If you record meetings on your phone with Granola, those recordings now appear in Dex alongside your desktop meetings. No manual import, no extra steps — they just show up.

This is powered by Granola's official integration, which means it's more reliable and officially supported. Dex will prompt you to sign in to Granola in your browser (takes about 10 seconds), and after that, mobile recordings sync automatically in the background.

**What this means for you:**
- Meetings recorded on your phone now appear in Dex alongside desktop recordings
- One-time sign-in: Dex prompts you when it's time, and walks you through it
- Everything keeps working while you set up — your existing meetings aren't affected

**Behind the scenes:**
- Background sync now uses Granola's official connection instead of a homemade one
- If that connection drops for a while, Dex falls back to the meetings already saved on your machine
- Migration detection tells you when the upgrade is available — no guesswork

**If you set up Dex before this update:** Run `/dex-update` and Dex will detect the upgrade opportunity. When you next run `/process-meetings`, it'll offer to connect you to Granola's official connection.

---

## [1.16.0] — 🕷️ Scrapling is your default web scraper (2026-03-01)

When you share a URL with Dex — an article, a blog post, a page you want summarized — it now uses **Scrapling** every time. Scrapling is free, runs on your machine, and handles sites that block other tools (including Cloudflare-protected pages).

**What this means for you:**
- Share a URL, get the content. No accounts, no credits, no limits.
- Sites that used to come back empty (anti-bot protection) now work out of the box.
- Your data never leaves your machine — Scrapling fetches locally, not through a cloud service.

**What changed under the hood:** Dex now has a safety guard that enforces Scrapling as the default. If the AI ever tries to use a different scraper, the guard catches it and redirects to Scrapling automatically. You don't need to do anything — it just works.

**If you set up Dex before this update:** Run `/dex-update` and Scrapling will be added to your tools automatically. If it asks you to install it, just run: `pip install "scrapling[ai]" && scrapling install`

---

## [1.15.0] — 🔌 The Integrations Release (2026-02-19)

This is a big one. Dex now connects to 8 tools where your real work happens — and it goes both ways. Complete a task in Dex and it's done in Todoist. Get an email flagged in your morning plan because someone hasn't replied in 3 days. See your Jira sprint status right next to your weekly priorities.

Some of you have already been building your own integrations using `/create-mcp` and `/integrate-mcp` — and honestly, that's impressive. But I kept hearing the same thing: "I just want to get up and running without figuring out the plumbing." So it's built in now.

---

### 🔗 8 integrations, ready to go

Each one takes a few minutes to set up. Run the skill, answer a couple of questions, and you're connected. Dex tells you exactly what changed — which skills got smarter, what new capabilities unlocked.

**Communication:**
- **Slack** (`/slack-setup`) — Chat context in your daily plan and meeting prep. Unread DMs, mentions, active threads. No admin approval needed — just Slack open in Chrome. 2-minute setup.
- **Google Workspace** (`/google-workspace-setup`) — Gmail, Google Calendar, and Docs in one connection. Email digest in your morning plan. Follow-up detection flags emails waiting for replies: "Sarah hasn't replied to your pricing email from Monday." Meeting prep shows recent email exchanges with attendees. 3-minute setup.
- **Microsoft Teams** (`/ms-teams-setup`) — Same as Slack but for Teams users. Works alongside Slack — both digests appear, clearly labeled. If your company uses both, Dex handles both.

**Task Management:**
- **Todoist** (`/todoist-setup`) — Two-way task sync. Create in Dex, appears in Todoist. Complete on your phone, done in Dex. Your pillars map to Todoist projects. 1-minute setup.
- **Things 3** (`/things-setup`) — Two-way sync for Mac users. No account needed, works offline, everything stays on your own Mac. Your pillars map to Things Areas, P0/P1 tasks go straight to Today. 30-second setup.
- **Trello** (`/trello-setup`) — Board sync. Cards become tasks. Move a card to "Done" and it's complete in Dex. Your Trello board and your task list stay in sync.

**Meetings & Knowledge:**
- **Zoom** (`/zoom-setup`) — Access recordings, schedule meetings. Smart enough to know if Granola already handles your meeting capture so they don't step on each other.
- **Jira + Confluence** (`/atlassian-setup`) — Sprint status in your daily plan. Project health from Jira. Confluence docs surfaced during meeting prep.

### 🔄 Two-way task sync

This is the headline feature. Connect Todoist, Things 3, Trello, or Jira and your tasks flow between systems automatically. One task in Todoist maps to one task in Dex — even though Dex shows it in meeting notes, person pages, and project pages. Complete anywhere, done everywhere.

The sync is safe by design — it creates, completes, and archives. It never deletes anything.

### 👋 New users: pick your stack during onboarding

When new users set up Dex, Step 8 now asks what tools they use. Pick Gmail and Todoist? You'll be walked through connecting both, and at the end Dex shows you exactly what changed: "Your daily plan now includes an email digest. Meeting prep shows recent emails with attendees. Tasks sync both ways with Todoist." Each tool connection ends with a clear summary of what just got smarter.

### ⚡ Existing users: add integrations anytime

Already using Dex? Just run the setup skill for any tool:

- `/slack-setup` — Slack
- `/google-workspace-setup` — Gmail + Calendar + Docs
- `/ms-teams-setup` — Microsoft Teams
- `/todoist-setup` — Todoist
- `/things-setup` — Things 3
- `/trello-setup` — Trello
- `/zoom-setup` — Zoom
- `/atlassian-setup` — Jira + Confluence

Or run `/dex-level-up` and Dex will suggest which integrations would make the biggest difference based on what you're already doing.

### 🏢 Corporate environments

Some corporate IT policies restrict access for third-party tools. If you hit a wall during setup — a blocked consent screen, a missing permission — just ask Dex about it. There are often creative workarounds: personal access keys that don't need admin approval, or tools like Things 3 that stay entirely on your own machine and never touch corporate systems. Dex generally finds a way if you give it a go.

### 📋 Smarter daily plans and meeting prep

Every skill that touches your day got more useful:

- **`/daily-plan`** now includes email digest, Slack/Teams digest, external task status, Jira sprint progress, and Trello card updates — all in one view.
- **`/meeting-prep`** pulls in recent email exchanges, Slack/Teams messages, Zoom recordings, Confluence docs, and Jira/Trello context for every attendee.
- **`/week-review`** shows email stats, Zoom meeting time, tasks completed across all your tools, and how fast work is moving in Jira, alongside your existing review.
- **`/project-health`** surfaces Trello board status and Jira sprint health for connected projects.
- **`/dex-level-up`** spots unused integration capabilities — "You connected Gmail but haven't enabled email follow-up detection. Try it."

### 🩺 Integration health

Dex checks whether your connected tools are healthy each time you start a session. If something's gone stale — a sign-in that's expired, a service that's dropped out — you'll know right away with a friendly nudge to reconnect, instead of discovering it mid-meeting-prep.

---

## [1.14.0] — 🧠 Dex Got a Brain Upgrade (2026-02-19)

This is the biggest single release since semantic search. Dex remembers things now. It gets smarter each day you use it. Sessions stay fast all day. And your skills take care of their own housekeeping instead of leaving it to you.

---

### 🧠 Memory

**Cross-session memory.** When you start a new chat, Dex now opens with context from previous sessions — what you decided, what's been escalating, what commitments are due. No more re-explaining where you left off. Your daily plan opens with "Based on previous sessions: you discussed Acme Corp 3 times last week, decided to move to negotiation, and Sarah committed to send pricing by Friday — that's today." That context was invisible before. Now it's automatic.

**Critical decisions persist.** When you make an important decision in a session — "decided to move Acme to negotiation by March" — it now survives across sessions. Critical decisions appear at every session start for 30 days, so you never lose track of what you committed to.

**Meetings kept as summaries.** Every meeting you process now gets saved as a short summary instead of the full transcript. Meeting prep and daily planning are dramatically faster — same intelligence, fraction of the processing time.

**Memory that compounds.** The six agents that power your morning intelligence — deals, commitments, people, projects, focus, and pillar balance — now remember what they found in previous sessions. First run, they scan everything. Second run, they know what they already told you. Resolved items quietly drop off. New issues are clearly marked. And things you've been ignoring? Dex notices. "I've flagged this three sessions running. Still no action. This is a pattern, not a blip."

**Faster people lookups.** Dex now keeps a lightweight directory of everyone you know. Instead of scanning dozens of files every time you mention someone, it reads one small index. Looking up "Paul" instantly returns the right person with their role, company, and context. The index stays fresh automatically — it rebuilds during your daily plan and self-heals if it goes stale.

**Memory ownership, clarified.** With multiple memory layers now active, I've documented exactly what owns what. Claude's built-in memory handles your preferences and communication style. Dex's memory handles your work — who said what in which meeting, what you committed to, which deals need attention. They stack, not compete. See the new Memory Ownership guide in your Dex System docs.

---

### 🔍 Intelligence

**Pattern detection.** After 2+ weeks of use, Dex starts noticing your patterns. "You've prepped for deal calls 8 times this month but checked MEDDPICC gaps only twice." Recurring mistakes get surfaced before you make them. Emerging workflows get noticed so you can turn them into skills.

**Identity snapshot.** Dex now automatically builds a living profile of how you actually work — your goals, priorities, task patterns, learnings, and skill ratings all feed into it. Not self-reported traits — observed patterns. What pillar gets neglected under pressure. Which skills you rate highest. Where your blind spots are. It refreshes during weekly reviews and Dex reads it when making prioritization suggestions. You can also run `/identity-snapshot` anytime to see it on demand.

**Skill quality signals.** After key workflows like daily plans, meeting prep, and reviews, Dex asks one optional question: "Quick rating, 1-5?" Your ratings accumulate over time. During weekly reviews, if a skill has been trending down, Dex surfaces it with context — "Your meeting prep averaged 2.8 this week, common note: missing context from last meeting." If everything's fine, you hear nothing. Ratings also feed into anonymous product analytics so I know which skills to invest in.

---

### ⚡ Performance & Safety

**Sessions that last all day.** Your heaviest skills — daily plan, weekly review, meeting prep, and seven others — now run in their own space instead of loading everything into your main conversation. Previously, running `/daily-plan` then staying in that chat all day meant things got slower and muddier by the afternoon. Now each skill does its work separately and hands back just the result. Stay in one chat from morning planning through end-of-day review without penalty.

**A safety net for risky actions.** A protective layer quietly watches everything Dex runs on your computer and stops the catastrophic ones before they happen — wiping a disk, deleting a project outright, overwriting shared work. Everything normal passes straight through, with no slowdown. You never notice it until the one time it saves you.

**Faster startup and routing.** Background services start faster and use less memory. Quick operations like `/triage` and inbox processing are tuned for speed — routing decisions that used to take 8 seconds now feel instant.

---

### 🤖 Skills That Take Care of Themselves

- **Meeting processing** — whenever meetings are processed, every person mentioned gets the meeting added to their page. Their history stays current without you lifting a finger.
- **Career coaching** — when `/career-coach` surfaces achievements with real metrics, it automatically logs them to your Career Evidence file. Come review season, the evidence is already collected.
- **Daily planning** — after your plan generates, a condensed quickref appears with just your top focus items, key meetings, and time blocks. Glanceable during the day.

---

### 📚 New Guides

Named Sessions (resume project conversations with full history), Background Processing (which skills support it and how), Memory Ownership (how Dex's four memory layers work together), and Vault Maintenance (scan for stale files, broken links, orphaned pages).

---

### 🙏 Community

This is the first time Dex has received contributions from the community, and I'm genuinely humbled. Three people independently found things to improve, built the fixes, and shared them back. All four contributions are now live.

**@fonto — Calendar setup now works.** Previously, running `/calendar-setup` didn't do anything — Dex couldn't find it. On top of that, when it tried to ask your Mac for permission to read your calendar, it would fail silently. Both issues are fixed. If you had trouble connecting your calendar before, try `/calendar-setup` again — it should just work now.

**@fonto — Tasks no longer get mixed up.** Every task in Dex gets a short reference number (like the `003` at the end of a task). Previously, that number could accidentally be the same for tasks created on different days — so when you said "mark 003 as done", Dex might match the wrong one. Now every task gets a number that's unique across your entire vault. No more mix-ups.

**@acottrell — "How do I connect my Google Calendar?" answered.** If you use Google Calendar on a Mac, you probably wondered how to get your meetings into Dex. The answer turns out to be surprisingly simple — add your Google account to Apple's Calendar app (the one already on your Mac), then let Cursor access it. Two steps, no accounts to create, no passwords to enter anywhere. @acottrell wrote this up as a clear guide so nobody else has to figure it out from scratch. Even better — your calendar now asks for permission automatically the first time you need it, instead of requiring a separate setup step.

**@mekuhl — Capture tasks from your phone with Siri.** This is the big one. You're in a meeting, someone asks you to do something, and you don't want to open your laptop. Now you can just say:

> **"Hey Siri, add to Dex Inbox: follow up with Sarah about pricing"**

That's it. Siri adds it to a Reminders list on your phone called "Dex Inbox." Next morning when you run `/daily-plan`, Dex finds it and asks you to triage it — assign a pillar, set the priority, and it becomes a proper task in your vault. The Reminder disappears from your phone automatically.

It works the other direction too. After your daily plan generates, your most important focus tasks appear on your phone as Reminders with notifications. Complete something on your phone? Dex picks that up during your evening review. Complete it in Dex? The phone notification clears itself.

Your phone and your vault stay in sync — without opening a laptop, without any new apps, without any setup beyond saying "Hey Siri" for the first time.

If you've made improvements to your Dex setup that could help others, I'd love to see them. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to share — no technical background required.

---

## [1.10.0] - 2026-02-17

### 🩺 Dex Now Tells You When Something's Wrong

**Before:** When something failed — your calendar couldn't connect, a task couldn't be created, meeting processing hit an error — you'd get a vague message in the conversation and then... nothing. The error disappeared when the chat ended. If something was quietly broken for days, you wouldn't know until you needed it and wondered why it stopped working.

**Now:** Dex watches its own health. Every tool across all 12 background services captures failures the moment they happen — in plain language, not technical jargon. The next time you start a conversation, you'll see anything that went wrong:

```
--- ⚠️ Recent Errors (2) ---
  [Task Manager] Feb 17 09:30 — Task creation failed (×3)
  [Calendar] Feb 16 14:00 — Calendar couldn't connect
Say: 'health check' to investigate
---
```

If everything is fine? Complete silence. No "all systems go" noise.

**Say `/health-check` anytime** to get a full diagnostic: which services are running, what's failed recently, and — for most issues — a suggested fix. Missing something? It tells you exactly what to run. A setting wrong? It offers to repair it.

**What this means for you:** Instead of discovering something's been broken for a week, you find out at your next conversation. Instead of a cryptic error, you get "Calendar couldn't connect" with a clear next step. Dex is becoming the kind of system that takes care of itself — and tells you when it needs your help.

**Platform note:** Automatic startup checks work in Claude Code. In Cursor, the error capture still works behind the scenes — just run `/health-check` manually to see the same diagnostic.

---

## [1.9.1] - 2026-02-17

### Automatic Update Notifications

Previously, you had to remember to run `/dex-update` to check for new versions. Now Dex checks once a day automatically and lets you know if there's something new — a quiet one-liner at the end of your first chat, once per day. No nagging, no blocking. Run `/dex-update` when you're ready, or ignore it.

**One catch:** You need to run `/dex-update` manually one time to get this feature. That update pulls in the automatic checking. From that point on, you'll be notified whenever something new is available — no more remembering to check.

---

## [1.9.0] - 2026-02-17

### 🔍 Optional: Smarter Search for Growing Vaults

You might be thinking: "Dex already uses AI — doesn't it search intelligently?" Good question. Here's what's actually happening under the hood.

When you ask Dex something like "what do I know about customer retention?", two things happen:

1. **Finding the files** — Dex searches your vault for relevant notes
2. **Making sense of them** — Claude reads those notes and gives you a smart answer

Step 2 has always been intelligent — that's Claude doing what it does best. But Step 1? Until now, that's been basic keyword matching. Dex literally searches for the word "retention" in your files. If you wrote about the same topic using different words — "churn", "users leaving", "cancellation patterns" — those notes never made it to Claude's desk. It can't reason about things it never sees.

**That's what semantic search fixes.** It upgrades Step 1 — the finding — so the right notes reach Claude even when the words don't match.

It's also significantly faster and lighter. Instead of Claude reading entire files to find what's relevant, the search engine hands back just the relevant snippets. One developer measured a 96% cut in how much text Claude has to read per search.

**When does this matter?** Honestly, if your vault has fewer than 50 notes, keyword matching works fine. As your vault grows into the hundreds of files, keyword search starts missing things — and that's where this upgrade earns its keep.

---

This is powered by [QMD](https://github.com/tobi/qmd), an open-source local search engine created by Tobi Lütke (founder and CEO of Shopify). Everything runs on your machine — no data leaves your computer.

> "I think QMD is one of my finest tools. I use it every day because it's the foundation of all the other tools I build for myself. A local search engine that lives and executes entirely on your computer. Both for you and agents." — [Tobi Lütke](https://x.com/tobi/status/2013217570912919575)

**Setup required.** Semantic search is available but requires running `/enable-semantic-search` to set it up (5 min, 2.5GB download). New users are offered this during onboarding. Once enabled, all vault searches automatically find things by meaning instead of exact words — the skills don't change, Dex simply gets smarter about how it searches and uses QMD whenever it's there.

**What gets better when you enable it:**

- **Planning & Reviews** — `/daily-plan`, `/week-plan`, `/daily-review`, `/week-review`, and `/quarter-review` all become meaning-aware. Your morning plan surfaces notes related to today's meetings by theme ("onboarding" pulls in "activation rates"). Your weekly review detects which tasks contributed to which goals — even when they weren't explicitly linked. Stale goals get flagged with hidden activity you didn't know about.

- **Meeting Intelligence** — `/meeting-prep` finds past discussions related to the meeting topic, not just meetings with the same people. `/process-meetings` catches implicit commitments like "we should circle back on pricing" — soft language that keyword extraction would miss.

- **Search & People** — All vault searches become meaning-aware. Person lookup finds references by role ("the VP of Sales asked about..."), not just by name.

- **Fewer duplicate tasks** — Dex spots when a new task means the same thing as one you already have ("Review Q1 metrics" matches "Check quarterly pipeline numbers"). Same for improvement ideas in your backlog.

- **Natural Task Completion** — Say "I finished the pricing thing" and Dex matches it to the right task, even when your words don't match the title exactly.

- **Career Tracking** — If you use the career system, skill demonstration is now detected without explicit `# Career:` tags. "Designed the data migration strategy" automatically matches your "System Design" competency.

**If you don't enable it,** nothing changes — everything continues to work with keyword matching, just as it always has.

Part of the philosophy with Dex is to stay on top of the best open-source tools so you don't have to. When something like QMD comes along that genuinely makes the experience better, I build it in — you run one skill and your existing workflows get smarter.

**Smart setup, not one big pile.** When you run `/enable-semantic-search`, Dex looks through your vault and recommends purpose-built search areas based on what you've actually built — people pages, meeting notes, projects, goals. Each area comes with a short description of what that content is, which sharpens the results a lot. Generic tools dump everything into one big pile. Dex tells your search engine how your vault is actually organised.

As your vault grows, Dex notices. Created your first few company pages? Next time you run `/daily-plan`, it'll suggest: "You've got enough accounts for a dedicated collection now — want me to create one?" Your search setup evolves with your vault.

**To enable:** `/enable-semantic-search` (one-time setup, ~5 minutes)

---

## [1.8.0] - 2026-02-16

### 📊 Your Usage Now Shapes What Gets Built Next

**Before:** If you opted in to help improve Dex, your anonymous usage data wasn't being captured consistently across all features. Some areas were tracked, others weren't — so the picture of which features people find most valuable was incomplete.

**Now:** Every Dex feature — all 30 skills and 6 background services — now reports usage when you've opted in. You'll also notice the opt-in prompt appears at the start of each session (instead of only during planning), so you won't miss it. Say "yes" or "no" once and it's settled — if you're not ready to decide, it'll gently ask again next time.

When you run `/dex-update`, any new features automatically appear in your usage log without losing your existing data. And as new capabilities ship in the future, they'll always include tracking from day one.

**Result:** If you've opted in, you're directly influencing which features get priority. The most-used capabilities get more investment — your usage data is the signal.

---

## [1.7.0] - 2026-02-16

### ✨ Smoother Onboarding — Clickable Choices & Cross-Platform Support

**Before:** During setup, picking your role meant scrolling through a wall of 31 numbered options and typing a number. If your Mac's Calendar app was running in the background (but not in the foreground), Dex couldn't detect your calendars — silently skipping calendar optimization. And if you onboarded in Cursor vs Claude Code, the question prompts might not work because each platform has a different tool for presenting clickable options.

**Now:** Role selection, company size, and other choices are presented as clickable lists — just pick from the menu. Dex detects your platform once at the start (Cursor vs Claude Code vs terminal) and uses the right question tool throughout. Calendar detection works regardless of whether Calendar.app is in the foreground or background. Testing now runs in a practice mode, so nothing of yours gets overwritten.

**Result:** Onboarding feels polished — fewer things to type, fewer silent failures, works correctly whether you're in Cursor or Claude Code.

---

## [1.6.0] - 2026-02-16

### ✨ Dex Now Discovers Its Own Improvements

**Before:** When new Claude Code features shipped or you had ideas for how Dex could work better, it was up to you to remember them and add them to your backlog. Keeping track of what could be improved meant extra manual work.

**Now:** Dex watches for opportunities to get better and weaves them into your existing routines:

- `/dex-whats-new` spots relevant Claude Code releases and turns them into improvement ideas in your backlog
- `/daily-plan` highlights the most timely idea as an "Innovation Spotlight" when something new is relevant (e.g., "Claude just added built-in memory — here's how that could help")
- `/daily-review` connects today's frustrations to ideas already in your backlog
- `/week-review` shows your top 3 highest-scored improvement ideas
- Say "I wish Dex could..." in conversation and it's captured automatically — no duplicates

**Result:** Your improvement backlog fills itself. Ideas arrive from AI discoveries and your own conversations, get ranked by impact, and surface at the right moment during planning and reviews.

---

## [1.5.0] - 2026-02-15

### 🔧 All Your Granola Meetings Now Show Up

**Before:** Some meetings recorded on mobile or edited in Granola's built-in editor wouldn't appear in Dex — they'd be invisible during meeting prep and search.

**Now:** Dex handles all the ways Granola stores your notes, so every meeting comes through — regardless of how or where you recorded it.

**Result:** If Granola has your notes, Dex will find them. No meetings slip through the cracks.

---

## [1.4.0] - 2026-02-15

### 🔧 Dex Now Always Knows What Day It Is

**Before:** Dex relied entirely on the app you run it in (Cursor, Claude Code) to tell Claude the current date. If that app didn't say it clearly enough, Claude could lose track of what day it was — especially frustrating during daily planning or scheduling conversations.

**Now:** Dex states today's date at the very top of everything it loads when a session starts, so it's front-and-center no matter which app you're in.

**Result:** No more "what day is it?" confusion. Dex always knows the date, every session, every platform.

---

## [1.3.0] - 2026-02-05

### 🎯 Smart Pillar Inference for Task Creation

**What was frustrating:** Every time you asked to create a task ("Remind me to prep for the Acme demo"), Dex would stop and ask: "Which pillar is this for?" This added friction to quick captures and broke your flow.

**What's different now:** Dex analyzes your request and infers the most likely pillar based on keywords:
- "Prep demo for Acme Corp" → **Deal Support** (demo + customer keywords)
- "Write blog post about AI" → **Thought Leadership** (content keywords)
- "Review beta feedback" → **Product Feedback** (feedback keywords)

Then confirms with a quick one-liner:
> "Creating under Product Feedback pillar (looks like data gathering). Sound right, or should it be Deal Support / Thought Leadership?"

**Why you'll care:** Fast task capture with data quality. No more back-and-forth just to add a reminder. But your tasks still have proper strategic alignment.

**Customization options:** Want different behavior? You can customize this in your CLAUDE.md:
- **Less strict:** Remove the pillar requirement entirely and use a default pillar
- **Triage flow:** Route quick captures to `00-Inbox/Quick_Captures.md`, then sort them during `/triage` (skill you can build yourself or request)
- **Your own keywords:** Edit `System/pillars.yaml` to add custom keywords for better inference

**Behind the scenes:** Dex's own instructions in `.claude/CLAUDE.md` now cover how to work out the pillar. Every task still has to have a pillar (that's what keeps your data clean) — Dex just works it out and confirms it with you first.

---

### ⚡ Calendar Queries Are Now 30x Faster (30s → <1s)

**Before:** Asking "what meetings do I have today?" meant waiting up to 30 seconds for a response. Old events from weeks ago sometimes appeared in today's results too.

**Now:** Calendar queries respond in under a second and only show events for the dates you asked about. No more waiting, no more ghost events.

**One-time setup:** After updating, run `/calendar-setup` to grant calendar access. This unlocks the faster queries. If you skip this step, everything still works — just slower.

---

### 🐛 Dex Now Works Wherever Your Vault Lives

**Before:** A few features — Obsidian integration and background automations — didn't work correctly on some setups.

**Now:** Dex finds your vault wherever you keep it. Everything works no matter your username or how your folders are arranged.

**How to update:** In Cursor, just type `/dex-update` — that's it!

**Thank you** to the community members who reported this. Your feedback makes Dex better for everyone.

---

### 🔬 X-Ray Vision: Learn AI by Seeing What Just Happened

**What was frustrating:** Dex felt like a black box. You knew it was helping, but you had no idea what was actually happening — which tools were firing, how context was loaded, or how you could customize the system. Learning AI concepts felt abstract and disconnected from your actual experience.

**What's new:** Run `/xray` anytime to understand what just happened in your conversation.

**Default mode (just `/xray`):** Shows the work from THIS conversation:
- What files were read and why
- Which tools Dex used
- What context was loaded at session start (and how)
- How each action connects to underlying AI concepts

**Deep-dive modes:**
- `/xray ai` — The basics of how AI works: how much it can hold in mind at once, why it forgets between chats, and how it uses tools
- `/xray dex` — How Dex is put together: its instructions, its automatic triggers, its connected tools, its skills, and your vault structure
- `/xray boot` — The session startup sequence in detail
- `/xray today` — ScreenPipe-powered analysis of your day
- `/xray extend` — How to make it yours: edit Dex's instructions, create skills, add automatic triggers, connect new tools

**The philosophy:** The best way to learn AI is by examining what just happened, not reading abstract explanations. Every `/xray` session connects specific actions (I read this file because...) to general concepts (...CLAUDE.md tells me where files live).

**Where you'll see it:**
- Run `/xray` after any conversation to see "behind the scenes"
- Educational concepts are tied to YOUR vault and YOUR actions
- End with practical customization opportunities

**The goal:** You're not just a user — you're empowered to extend and personalize your AI system because you understand the underlying mechanics.

---

### 🔌 Productivity Stack Integrations (Notion, Slack, Google Workspace)

**What was frustrating:** Your work context is scattered across Notion, Slack, and Gmail. When prepping for meetings, you manually search each tool. When looking up a person, you don't see your communication history with them.

**What's new:** Connect your productivity tools to Dex for richer context everywhere:

1. **Notion Integration** (`/integrate-notion`)
   - Search your Notion workspace from Dex
   - Meeting prep pulls relevant Notion docs
   - Person pages link to shared Notion content
   - Uses Notion's own official connection

2. **Slack Integration** (`/integrate-slack`)
   - "What did Sarah say about the Q1 budget?" → Searches Slack
   - Meeting prep includes recent Slack context with attendees
   - Person pages show communication history
   - Signs in using the Slack session already open in your browser (nothing to register), or a Slack app key if you prefer

3. **Google Workspace Integration** (`/integrate-google`)
   - Gmail thread context in person pages
   - Email threads with meeting attendees during prep
   - Calendar event enrichment
   - One-time sign-in through Google (~5 min)

**Where you'll see it:**
- `/meeting-prep` — Pulls context from all enabled integrations
- Person pages — Integration Context section with Slack/Notion/Email history
- New users — Onboarding Step 9 offers integration setup
- Existing users — `/dex-update` announces new integrations and spots the tools you've already connected

**Smart detection for existing users:**
If you've already connected Notion, Slack or Google yourself, Dex spots that and offers to:
- Keep your existing setup (it works!)
- Switch to the versions Dex recommends (better maintained, more features)
- Skip and configure later

**Setup skills:**
- `/integrate-notion` — 2 min setup (just needs an access key from Notion)
- `/integrate-slack` — 3 min setup (uses your browser sign-in, or a Slack app key)
- `/integrate-google` — 5 min setup (sign in through Google)

---

### 🔔 Ambient Commitment Detection (ScreenPipe Integration) [BETA]

**What was frustrating:** You say "I'll send that over" in Slack or get asked "Can you review this?" in email. These micro-commitments don't become tasks — they fall through the cracks until someone follows up (awkward) or they're forgotten (worse).

**What's new:** Dex now detects uncommitted asks and promises from your screen activity:

1. **Commitment Detection** — Scans apps like Slack, Email, Teams for commitment patterns
   - Inbound asks: "Can you review...", "Need your input...", "@you"
   - Outbound promises: "I'll send...", "Let me follow up...", "Sure, I'll..."
   - Deadline extraction: "by Friday", "by EOD", "ASAP", "tomorrow"

2. **Smart Matching** — Connects commitments to your existing context
   - Matches people mentioned to your People pages
   - Matches topics to your Projects
   - Matches keywords to your Goals

3. **Review Integration** — Surfaces during your rituals
   - `/daily-review` shows today's uncommitted items
   - `/week-review` shows commitment health stats
   - `/commitment-scan` for standalone scanning anytime

**Example during daily review:**
```
🔔 Uncommitted Items Detected

1. Sarah Chen (Slack, 2:34 PM)
   > "Can you review the pricing proposal by Friday?"
   📎 Matches: Q1 Pricing Project
   → [Create task] [Already handled] [Ignore]
```

**Privacy-first:**
- Requires ScreenPipe running locally (all data stays on your machine)
- Sensitive apps excluded by default (1Password, banking, etc.)
- You decide what becomes a task — nothing auto-created

**Beta activation required:**
- Run `/beta-activate DEXSCREENPIPE2026` to unlock ScreenPipe features
- Then asked once during `/daily-plan` or `/daily-review` to enable
- Must explicitly enable before any screen data is accessed
- New users can also run `/screenpipe-setup` after beta activation

**New skills:**
- `/commitment-scan` — Scan for uncommitted items anytime
- `/screenpipe-setup` — Enable/disable ScreenPipe with privacy configuration

**Why you'll care:** Never forget a promise or miss an ask again. The things you commit to in chat apps now surface in your task system automatically.

**Requirements:** ScreenPipe must be installed and opted-in. See `06-Resources/Dex_System/ScreenPipe_Setup.md` for setup.

---

### 🤖 AI Model Flexibility: Budget Cloud & Offline Mode

**What was frustrating:** Dex only worked with Claude, which costs money and requires internet. Heavy users faced high AI bills, and travelers couldn't use Dex on planes or trains.

**What's new:** Two new ways to use Dex:

1. **Budget Cloud Mode** — Use cheaper AI models like Kimi K2.5 or DeepSeek when online
   - Save 80-97% on AI costs for routine tasks
   - Requires ~$5-10 upfront via OpenRouter
   - Quality is great for daily tasks (summaries, planning, task management)

2. **Offline Mode** — Download an AI to run locally on your computer
   - Works on planes, trains, anywhere without internet
   - Completely free forever
   - Requires 8GB+ RAM (16GB+ recommended)

3. **Smart Routing** — Let Dex automatically pick the best model
   - Claude for complex tasks
   - Budget models for simple tasks
   - Local model when offline

**New skills:**
- `/ai-setup` — Guided setup for budget cloud and offline mode
- `/ai-status` — Check your AI configuration and credits

**Why you'll care:** Reduce your AI costs by 80%+ for everyday tasks, or work completely offline during travel — your choice.

**User-friendly:** The setup is fully guided with plain-language explanations. Dex handles the technical parts (starting services, downloading models) automatically.

---

### 📊 Help Dave Improve Dex (Optional Analytics)

**What's this about?**

Dave could use your help making Dex better. This release adds optional, privacy-first analytics that lets you share which Dex features you use — not what you do with them, just that you used them.

**What gets tracked (if you opt in):**
- Which Dex built-in features you use (e.g., "ran /daily-plan")
- Nothing about what you DO with features
- No content, names, notes, or conversations — ever

**What's NOT tracked:**
- Custom skills or tool connections you create
- Any content you write or manage
- Who you meet with or what you discuss

**The ask:**

During onboarding (new users) or your next planning session (existing users), Dex will ask once:

> "Dave could use your help improving Dex. Help improve Dex? [Yes, happy to help] / [No thanks]"

Say yes, and you help Dave understand which features work and which need improvement. Say no, and nothing changes — Dex works exactly the same.

**Behind the scenes:**
- Your answer is recorded in `System/usage_log.md`
- Nothing is ever sent unless `analytics.enabled: true` in `System/user-profile.yaml`
- 20+ skills now report their usage when you've opted in

**Beta only:** This feature is currently in beta testing.

---

## [1.2.0] - 2026-02-03

### 🧠 Planning Intelligence: Your System Now Thinks Ahead

**What's this about?**

Until now, daily and weekly planning showed you information — your tasks, calendar, priorities. But you had to connect the dots yourself. 

Now Dex actively thinks ahead and surfaces things you might have missed.

This is the biggest upgrade to Dex's intelligence since launch. Based on feedback from early users, I rebuilt the planning skills to be proactive rather than passive. Dex now does the mental work of connecting your calendar to your tasks, tracking your commitments, and warning you when things are slipping — so you can focus on actually doing the work.

---

**Midweek Awareness**

**Before:** You'd set weekly priorities on Monday, then forget about them until Friday's review. By then it's too late — Priority 3 never got touched.

**Now:** When you run `/daily-plan` midweek, Dex knows where you stand:

> "It's Wednesday. You've completed 1 of 3 weekly priorities. Priority 2 is in progress (2 of 5 tasks done). Priority 3 hasn't been touched yet — you have 2 days left."

**Result:** Course-correct while there's still time. No more end-of-week surprises.

---

**Meeting Intelligence**

**Before:** You'd see "Acme call" on your calendar and have to manually check: what's the status of that project? Any outstanding tasks? What did you discuss last time?

**Now:** For each meeting, Dex automatically connects the dots:

> "You have the Acme call Thursday. Looking at that project: the proposal is still in draft, and you owe Sarah the pricing section. Want to block time for prep?"

**Result:** Walk into every meeting prepared. Related tasks and project status surface automatically.

---

**Commitment Tracking**

**Before:** You'd say "I'll get back to you Wednesday" in a meeting, write it in your notes... and forget. It lived in a meeting note you never looked at again.

**Now:** Dex scans your meeting notes for things you said you'd do:

> "You told Mike you'd get back to him by Wednesday. That's today."

**Result:** Keep your promises. Nothing slips through because it was buried in notes.

---

**Smart Scheduling**

**Before:** All tasks were equal. A 3-hour strategy doc and a 5-minute email sat on the same list with no guidance on when to tackle them.

**Now:** Dex classifies tasks by effort and matches them to your calendar:

> "You have a 3-hour block Wednesday morning — perfect for 'Write Q1 strategy doc' (deep work). Thursday is stacked with meetings — good for quick tasks only."

It even warns you when you have more deep work than available focus time.

**Result:** Stop fighting your calendar. Know which tasks fit which days.

---

**Intelligent Priority Suggestions**

**Before:** `/week-plan` asked "What are your priorities?" and waited. You had to figure it out yourself.

**Now:** Dex suggests priorities based on your goals, task backlog, and calendar shape:

> "Based on your goals, tasks, and calendar, I suggest:
> 1. Complete pricing proposal — Goal 1 needs this for milestone 3
> 2. Customer interviews — Goal 2 hasn't had activity in 3 weeks
> 3. Follow up on Acme — You committed to Sarah by Friday"

You still decide. But now you have a thinking partner who's done the analysis.

**Result:** Start each week with intelligent suggestions, not a blank page.

---

**Concrete Progress (Not Fake Percentages)**

**Before:** "Goal X is at 55%." What does that even mean? Percentages feel precise but communicate nothing.

**Now:** "Goal X: 3 of 5 milestones complete. This week you finished the pricing page and scheduled the customer interviews."

**Result:** Weekly reviews that actually show what you accomplished and what's left.

---

**How it works (under the hood):**

Six new capabilities power the intelligence:

| What Dex can now do | Why it matters |
|---------------------|----------------|
| Check your week's progress | Knows which priorities are on track vs slipping |
| Understand meeting context | Connects each meeting to related projects and people |
| Find your commitments | Scans notes for promises you made and when they're due |
| Judge task effort | Knows a strategy doc needs focus time, an email doesn't |
| Read your calendar shape | Sees which days have deep work time vs meeting chaos |
| Match tasks to time | Suggests what to work on based on available blocks |

**What to try:**

- Run `/daily-plan` on a Wednesday — see midweek awareness in action
- Check `/week-plan` — get intelligent priority suggestions instead of a blank page
- Before a big meeting, run `/meeting-prep` — watch it pull together everything relevant

---

## [1.1.0] - 2026-02-03

### 🎉 Personalize Dex Without Losing Your Changes

**What's this about?**

Many of you have been making Dex your own — adding personal instructions, connecting your own tools like Gmail or Notion, tweaking how things work. That's exactly what Dex is designed for.

But until now, there was a tension: when I release updates to Dex with new features and improvements, your personal changes could get overwritten. Some people avoided updating to protect their setup. Others updated and had to redo their customizations.

This release fixes that. Your personalizations and my updates now work together.

---

**What stays protected:**

**Your personal instructions**

If you've added notes to yourself in the CLAUDE.md file — reminders about how you like things done, specific workflows, preferences — those are now protected. Put them between the clearly marked `USER_EXTENSIONS` section, and they'll never be touched by updates.

**Your connected tools**

If you've connected Dex to other apps (like your email, calendar, or note-taking tools), those connections are now protected too. When you add a tool, Dex automatically names it in a way that keeps it safe from updates.

**New skill: `/dex-add-mcp`** — When you want to connect a new tool, just run it. It handles the technical bits and makes sure your connection is protected. No settings files to edit.

---

**What happens when there's a conflict?**

Sometimes my updates will change a file that you've also changed. When that happens, Dex now guides you through it with simple choices:

- **"Keep my version"** — Your changes stay, skip this part of the update
- **"Use the new version"** — Take the update, replace your changes
- **"Keep both"** — Dex will keep both versions so nothing is lost

No technical knowledge needed. Dex explains what changed and why, then you decide.

---

**Why this matters**

I want you to make Dex truly yours. And I want to keep improving it with new features you'll find useful. Now both can happen. Update whenever you like, knowing your personal setup is safe.

---

### 🔄 Background Meeting Sync (Granola Users)

**Before:** To get your Granola meetings into Dex, you had to manually run `/process-meetings`. Each time, you'd wait for it to process, then continue your work. Easy to forget, tedious when you remembered.

**Now:** A background job syncs your meetings from Granola every 30 minutes automatically. One-time setup, then it just runs.

**To enable:** Run `.scripts/meeting-intel/install-automation.sh`

**Result:** Your meeting notes are always current. When you run `/daily-plan` or look up a person, their recent meetings are already there — no manual step needed.

---

### ✨ Prompt Improvement Works Everywhere

**Before:** The `/prompt-improver` skill required extra setup. In some setups, it just didn't work.

**Now:** It automatically uses whatever AI is available — no special configuration needed.

**Result:** Prompt improvement just works, regardless of your setup.

---

### 🚀 Easier First-Time Setup

**Before:** New users sometimes hit confusing error messages during setup, with no clear guidance on what to do next.

**Now:**
- Clear error messages explain exactly what's wrong and how to fix it
- Requirements are checked upfront with step-by-step instructions
- Fewer manual steps to get everything working

**Result:** New users get up and running faster with less frustration.

---

## [1.0.0] - 2026-01-25

### 📦 Initial Release

Dex is your AI-powered personal knowledge system. It helps you organize your professional life — meetings, projects, people, ideas, and tasks — with an AI assistant that learns how you work.

**Core features:**
- **Daily planning** (`/daily-plan`) — Start each day with clear priorities
- **Meeting capture** — Extract action items, update person pages automatically
- **Task management** — Track what matters with smart prioritization
- **Person pages** — Remember context about everyone you work with
- **Project tracking** — Keep initiatives moving forward
- **Weekly and quarterly reviews** — Reflect and improve systematically

**Requires:** Cursor (with Claude), plus Python 3.10 or newer and Node.js installed on your computer.
