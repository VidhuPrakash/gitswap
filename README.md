# gitswap

Pick "work" or "personal" in a popup each time you use `git` or `gh`.

> **Status: not built yet.** This README describes the planned tool. The `gitswap` commands below do not work until it is built. Design: [docs/superpowers/specs/2026-12-23-gitswap-design.md](docs/superpowers/specs/2026-12-23-gitswap-design.md)

## What it does
On push, pull, fetch, clone, commit, merge and pull request commands, a popup asks which account to use. The pick sets the SSH key, commit name and email, signing key and `gh` login for that command only. Cancel, or no answer in 60 seconds, stops the command.

## Requirements
- Linux with a desktop session
- `git`, `gh`, `zenity`
- `~/.local/bin` before `/usr/bin` on `PATH`

## Getting started (after it is built)
The install step will be added here once it exists.

1. Add your accounts. Each one opens a GitHub login in the browser. Check that the browser is signed in to the matching account.

       gitswap add work
       gitswap add personal

2. Check the setup.

       gitswap doctor

3. Turn off auto-fetch in your editor. In VS Code, set `"git.autofetch": false`.

4. Use `git` and `gh` as usual.

## Commands (planned)
| Command | Does |
|---|---|
| `gitswap add <name>` | Log in and set up an account |
| `gitswap ls` | List accounts |
| `gitswap rm <name>` | Remove an account |
| `gitswap doctor` | Check the setup |
| `gitswap uninstall` | Remove gitswap |

## Limits
- Programs that call `/usr/bin/git` directly skip the popup.
- A commit followed by a push shows two popups.
- Without a desktop session (SSH login, cron), the listed commands fail.
- GitHub.com only.
