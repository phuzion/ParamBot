# Operating ParamBot

Notes for ParamBot's operators: how the bot runs on Toolforge, and the
commands for looking after it. For what the bot does and how its rules work,
see the [README](../README.md) and
[User:ParamBot/Documentation](https://en.wikipedia.org/wiki/User:ParamBot/Documentation).

ParamBot runs as the Toolforge tool `parambot`. In the commands below, `<you>`
is your Toolforge shell name.

## The bot's pages

| Page | What it's for |
|---|---|
| [User:ParamBot/Run](https://en.wikipedia.org/wiki/User:ParamBot/Run) | The off switch: `yes` to run, `report` to update only the report, anything else to stop. |
| [User:ParamBot/Report](https://en.wikipedia.org/wiki/User:ParamBot/Report) | What the last run found: pages needing review, pages it skipped, and problems with the rules. |
| [User:ParamBot/ReportHistory](https://en.wikipedia.org/wiki/User:ParamBot/ReportHistory) | A line for every live or report-only run, newest first: when it ran, what it did, and how it ended, including runs aborted by the Run page. |
| [User:ParamBot/Rules](https://en.wikipedia.org/wiki/User:ParamBot/Rules) | The approved rules pages, with the revision of each to use. Template-editor protected. |
| [Special:Contributions/ParamBot](https://en.wikipedia.org/wiki/Special:Contributions/ParamBot) | Its edits. |
| [The BRFA](https://en.wikipedia.org/wiki/Wikipedia:Bots/Requests_for_approval/ParamBot) | The approval request. |

## How it runs

The bot runs as a scheduled job on
[Toolforge](https://wikitech.wikimedia.org/wiki/Help:Toolforge), with these
files in the tool's home directory:

| Path | What it is |
|---|---|
| `~/parambot` | A git checkout of [phuzion/ParamBot](https://github.com/phuzion/ParamBot). The job runs the code straight from here. |
| `~/parambot/venv` | The Python 3.13 virtual environment, with Pywikibot and mwparserfromhell. |
| `~/parambot/user-config.py`, `~/parambot/user-password.py` | Pywikibot's settings, and the bot password. |
| `~/parambot/parambot.toml` | The bot's settings (see [Settings](../README.md#settings)). Optional: without it, everything has its default. |
| `~/parambot/out/` | Files the runs write: the edits a run would have made (`edits-*.diff`), and any report it couldn't save (`report-*.mediawiki`). |
| `~/parambot.out`, `~/parambot.err` | The job's output. `.err` has the log, `.out` the one-line summary of each run. Each run adds to the end of them. |

`user-config.py`, `user-password.py` and `parambot.toml` are git-ignored, so
`git pull` never touches them. Don't edit the files git tracks here, such as
`deploy/jobs.yaml`: change them in the repository and pull, or the next pull
will fail with a conflict.

The job is called `parambot`, and is defined in
[`deploy/jobs.yaml`](../deploy/jobs.yaml):

- **When:** every six hours, at 01:23, 07:23, 13:23 and 19:23 UTC.
  `toolforge jobs show parambot` shows when it last ran.
- **What:** `python -m parambot run --live --max-hours 5`: the bot was
  approved on 17 October 2026, so it edits. For a trial of a new task, see
  [A BRFA trial](#a-brfa-trial); to have it only report, use
  `--report-only` instead.
- **Image:** `python3.13`. It must match the Python the venv was built with.
- **Email:** Toolforge emails the tool's maintainers when a run fails.

Each run:

1. logs which commit of the bot it is, such as `INFO ParamBot 3457b05`, and
   where its settings came from;
2. checks User:ParamBot/Run, logs in, and checks the bot's pages. The log
   says whether it reused the saved login or used the bot password (see
   [Change the bot password](#change-the-bot-password));
3. reads the approved rules, checks them against the templates, and polls
   the templates' unknown-parameter categories;
4. fixes the pages it finds, or, reporting only, works out the fixes and
   writes them to `out/`;
5. saves User:ParamBot/Report, every run. Its "Last run" line says when the
   run started and ended and how long it took, and its last line names the
   commit, such as `<!-- ParamBot 3457b05 -->`. So the report's history is a
   log of the runs;
6. adds a line to the top of User:ParamBot/ReportHistory, however the run
   ended: finished, finished early (and why), stopped by an error, or aborted
   because someone changed User:ParamBot/Run (with when, and by whom).

A run stops starting new work after 5 hours (the job's `--max-hours 5`), so
it can't still be going when the next one starts, 6 hours later. If you change
the schedule, change that too: `tests/test_deploy.py` checks that they agree.
The job's `--max-hours` overrides `max_hours` in `parambot.toml`.

How a run ends:

| Exit code | Meaning |
|---|---|
| 0 | The run finished. |
| 1 | An error stopped it. The report is still written. |
| 2 | It refused to start, or was switched off: for example, the Run page says no, or the settings file has a mistake. |

Anything but 0 gets a failure email. So while the Run page says `no`, expect
four emails a day, one per run.

## Getting in

```bash
ssh <you>@login.toolforge.org
become parambot
cd ~/parambot
```

The commands below assume you're in `~/parambot`.

## Everyday commands

### Did it run, and what happened?

```bash
toolforge jobs show parambot     # the schedule, when it last ran, and how it ended
tail -n 40 ~/parambot.err        # the log of the latest run
tail -n 3 ~/parambot.out         # one line per run: "Last run: ... 3 edits. Rules: ..."
```

Or look at User:ParamBot/ReportHistory, a line per run, and
User:ParamBot/Report.

### What would it have edited?

Each report-only run writes the edits it would have made to a diff:

```bash
ls -t out/ | head
less "$(ls -t out/edits-*.diff | head -n 1)"
```

There's one diff per run, so they pile up. To delete the ones over a month
old:

```bash
find out -name 'edits-*.diff' -mtime +30 -delete
```

### Run it now

```bash
toolforge jobs list                # check it isn't running already
toolforge jobs restart parambot    # start the scheduled job straight away
```

### Update the code

```bash
git pull
git log -1 --oneline
```

That's all: the next run uses the new code. If `pyproject.toml`'s
dependencies changed, also [rebuild the venv](#rebuild-the-venv). If the
command, image or schedule in `deploy/jobs.yaml` changed, reload it with
`toolforge jobs load deploy/jobs.yaml`.

When there's new code to deploy, User:ParamBot/Report says so at the top, and
so does the log. Each run asks GitHub which commit the checked-out branch is
at, and compares it with the one it's running. It never pulls: that's up to
you. Any difference counts, so the notice also shows after you go back to an
older commit on purpose, or commit here without pushing. If the check fails,
the run carries on, and only the log says so (`Could not check for new code`).
The check needs the `origin` remote to be an `https://` URL.

### Check the bot's pages and the rules

This reads the wiki and saves nothing. Run it after changing
`parambot.toml`, `user-config.py` or the rules:

```bash
toolforge jobs run parambot-check --image python3.13 --wait \
  --command 'cd $HOME/parambot && PYWIKIBOT_DIR=$HOME/parambot ./venv/bin/python -m parambot check-rules'
cat ~/parambot-check.out ~/parambot-check.err
toolforge jobs delete parambot-check
```

In the output, `SETUP` lines would stop a live run, `PROBLEM` lines are about
the rules, and `NOTE` lines are for information. With any `SETUP` or
`PROBLEM` lines, the job ends with exit code 1.

### Preview one page

```bash
toolforge jobs run parambot-preview --image python3.13 --wait \
  --command 'cd $HOME/parambot && PYWIKIBOT_DIR=$HOME/parambot ./venv/bin/python -m parambot run --dry-run --page "Some article"'
less "$(ls -t out/edits-*.diff | head -n 1)"
toolforge jobs delete parambot-preview
```

Add `--template "Infobox person"` to use only that template's rules, or
`--any-namespace` to preview a sandbox. This is just as easy from your own
computer, since a dry run needs no account: see [Usage](../README.md#usage).

### Change a setting

```bash
nano parambot.toml
```

Then [check it](#check-the-bots-pages-and-the-rules). A mistake in the file
stops the next run straight away, with exit code 2, and the log names the
setting. Every setting is listed, with its default, in
[`deploy/parambot.example.toml`](../deploy/parambot.example.toml).

## Stopping the bot

- **From the wiki.** Anyone can do this. Change User:ParamBot/Run to `no`.
  The bot checks it at the start of every run and before every edit. Each
  run then ends with exit code 2, and a failure email, until the page
  is changed back.
- **On Toolforge.** `toolforge jobs delete parambot` removes the job,
  including a run in progress. Bring it back with
  `toolforge jobs load deploy/jobs.yaml`.

## A BRFA trial

When the Bot Approvals Group approves a trial, of 100 edits say, let the
scheduled job make them, a run at a time.

1. Set the trial's size in `~/parambot/parambot.toml`:

   ```toml
   [trial]
   edits = 100
   ```

   Then create the count, starting from 0. The bot won't run without it, so a
   count in the wrong place can't quietly start again from 0. Every run logs
   where it looked, as `INFO BRFA trial: its count of edits is in …`.

   ```bash
   echo 0 > ~/parambot/trial-edits.txt
   ```
2. Switch the job to live trial runs. In the repository, change
   `--report-only` in `deploy/jobs.yaml` to `--live --trial`, commit and
   push. Then on Toolforge:

   ```bash
   git pull
   toolforge jobs load deploy/jobs.yaml
   ```

   `--trial` lets it edit without the bot flag.
3. Set User:ParamBot/Run to `yes`.

Each run then edits until the count reaches 100. It adds to
`trial-edits.txt` after every edit, so the count stays right even if a run is
cut off. The report shows the count, as "BRFA trial: 37 of 100 edits made." Each
edit summary starts with "BRFA trial", linked to the request, so reviewers can
tell the trial's edits apart.
The run that makes the last edit stops there, and later runs only report, so
the trial can't go over even if the job keeps running.

At the end of each run, the bot adds that run's edits to the end of
[User:ParamBot/BRFA Log](https://en.wikipedia.org/wiki/User:ParamBot/BRFA_Log),
in one edit (`[trial] log` in the settings). Each is a numbered line, so the
list carries on from the edits already there:

```
# [[Special:Diff/1379069507]] ([[:Battle of the Wichita Village]], 7 October 2026, 19:24 UTC)
```

The article's title is the one it had at the time, so the line still says
which article it was after the article is deleted, when the diff stops
working for anyone but admins, or moved to Draft. Notes, such as "deleted
after the bot's edit", are yours to add. The page must exist: the bot won't
create it.

Every line also goes straight into `~/parambot/out/trial-log.mediawiki`. If
the bot can't save the log page, the report says so, and the lines are in
that file to paste. That includes a run switched off part-way, which makes
no more wiki edits but its line on User:ParamBot/ReportHistory, so it
doesn't add to the log page.

```bash
cat trial-edits.txt                # the count so far
cat out/trial-log.mediawiki        # every logged trial edit
toolforge jobs restart parambot    # start a run now, rather than waiting for the next
```

When the trial's done:

4. Link the trial edits on the BRFA: User:ParamBot/BRFA Log lists them all,
   including any to articles deleted since, which
   [ParamBot's article edits](https://en.wikipedia.org/w/index.php?title=Special:Contributions/ParamBot&namespace=0&limit=500)
   leave out.
5. Put the job back to `--report-only`, the same way as step 2, set the Run
   page back to `report`, and take `[trial]` out of `parambot.toml`.

## After approval

1. Check that the account has the bot flag, at
   [Special:UserRights/ParamBot](https://en.wikipedia.org/wiki/Special:UserRights/ParamBot).
   Live runs refuse to start without it, and the bot password needs the
   *High-volume (bot) access* grant. It also needs *Edit protected pages*, or
   extended-confirmed protected articles are skipped as "page is protected".
   After changing a bot password's grants, delete `pywikibot-ParamBot.lwp`,
   so the next run logs in afresh with them (see
   [Change the bot password](#change-the-bot-password)).
2. In the repository, change `--report-only` to `--live` in
   `deploy/jobs.yaml`, commit and push. Then on Toolforge:

   ```bash
   git pull
   toolforge jobs load deploy/jobs.yaml
   ```

   (Or take `--report-only` out of the job and set `mode = "live"` in
   `parambot.toml`: the job then does what the settings say.)
3. Set User:ParamBot/Run to `yes`, and update the approval and status on the
   user page.

## Maintenance

### Rebuild the venv

This is needed when the job's image changes to another Python version, or
`pyproject.toml`'s dependencies change. Build it with the same image the job
uses:

```bash
toolforge jobs run parambot-venv --image python3.13 --wait \
  --command 'cd $HOME/parambot && python3 -m venv --clear venv && ./venv/bin/pip install -e .'
cat ~/parambot-venv.err
toolforge jobs delete parambot-venv
```

### Upgrade Pywikibot

```bash
toolforge jobs run parambot-pip --image python3.13 --wait \
  --command 'cd $HOME/parambot && ./venv/bin/pip install --upgrade pywikibot'
toolforge jobs delete parambot-pip
```

Then [check the pages and rules](#check-the-bots-pages-and-the-rules). Since
Pywikibot 11.8, `user-config.py` shouldn't set `maxlag`: it was renamed, and
each version warns about the other's name.

### Change the bot password

1. Logged in as ParamBot, reset the password at
   [Special:BotPasswords](https://en.wikipedia.org/wiki/Special:BotPasswords).
2. Put the new one in `~/parambot/user-password.py`, and keep the file
   private: `chmod 600 user-password.py`.
3. Delete `pywikibot-ParamBot.lwp`, the saved login cookies, so the next run
   logs in afresh:

   ```bash
   rm ~/parambot/pywikibot-ParamBot.lwp
   ```

Pywikibot reuses the saved login whenever it still works, and only reads
`user-password.py` when it doesn't. A saved login keeps the grants, and any
allowed pages, of the bot password it was made with. So after switching
`user-password.py` to another bot password, such as from a report-only one to
the full one, the bot carries on as the old one until the saved login ends.
Deleting the cookies, or resetting the old bot password, ends it. The log
says which it used: `Logged in as ParamBot, reusing the saved login in
pywikibot-ParamBot.lwp`, or `Logged in as ParamBot with the bot password in
user-password.py`.

### Log files

`~/parambot.err` and `~/parambot.out` grow with every run. To empty them:

```bash
truncate -s 0 ~/parambot.err ~/parambot.out
```

Toolforge plans to stop writing job logs to files. After that, read them with
`toolforge jobs logs parambot`.

## When something goes wrong

| In the log | What it means | What to do |
|---|---|---|
| `User:ParamBot/Run does not say "yes" or "report"; not running` | The bot is switched off. | If it should run, change the Run page back. |
| `User:ParamBot/Run no longer says "yes"; stopped before editing …` | It was switched off during a run. | The same. |
| `Logged in as 'X', expected 'ParamBot'` | `user-config.py` or `user-password.py` is for another account. | Fix them. |
| `ParamBot does not have the bot right; use --trial for BRFA trial edits` | A live run without the bot flag, or without the bot password's *High-volume (bot) access* grant. | Use `--trial` for a trial; otherwise check the flag and the grant. |
| `Stopped before editing any more articles, because saving … failed with session-page-restricted`, in the log and under *Errors* on the report | The bot is logged in with a bot password that may only edit certain pages, often a saved login from an old one, such as a report-only password. The report saves; articles don't. The run stops at the first article, with exit code 1. | Delete `pywikibot-ParamBot.lwp`, or reset the old bot password: see [Change the bot password](#change-the-bot-password). The log's `Logged in as …` line says which login it used. |
| "page is protected", under *Not edited* on the report | The wiki refused the edit because of the article's protection. The bot doesn't check protection first: it tries, skips the article, and tries again next run. | Extended-confirmed protection: check that the bot password has *Edit protected pages*, and delete `pywikibot-ParamBot.lwp` after changing it. Template-editor or full protection: the account can't edit it, so fix the article by hand or ask at [Requests for page protection](https://en.wikipedia.org/wiki/Wikipedia:Requests_for_page_protection). |
| `Stopped before editing any more articles, because saving … failed with blocked` (or `autoblocked`, or `readonly`) | The bot is blocked, its IP address is caught by an autoblock, or the wiki is read-only. Every other edit would fail too, so it stopped. | For a block, see the block log and its reason before doing anything else. A read-only wiki is temporary: the next run tries again. |
| `Could not log in as ParamBot` | Neither the saved login nor the bot password worked. | Check `user-config.py` and `user-password.py`, and the bot password at Special:BotPasswords. |
| `parambot: error: …/parambot.toml: …` | A mistake in the settings file. | Fix the setting it names. |
| `Not running, because of problems with the bot's pages:` | A live run's checks failed, for example the rules page isn't protected enough. | Fix what it lists. [Check the pages](#check-the-bots-pages-and-the-rules) lists the same problems. |
| `5 pages in a row failed` | Something bigger is wrong, often with the wiki's API. | Look at the errors before it. The next run tries again. |
| HTTP 429 or 403 errors | Wikimedia is slowing or blocking the bot's requests. | Raise `read_delay` in `parambot.toml`. |
| The report wasn't saved by the latest run | The run didn't get that far: it refused to start, was switched off, or couldn't save the page. | `toolforge jobs show parambot` and the end of `~/parambot.err` say why. A report it couldn't save is in `out/`. |
