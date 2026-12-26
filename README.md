<p align="center">
  <img src="docs/logo.svg" alt="GitSwap logo" width="300">
</p>

# GitSwap

Use a work and a personal GitHub account on one machine. Each time `git` or `gh` needs an account, a popup asks which one, unless the project is [pinned](#pin-a-project). No more switching by hand.

The pick applies to that command only: SSH key, commit name and email, signing key and `gh` login.

## Contents
- [Requirements](#requirements)
- [Setup](#setup)
- [Daily use](#daily-use)
- [Pin a project](#pin-a-project)
  - [Let a coding agent set it up](#let-a-coding-agent-set-it-up)
- [Commands](#commands)
- [Troubleshooting](#troubleshooting)
- [Uninstall](#uninstall)
- [How it works](#how-it-works)
- [Limits](#limits)
- [Development](#development)

## Requirements
- Linux with a desktop session
- Python 3
- `git` 2.31 or newer
- `gh` with `gh auth token --user`
- `zenity` and `ssh`
- `~/.local/bin` before `/usr/bin` on `PATH`
- GitHub.com accounts (GitHub Enterprise is not supported)

## Setup
Run these from the project folder.

### 1. Add each account
Sign the browser in to the matching GitHub account **before** each command.

```bash
python3 gitswap.py add work
python3 gitswap.py add personal
```

| Prompt | What to enter |
|---|---|
| Upload SSH key? (asked by `gh`) | **Skip**. gitswap uploads the key itself if needed. |
| `SSH key [...]` | Press Enter to make a new key, or type the **full path** of a key that account already uses. A bare name such as `work` creates the key in the current folder. |
| `Commit name`, `Commit email` | Shown on commits made with this account. Both are required. |
| `Signing key id` | For SSH signing, the path of the `.pub` file. Blank means commits are **not signed**. |

Each account needs its own SSH key. GitHub does not accept one key on two accounts.

For a "Verified" badge with SSH signing, also add the `.pub` file in GitHub settings with key type **Signing Key**.

### 2. Install
```bash
python3 gitswap.py install
```
Open a new terminal afterwards, or run `hash -r`.

### 3. Check
```bash
gitswap doctor
```
Every line should say `OK`.

### 4. Set up your editor
Turn off background fetch so the popup does not appear on its own. In VS Code settings:

```json
"git.autofetch": false
```
Then fully quit and reopen the editor so it picks up the new `git`.

## Daily use
Use `git` and `gh` as usual. Pick an account in the popup. **Cancel**, or no answer in 60 seconds, stops the command.

| Popup appears for | No popup for |
|---|---|
| `push`, `pull`, `fetch`, `clone`, `ls-remote`, `submodule` | `status`, `log`, `diff`, `add`, `switch` and other local commands |
| `commit`, `merge`, `rebase`, `cherry-pick`, `revert`, `tag`, `am` | `commit`, `push` and the rest where every remote is outside GitHub |
| `git remote update`, `show`, `prune` | `gh auth`, `config`, `alias`, `completion`, `help`, `version` |
| Other `gh` commands, shell aliases and your own `git-<name>` programs | |

A commit followed by a push shows two popups.

## Pin a project
Run these inside the project:

```bash
gitswap pin work   # always use "work" here
gitswap pin        # show the pin
gitswap unpin      # ask again
```

In a pinned project, commands that would show the popup run as that account and print `gitswap: using work (pinned)`. A project whose remotes are all outside GitHub is left alone, pinned or not. The pin is saved in the project's `.git/config`, so it is never committed and a clone does not carry it. `git clone` and `gh repo clone` ignore the pin and ask.

To pin every project in a folder, add this to `~/.gitconfig`:

```ini
[includeIf "gitdir:~/work/"]
	path = ~/.gitconfig-work
```

and this to `~/.gitconfig-work`:

```ini
[gitswap]
	account = work
```

`gitswap unpin` does not remove a folder pin.

### Let a coding agent set it up
[Set up GitSwap](#setup) and add your accounts first. Then open Claude Code, Codex, Cursor or another agent in your project and paste this. Fill in the first line, or leave it so the agent asks you.

```text
Account for this project: ASK ME

Set up GitSwap so git and gh use the right GitHub account here.
1. Run `gitswap ls` to list the accounts and `gitswap pin` to see the current pin.
   If there are no accounts, stop and tell me to run `gitswap add <name>`.
2. If the first line says ASK ME, ask me which account to use. Do not guess
   from the folder name, the remotes or the git history.
3. Run `gitswap pin <account>` inside the project.
4. Run `gitswap pin` again and show me everything both pin commands printed.

Do not edit project files, commit or push. Do not call /usr/bin/git or change
~/.config/gitswap to get around the popup.
```

The pin is stored by git, so nothing needs to go in `CLAUDE.md`, `AGENTS.md` or `package.json`. Check the account name the agent reports: once a project is pinned, nothing asks again.

## Commands
| Command | Does |
|---|---|
| `gitswap add <name>` | Log in and set up an account. Run again to redo it. |
| `gitswap ls` | List accounts |
| `gitswap rm <name>` | Remove an account |
| `gitswap pin [name]` | Pin this project to an account, or show the pin |
| `gitswap unpin` | Remove this project's pin |
| `gitswap install` | Put the popup in front of `git` and `gh` |
| `gitswap doctor` | Check the setup |
| `gitswap uninstall` | Remove gitswap and keep your accounts |

To update gitswap, run `python3 gitswap.py install` again from the project folder.

## Troubleshooting
| Problem | Fix |
|---|---|
| `gitswap: command not found` | Run `python3 gitswap.py install`, then open a new terminal. |
| No popup | The project may be pinned (`gitswap pin` shows it). Otherwise run `hash -r`, then `gitswap doctor`, and restart your editor. |
| `pinned to '<name>', which is not an account` | Run `gitswap pin <name>` with a name from `gitswap ls`. |
| `doctor` shows FAIL for `goes through gitswap` | Put `~/.local/bin` before `/usr/bin` on `PATH`. |
| `no token for <login>` | Run `gitswap add <name>` again. |
| `SSH key not found` | Fix `key` in `~/.config/gitswap/profiles.json`, or run `gitswap add <name>` again. |
| `'<login>' is already the '<name>' account` | Sign the browser out, sign in to the other account, retry. |
| `no desktop session` | gitswap cannot show a popup over SSH or in cron. Pin the project, or call `/usr/bin/git` there. |

**If `git` stops working**, remove the two links:

```bash
rm ~/.local/bin/git ~/.local/bin/gh
```

## Uninstall
```bash
gitswap uninstall
```
This keeps `~/.config/gitswap/profiles.json`. Delete that folder to remove the account settings too. SSH keys and `gh` logins are not touched.

## How it works
`install` copies `gitswap.py` to `~/.local/bin/gitswap` and links `git` and `gh` to it. When a command needs an account, gitswap takes the project's pin or shows the popup, sets environment variables for that account, then runs the real `git` or `gh`. Only `gitswap pin` and `gitswap unpin` change a git config file.

Account settings are in `~/.config/gitswap/profiles.json`, readable only by you. It holds logins, key paths, names, emails and signing keys. `gh` keeps the tokens.

## Limits
- Programs that call `/usr/bin/git` by full path skip the popup.
- In a pinned project nothing asks before a script, editor or AI agent pushes.
- Submodules have their own config, so commands run inside one still ask unless it is pinned too.
- Other `gh` commands run from a pinned folder use its pin, including `gh -R owner/repo` and `gh repo create`.
- A `gitswap.account` set in your global git config applies to every project.
- Commands started by another command keep its account, even in a project pinned to a different one.
- Hooks and editors opened by git keep the picked account and do not ask again, even later (for example in an editor window left open by `git commit`).
- A hook on an unlisted command (such as a `post-checkout` hook that runs `git fetch` on `git switch`) runs with your machine's default account, with no popup.
- A HTTPS GitHub address with a password or token in it, or a GitHub entry in `~/.netrc`, stops the command.
- The picked account's `gh` token is visible to hooks and programs that the command starts.
- Custom SSH settings (proxy, port) are ignored for commands that go through the popup.
- A `gh` command with `--help` or `--version` anywhere in its arguments skips the popup, even when meant as text.

## Development
One file, standard library only: `gitswap.py`. Tests use a temporary home folder and fake programs, so they do not touch your accounts.

```bash
python3 -m unittest discover -s tests
```

Design and plan: `docs/superpowers/`.
