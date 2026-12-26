# gitswap: design

Status: draft, waiting for approval.

## Why
One machine, two GitHub accounts (work, personal). Switching by hand is tedious and easy to get wrong.

## Goals
- A popup asks "work or personal?" on every git or gh action where the account matters.
- Works for typed commands, scripts, editors and AI agents.
- Each account is set up once by logging in.

## Non-goals
- No remembering a popup answer, no switch command for the whole machine.
- GitHub.com only. Linux desktop only.

## Never
- Run an action under an account that was not picked or pinned. If no popup can be shown or it is cancelled, the command fails.
- Store tokens in gitswap's own files. `gh` keeps them.

## Project pins (added 2026-12-26)
This reverses the earlier non-goal "No remembering per repo".

- A project pinned to an account runs as it with no popup, and says so on stderr. An unpinned project asks.
- The pin is `gitswap.account` in git config, written to the repo's `.git/config` by `gitswap pin <name>`. It is never committed, so a cloned repo cannot bring one. A file in the project (`package.json`, `CLAUDE.md`) was rejected for that reason.
- Git's own scoping applies: `includeIf` pins a folder, and a value in global config pins everything.
- Order: account of the parent command, then the pin, then the popup. `git clone` and `gh repo clone` ignore the pin.
- A pin naming an unknown account stops the command.
- A project whose remotes are all outside GitHub is left alone, pinned or not. `gitswap pin` says so.
- Accepted cost: in a pinned project nothing asks before a script or agent pushes.

## Approaches
1. Stand-in `git` and `gh` commands on PATH. Reaches anything that looks up `git` on PATH.
2. Git hooks plus the SSH setting. Reaches direct `/usr/bin/git` calls, but cannot cleanly set the commit author and does not cover `gh`.
3. Shell aliases. Smallest, but only typed commands.

Picked: 3, extended to scripts, editors and agents. Aliases cannot reach those, so this is built as 1 (one short script, linked as `git` and `gh`).

## How it works
One script, copied to `~/.local/bin/gitswap` by `gitswap install`, linked as `git` and `gh`.

1. Find the real subcommand: skip options such as `-C <dir>` and `-c k=v`, and expand git aliases (`git ci`). If it is not on the list below, pass straight to the real program. Also pass through if the repo has remotes and none are GitHub (my call).
2. Show a `zenity` popup with the command, the repo name and the accounts.
3. Run the real program with that account's settings, for this process only:
   - SSH: `GIT_SSH_COMMAND` with that account's key and `IdentitiesOnly=yes`. That alone is not enough: a test showed SSH still offers the key named in SSH config for `github.com-personal`. So also rewrite `github.com-company` and `github.com-personal` to plain `github.com` for that command (`url.<base>.insteadOf`), and make sure no config key can be used as a fallback.
   - Author and committer: `GIT_AUTHOR_*`, `GIT_COMMITTER_*`. Signing key through git config environment variables. If the profile has no signing key, turn signing off so the global key is not used.
   - `gh` and HTTPS remotes: `GH_TOKEN` from `gh auth token --user <login>`. If that fails or is empty, stop the command, or `gh` would use whichever account is active.
4. Git commands started by that command reuse the pick, so one command means one popup. The stored pick is tied to that command's process and ignored after it ends, so it asks again. Exception: a `git` typed inside an editor or hook that git itself opened goes to real git, keeps the picked account and does not ask.

Popup list: `push`, `pull`, `fetch`, `clone`, `ls-remote`, `submodule`, `commit`, `merge`, `rebase`, `cherry-pick`, `revert`, `tag`, `am`, `subtree`, `fetch-pack`, `send-pack`, `archive --remote`, `remote update|show|prune|add -f|set-head -a`, shell aliases, your own `git-<name>` programs, and `gh` commands that talk to GitHub. `gitswap` setup commands and `gh auth` never prompt.

## Commands
- `gitswap add <name>`: browser login through `gh`, make an SSH key if missing, upload it, ask for commit name, email and signing key. `add` and `doctor` check that SSH greets the expected login.
- `gitswap install`, `gitswap ls`, `gitswap rm <name>`, `gitswap doctor`, `gitswap uninstall`.

Profiles live in `~/.config/gitswap/`.

## Limits
- A program that calls `/usr/bin/git` by full path, or has its own git library, skips the popup. `doctor` reports what it can detect.
- Desktop PATH has `~/.local/bin` before `/usr/bin` on this machine (checked). `doctor` rechecks it.
- A commit followed by a push is two popups.
- Editor auto-fetch will trigger popups. Turn auto-fetch off.
- Scripts and agents wait while the popup is open. It closes and fails the command after 60 seconds.
- Without a desktop session (SSH login, cron), listed commands fail with a clear message.

- A hook on a command that is not on the list runs with the default account, with no popup (found in review).

## Done when
A test with fake `git`, `gh` and `zenity` shows: listed commands prompt once, others do not, cancel stops the command, and the right key, author and token reach the real program. It also covers: `git -C` and aliases, no fallback to another key, token lookup failure, a profile without a signing key, and a new popup after the first command ends. Then one manual push and PR from each account.

## Left to the builder
Language (shell or Python), profile file format, exact `gh` login flags.
