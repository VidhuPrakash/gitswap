# Pin a GitHub account to a project (GitSwap)

> For agentic workers: use superpowers:executing-plans and follow the checkboxes.

**Goal:** a pinned project runs `git` and `gh` as its account with no popup. An unpinned project asks, as today.
"GitHub actions" here means git and gh commands (push, pull, PR), not the GitHub Actions CI product.

## Where the pin lives (your call)
- **A, recommended: the repo's own `.git/config`**, set with `gitswap pin work`. Never committed, so a clone cannot bring one. Lost on re-clone.
- B: a file in the project (`package.json`, `CLAUDE.md`, `.gitswap`). It travels with the repo, so someone else's repo could choose your account with no popup, and teammates see your account names.
- C: a folder list in `~/.config/gitswap/`. Safe, but breaks when a folder moves.
- With A you can also pin a whole folder: git's `includeIf "gitdir:~/work/"` with `[gitswap] account = work` (tested, no extra code).
- Cost: in a pinned project the popup no longer stops scripts or AI agents from pushing.

## Design
- Order: account already used by the parent command, then the pin, then the popup.
- `git clone` and `gh repo clone` ignore the pin and ask.
- A pin naming an unknown account stops the command.
- A pinned run prints `gitswap: using work (pinned)` to stderr.
- Commands: `gitswap pin <name>`, `gitswap pin` (show), `gitswap unpin`.
- Known limit: a submodule has its own config, so commands run inside it still ask.

## Global constraints
- One file, `gitswap.py`, standard library only. Tests: `python3 -m unittest discover -s tests`.
- Never run under an account that was not picked or pinned.
- Work on branch `project-pin`.

## Review focus (all tested in Task 1)
- `git -C other push` or `-c gitswap.account=x` uses that target's pin.
- Pinned account has no token: stop, no popup, no default account.
- Empty pin value: popup.
- `gh -R other/repo` from a pinned folder uses that folder's pin.
- No desktop session: a pinned project still runs.

## Task 1: use the pin
Files: `gitswap.py` (`run_shim`), `tests/test_gitswap.py` (`Shim`).
Interface: `pinned_account(git: str, globals_: list) -> str`, "" if unpinned, reads `config --get gitswap.account`.
- [ ] Fake git answers that read from `$FAKE_PIN`, matched before its catch-all `config --get` case.
- [ ] Write these failing tests:
  - `FAKE_PIN=personal DISPLAY= git push`: exit 0, no popup, `GH_TOKEN == "tok-me"`, "using personal (pinned)" in stderr
  - `FAKE_PIN=wrok`: exit 1, "wrok" in stderr, no push
  - empty pin: one popup
  - `git clone git@github.com:o/r.git` and `gh repo clone o/r` while pinned: one popup each
  - `GITSWAP_PICK=f"{os.getpid()}:work"` with `FAKE_PIN=personal`: `tok-boss`
  - `git -C x -c a=b push`: git log has `-C x -c a=b config --get gitswap.account`
  - `gh pr list -R o/r` while pinned: no popup, `tok-me` (read from `gh.env`, written by `fake_gh('env > "$LOGS/gh.env"')`)
  - pinned and `gh auth token` fails: exit 1, no popup
- [ ] See them fail, implement, see all pass, commit `feat: use the project's pinned account`.

## Task 2: pin and unpin
Files: `gitswap.py` (`cmd_pin`, `cmd_unpin`, `run_command`, usage text), tests (new `Pin` class, real git).
Interface: `cmd_pin(name=None)`, `cmd_unpin()`, writing with `git config --local` and checking the exit code.
- [ ] Failing tests: pin saves the name; unknown name raises `Abort` and saves nothing; outside a repo raises `Abort`; `pin` shows the current name, or "not pinned, will ask" (exit 0); `unpin` removes it, a second `unpin` raises `Abort`.
- [ ] The `unpin` error says this repo's own config has no pin, and that a folder pin lives in `~/.gitconfig`.
- [ ] See them fail, implement, see all pass, commit `feat: add gitswap pin and unpin`.

## Task 3: docs and rollout
- [ ] Update the design spec: this reverses its non-goal "No remembering per repo". Save this plan under `docs/superpowers/plans/`.
- [ ] README: intro, Daily use, Commands, "no desktop session" row, Limits. Commit `docs: describe project pins`.
- [ ] Have one reviewer check the branch and fix what it finds.
- [ ] Only after that, run `python3 gitswap.py install` (the installed copy does not update itself) and `gitswap doctor`.
- [ ] You: in a work project, run `gitswap pin work`, then `git fetch` shows no popup.

Say "start" to begin. I would do the tasks myself.
Possible later: an "always use for this project" choice inside the popup.
