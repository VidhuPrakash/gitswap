# gitswap

Pick "work" or "personal" in a popup each time you use `git` or `gh`.

## What it does
On push, pull, fetch, clone, ls-remote, submodule, commit, merge, rebase, cherry-pick, revert, tag, am, `git remote update/show/prune` and `gh` commands that talk to GitHub, a popup asks which account to use. The pick sets the SSH key, commit name and email, signing key and `gh` login for that command only. Cancel, or no answer in 60 seconds, stops the command.

## Requirements
- Linux with a desktop session
- Python 3, `git` 2.31 or newer, `gh` with `auth token --user`, `zenity`
- `~/.local/bin` before `/usr/bin` on `PATH`

## Start
Run these in a terminal, from this folder.

1. Add your accounts. Before each one, sign the browser in to that GitHub account. If `gh` asks to upload an SSH key, choose **Skip**.

       python3 gitswap.py add work
       python3 gitswap.py add personal

   For the SSH key, press Enter to make a new one, or type the path of a key you already use. If you sign commits, enter that account's signing key id. If you leave it blank, commits for that account are not signed.

2. Install, then open a new terminal.

       python3 gitswap.py install

3. Check. Every line should say OK.

       gitswap doctor

4. Turn off auto-fetch in your editor. In VS Code: `"git.autofetch": false`.

5. Use `git` and `gh` as usual.

## Commands
| Command | Does |
|---|---|
| `gitswap add <name>` | Log in and set up an account (run again to redo it) |
| `gitswap ls` | List accounts |
| `gitswap rm <name>` | Remove an account |
| `gitswap install` | Put the popup in front of `git` and `gh` (run again to update) |
| `gitswap doctor` | Check the setup |
| `gitswap uninstall` | Remove gitswap, keeping your accounts |

## If git stops working
    rm ~/.local/bin/git ~/.local/bin/gh

## Limits
- Programs that call `/usr/bin/git` by full path skip the popup.
- A `git` typed inside an editor or hook that git itself opened does not ask again. It keeps the picked account.
- A commit followed by a push shows two popups.
- Your custom SSH settings (proxy, port) are ignored for the popup commands.
- Without a desktop session (SSH login, cron), those commands fail.
- GitHub.com only.

## Tests
    python3 -m unittest discover -s tests
