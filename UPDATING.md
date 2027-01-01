# Update t3os on this PC

This is for the agent that updates an installed PC. `t3os update` prints it, from the
newest release. There is no update script. The release notes and the Git diff say what
changed, and you decide how it fits this PC.

`t3os update` also prints the commit that this PC runs (OLD), the commit of the newest
release (NEW), and the commands that put both in a Git checkout.

## 1. Before you change anything

- **Get a yes.** A user who asks you to update has said yes. A notice about a new
  release is not a yes: tell the user in a few lines what changes, and what closes or
  needs a restart. Run `t3os update told`, so that other sessions do not repeat it, and
  wait for the answer. If they say no, run `t3os update declined <version>` and stop.
- **Look for an unfinished update.** In `/var/lib/t3os/history.jsonl`, that is each
  `update-started` after the last `install` or `updated`. An `update-stopped` ends the last
  start before it, and its `why` says what is done and what is left. For each start with no
  end, ask the user if another agent still works on it. If so, wait until it is done, and
  start again here. If the last start is still open and nobody is working on it, run
  `t3os update stopped "interrupted" --attempt N` with the `attempt` number of that start.
  Omit `--attempt N` if the start has no number. Then continue: a file that already
  matches NEW is done. Trust the order of the history, not its times.
- **Check the checkout.** The commit of the release tag must be NEW. If it is not, stop
  and tell the user. If it is, run `git checkout --no-overwrite-ignore --detach <NEW>` in the
  checkout. Until then, its files are those of the last update, or of `main` in a new clone.
  If the command fails, stop and tell the user. After it, `git rev-parse HEAD` must print NEW,
  and `git status --porcelain` must print nothing. If it prints a file, somebody changed the
  checkout: stop and tell the user.
- **Read.** In `CHANGELOG.md`, read each release after the one on this PC, oldest first.
  Then read `git diff OLD NEW -- stick bin`. For each unfinished update, read
  `git diff TRIED NEW -- stick bin` too. TRIED is the `target.commit` of its start.

## 2. Compare each changed file

`stick/root/etc/x` in Git is `/etc/x` on the PC. Compare OLD, NEW and the file on the PC:

| The file on the PC | Do |
|---|---|
| Same as OLD | Install NEW |
| Same as NEW | Nothing. It is done |
| Different from both | Somebody changed it. Keep their change and add the new one. If both changed the same setting, their value stays. Ask only if the new version does not work with it |
| Missing, but in OLD | Somebody removed it. Leave it out, and say so |
| Missing, and not in OLD | It is new. Install it |
| Gone in NEW | Delete it if it is the same as OLD. Otherwise ask |

A file that is the same as TRIED came from the unfinished update. Treat it as "Same as OLD".
If somebody changed it after that, use TRIED as OLD for it.

A service or timer that somebody turned off is also a local change. Leave it off. Do not
touch files that are in none of these diffs.

Outside `stick/root`, only `bin/t3os-doctor` (`/usr/local/bin/t3os-doctor`) and
`stick/install-linux-user.sh` (`/usr/local/share/t3os/`) are on the PC. The other scripts
run once, at the install. They matter only when the release notes say so.

**If OLD is unknown,** or Git does not have it, find out what each file is. Run
`git hash-object <file>`, then `git log --all --find-object=<hash>`. A file that Git
knows is unchanged. Any other file was edited here. Then use the notes of all releases.
If `/var/lib/t3os/history.jsonl` is missing, start it with this line, as root with mode
644, and then run `sudo chattr +a` on it:

```json
{"time":"<now, UTC>","kind":"install","version":null,"stage":null,"commit":null,"modified":null,"build":null,"by":"backfill"}
```

## 3. Apply

1. Run `t3os doctor` and keep the output.
2. Run `t3os update start <NEW>` with the full commit you checked. Stop on error.
   If the release changed, run `t3os update` and review the new release first.
   Keep the attempt number it prints. Use it for N below. If an older command printed
   no number, omit `--attempt N` even after installing the new command.

   Older versions ignore the argument. If `start` succeeds without printing a target,
   check `target.commit` on the last line of `/var/lib/t3os/history.jsonl`. If it
   differs from NEW, run `t3os update stopped "release changed before applying files"`
   and start over.
3. Save every file that you will change or delete in
   `/var/lib/t3os/backup/<OLD>-to-<NEW>.tar.gz`, and list the files that you will add
   next to it. After going back, keep earlier backups separate. For subsequent updates
   use the subfolder `after-<LINE>` under `backup`, where LINE is the line number of the
   most recent return in the history (count from 1). Reuse an archive and list only for a
   confirmed continuation of the same attempt. Never overwrite them. If you cannot
   account for the original of every file, stop before changing files.
4. Do each item in the release notes. Skip an item when its "Only when" is not true.
5. Install the files as `root:root`, mode 755 if Git says so, else 644. Your umask can
   make them private, so set the mode yourself. Then run `sync`. A power cut in the next
   30 seconds can leave new files empty without it.
6. Reload what you changed: `sudo systemctl daemon-reload`,
   `systemctl --user daemon-reload`. Restart only what the notes name.

If `AGENTS.md` or `t3os-desktop-setup` changed, run `sudo t3os-desktop-setup`. Codex
gets the notes for agents only that way. It writes `/etc/codex/managed_config.toml` and
`/etc/xdg/t3os/openbox-rc.xml` again, so save those two first and put local changes back.

**Never do these:**

- **Do not restart the PC, T3 Code or the user manager** (`user@....service`). That ends
  your own session in the middle of the update. Write it under `pending` and tell the
  user. They choose the time.
- **Do not restart `t3os-spaced` while screens are open.** It closes every agent's
  screen and apps. Check `t3os-space list`. If it is not empty, ask, or write it under
  `pending`.
- **Do not run the installer, `late.sh`, `t3os-firstboot` or `storage.sh`,** and do not
  change disks or partitions. Changes there are for new installs.
- **Do not delete `/var/lib/t3os/done`.** Without it, first boot runs again.

## 4. Check

Do the "Check" of each item. Run `t3os doctor` again. If something is worse than
before, repair it, or put the file back from the backup.

## 5. Record

When every item is applied, or skipped with a reason:

```sh
t3os update done --attempt N <<'JSON'
{
  "applied": ["net-watchdog"],
  "skipped": [{"item": "kernel-source", "why": "26.04 has 7.3.0-10, older than the installed 7.3.0-15"}],
  "kept": ["/etc/xdg/t3os/tint2rc: the user's panel height"],
  "pending": ["restart the PC"],
  "doctor": []
}
JSON
```

`kept` lists each local change that you left in place, also a value that the release wanted
to change. `doctor` lists the checks that got worse. If anything is unfinished, run
`t3os update stopped "<what is done, what is left, and why>" --attempt N` instead. The next agent
continues from there. Write `~` for the home folder, and no names or addresses.

Then tell the user in a few lines: the new version, what you kept, what you skipped and
why, and what waits for them.

## Going back

Only when the user asks to go back from the last completed update. This does not undo
package updates. Check that no other agent is updating the PC.

**Before changing files**, check all of this. Stop if anything is missing or unclear.

- Run `t3os doctor` and keep the output. Account for any failures before you start.
- Read `/var/lib/t3os/history.jsonl` in order. The last step, ignoring declines, must
  be an `updated` entry for the current release, not itself a return (`reverted`).
  Its `from` must match the version and full commit of the preceding `install` or
  `updated` entry. Call that commit OLD and the current commit NEW. Every line from
  the OLD entry to the end must be readable.
- Make sure you will have a command that lists `reverted` in `t3os update --help`
  after going back. If the older command lacks it, first verify a clean release
  checkout that supports it as in section 1. Use `python3 stick/root/usr/local/bin/t3os`
  from that checkout in place of `t3os` to record the return.
- List every attempt between OLD and NEW from the history, including starts without
  an end. For each target, including NEW, check `git diff OLD <target> -- stick bin`
  and the corresponding `<OLD>-to-<target>.tar.gz` and additions list from section 3.
  An attempt proven to have changed nothing needs no archive. For each affected
  path use the earliest record of its original contents or absence. A later archive
  can contain an intermediate version or omit a file already at NEW. Check the plan
  against OLD in Git and known local edits.
- Check which running programs need files you will change or remove. For example,
  desktop servers from 0.0.7 and 0.0.8 call `wait_button.py` after each click.
  If going back removes it, include your own session's server. It can stay open
  for the life of the session. If an affected server is in use or you cannot keep
  new ones from starting during the change, stop and agree on a time with the user.
  With the user's agreement, you can end idle servers with no work or apps to lose.
  Check that all affected servers have exited. Do not use desktop tools again
  in this session.
- Note which services are enabled and check what the old setup script does.
  Do not rerun an older `t3os-desktop-setup` that enables disabled services.
  Use the saved Codex and Openbox settings from section 3, keeping local edits.
  If you cannot put the settings back safely, stop.

Put the old files back, preserving local edits. Remove only confirmed additions that
are still unchanged. Verify every affected path against OLD, allowing only confirmed
local differences. Sync and reload the changed units. Respect the restart limits
in section 3. Check the settings and that the same services are enabled. Run
`t3os doctor` again and compare with the first run. An unchanged failure you can
explain, such as a service the user turned off, can stay. Stop and tell the user
if anything is only partly back or a check fails for the first time, gets worse
or gives a result you cannot explain.

Only then run `t3os update reverted <OLD>` with the full commit. It only records
the result. Check that `t3os info` and the last history line show OLD. On error,
check the record before retrying. Do not start another update with a wrong version.
Tell the user about any restarts still needed.
