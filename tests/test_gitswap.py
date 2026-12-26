import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gitswap import (Abort, build_env, cmd_add, cmd_doctor, cmd_install, cmd_ls,  # noqa: E402
                     cmd_pin, cmd_rm, cmd_uninstall, cmd_unpin, load_profiles, needs_pick,
                     parse_git, real_program, run_command, save_profiles, ssh_aliases, token_for)

GIT = shutil.which("git", path="/usr/bin:/bin")
HOSTS = ["github.com-company", "github.com-personal"]


class Base(unittest.TestCase):
    """Isolated HOME and environment, so nothing touches the real setup."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = self.tmp / "home"
        self.home.mkdir()
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.clear()
        os.environ.update(HOME=str(self.home), PATH="/usr/bin:/bin", GIT_CONFIG_NOSYSTEM="1")

    def fake(self, name, script):
        """Put a fake program first on PATH."""
        folder = self.tmp / "fake"
        folder.mkdir(exist_ok=True)
        path = folder / name
        path.write_text("#!/bin/sh\n" + script + "\n")
        path.chmod(0o755)
        if not os.environ["PATH"].startswith(str(folder)):
            os.environ["PATH"] = f"{folder}:{os.environ['PATH']}"

    def make_file(self, name):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
        return str(path)


class Decide(Base):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "repo"
        subprocess.run([GIT, "init", "-q", str(self.repo)], check=True)
        # real ssh -G would read the user's own config, so fake it
        self.fake("ssh", 'case "$2" in work-*) echo "hostname github.com";; '
                         '*) echo "hostname $2";; esac')

    def pick(self, args):
        return needs_pick("git", ["-C", str(self.repo), *args], GIT, HOSTS)

    def config(self, key, value):
        subprocess.run([GIT, "-C", str(self.repo), "config", key, value], check=True)

    def remote(self, url):
        subprocess.run([GIT, "-C", str(self.repo), "remote", "add", "origin", url], check=True)

    def test_parse_skips_global_options(self):
        self.assertEqual(parse_git(["-C", "/r", "-c", "a=b", "push", "-u"]),
                         (["-C", "/r", "-c", "a=b"], "push", ["-u"]))

    def test_listed_and_unlisted(self):
        for args in (["push"], ["commit", "-m", "x"], ["remote", "update"], ["am", "p"]):
            self.assertIsNotNone(self.pick(args), args)
        for args in (["status"], ["log"], ["diff"], ["remote", "-v"], ["--version"], []):
            self.assertIsNone(self.pick(args), args)

    def test_aliases(self):
        self.config("alias.ci", "commit")
        self.config("alias.st", "status")
        self.config("alias.sync", "!git pull && git push")
        self.assertEqual(self.pick(["ci"]), "commit")
        self.assertIsNone(self.pick(["st"]))
        self.assertIsNotNone(self.pick(["sync"]))

    def test_non_github_remote_passes(self):
        self.remote("git@gitlab.com:o/r.git")
        self.assertIsNone(self.pick(["push"]))

    def test_github_alias_remote_prompts(self):
        self.remote("git@github.com-company:o/r.git")
        self.assertIsNotNone(self.pick(["push"]))

    def test_explicit_github_url_prompts_in_gitlab_repo(self):
        self.remote("git@gitlab.com:o/r.git")
        self.assertIsNotNone(self.pick(["push", "git@github.com:o/r.git"]))

    def test_clone_checks_url(self):
        self.assertIsNone(self.pick(["clone", "https://gitlab.com/o/r.git"]))
        self.assertIsNotNone(self.pick(["clone", "git@github.com:o/r.git"]))

    def test_gh(self):
        for args in (["auth", "status"], ["config", "list"], ["--version"], ["help"], []):
            self.assertIsNone(needs_pick("gh", args, GIT, HOSTS), args)
        self.assertEqual(needs_pick("gh", ["pr", "create"], GIT, HOSTS), "pr create")

    def test_ssh_aliases(self):
        text = "Host github.com-company\n  HostName github.com\nHost box\n  HostName 10.0.0.1\n"
        self.assertEqual(ssh_aliases(text), ["github.com-company"])


    # cases found by the final review

    def test_every_form_of_github_address_prompts(self):
        for url in ("git@GitHub.com:o/r.git", "https://GitHub.com/o/r.git",
                    "ssh://git@ssh.github.com:443/o/r.git", "https://www.github.com/o/r.git",
                    "work-laptop:o/r.git"):
            subprocess.run([GIT, "-C", str(self.repo), "remote", "remove", "origin"],
                           capture_output=True)
            self.remote(url)
            self.assertEqual(self.pick(["fetch"]), "fetch", url)

    def test_found_hosts_are_reported_for_rewriting(self):
        self.remote("work-laptop:o/r.git")
        hosts = list(HOSTS)
        needs_pick("git", ["-C", str(self.repo), "fetch"], GIT, hosts)
        self.assertIn("work-laptop", hosts)

    def test_clone_shorthand_is_expanded(self):
        self.config("url.https://github.com/.insteadOf", "gh:")
        self.assertEqual(self.pick(["clone", "gh:o/r"]), "clone")

    def test_more_network_commands(self):
        self.remote("git@github.com:o/r.git")
        for args in (["subtree", "push", "--prefix=d", "origin", "st"], ["fetch-pack", "x"],
                     ["send-pack", "x"], ["archive", "--remote=origin", "HEAD"],
                     ["remote", "add", "-f", "u", "git@github.com:o/u.git"],
                     ["remote", "set-head", "origin", "-a"],
                     ["--attr-source", "HEAD", "fetch", "origin"]):
            self.assertIsNotNone(self.pick(args), args)
        for args in (["archive", "HEAD"], ["remote", "add", "u", "git@github.com:o/u.git"],
                     ["remote", "set-head", "origin", "main"]):
            self.assertIsNone(self.pick(args), args)

    def test_external_git_command_prompts(self):
        self.fake("git-deploy", "exit 0")
        self.assertEqual(self.pick(["deploy"]), "deploy")

    def test_github_submodule_in_gitlab_repo(self):
        self.remote("git@gitlab.com:o/r.git")
        (self.repo / ".gitmodules").write_text(
            '[submodule "s"]\n\tpath = s\n\turl = git@github.com:o/s.git\n')
        for args in (["submodule", "update", "--remote"], ["fetch", "--recurse-submodules=yes"]):
            self.assertIsNotNone(self.pick(args), args)

    def test_named_non_github_remote_passes(self):
        self.remote("git@github.com:o/r.git")
        subprocess.run([GIT, "-C", str(self.repo), "remote", "add", "lab",
                        "git@gitlab.com:o/r.git"], check=True)
        self.assertIsNone(self.pick(["push", "lab", "HEAD"]))
        for args in (["commit", "-m", "lab"], ["tag", "lab"], ["merge", "lab"],
                     ["push"], ["push", "origin", "HEAD"], ["fetch", "--all"],
                     ["push", "-o", "lab", "origin"]):
            self.assertIsNotNone(self.pick(args), args)

    def test_password_in_url_stops(self):
        self.remote("https://someone:secret@github.com/o/r.git")
        with self.assertRaises(Abort):
            self.pick(["push"])
        self.assertIsNone(self.pick(["status"]))

    def test_netrc_login_stops_https_only(self):
        (self.home / ".netrc").write_text("machine github.com login x password y\n")
        self.remote("https://github.com/o/r.git")
        with self.assertRaises(Abort):
            self.pick(["push"])
        subprocess.run([GIT, "-C", str(self.repo), "remote", "set-url", "origin",
                        "git@github.com:o/r.git"], check=True)
        self.assertEqual(self.pick(["push"]), "push")


class Environment(Base):
    def setUp(self):
        super().setUp()
        self.profile = {"login": "boss", "key": self.make_file("id_work"), "name": "Worker",
                        "email": "w@example.com", "signingkey": "ABC"}
        self.base = dict(os.environ)

    def env(self, base=None, **changes):
        return build_env({**self.profile, **changes}, "tok", HOSTS, base or self.base)

    def git(self, env, *args):
        run = subprocess.run([GIT, *args], env=env, cwd=self.tmp, capture_output=True,
                             text=True, check=True)
        return run.stdout.strip()

    def global_config(self, key, value):
        subprocess.run([GIT, "config", "--global", key, value], check=True)

    def test_identity_and_token(self):
        env = self.env()
        for who in ("AUTHOR", "COMMITTER"):
            self.assertEqual(env[f"GIT_{who}_NAME"], "Worker")
            self.assertEqual(env[f"GIT_{who}_EMAIL"], "w@example.com")
        self.assertEqual(env["GH_TOKEN"], "tok")

    def test_missing_key_stops(self):
        with self.assertRaises(Abort):
            self.env(key="/nonexistent")

    def test_ssh_command_quotes_key(self):
        key = self.make_file("a b/id")
        self.assertEqual(shlex.split(self.env(key=key)["GIT_SSH_COMMAND"]),
                         ["ssh", "-F", "/dev/null", "-i", key, "-o", "IdentitiesOnly=yes"])

    def test_alias_hosts_rewritten_by_real_git(self):
        env = self.env()
        for url in ("git@github.com-company:o/r.git", "ssh://git@github.com-company/o/r.git",
                    "github.com-personal:o/r.git"):
            out = self.git(env, "ls-remote", "--get-url", url)
            self.assertIn("git@github.com", out)
            self.assertNotIn("-company", out)
            self.assertNotIn("-personal", out)

    def test_relative_key_stops(self):
        self.make_file("relkey")
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, ROOT)
        with self.assertRaises(Abort):
            self.env(key="relkey")

    def test_variant_addresses_rewritten_to_github(self):
        env = build_env(self.profile, "tok", ["www.github.com", "GitHub.com"], self.base)
        for url in ("https://www.github.com/o/r.git", "https://GitHub.com/o/r.git"):
            self.assertEqual(self.git(env, "ls-remote", "--get-url", url),
                             "https://github.com/o/r.git")

    def test_signing_key_is_the_accounts(self):
        self.global_config("user.signingkey", "OTHER")
        self.assertEqual(self.git(self.env(), "config", "user.signingkey"), "ABC")

    def test_no_signing_key_disables_signing(self):
        self.global_config("user.signingkey", "OTHER")
        self.global_config("commit.gpgsign", "true")
        env = self.env(signingkey="")
        self.assertEqual(self.git(env, "config", "user.signingkey"), "")
        self.assertEqual(self.git(env, "config", "commit.gpgsign"), "false")

    def test_existing_git_config_env_kept(self):
        base = {**self.base, "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "x.y", "GIT_CONFIG_VALUE_0": "z"}
        self.assertEqual(self.git(self.env(base), "config", "x.y"), "z")

    def test_other_credential_helpers_are_not_asked(self):
        self.global_config("credential.helper",
                           "!f() { echo username=other; echo password=cached; }; f")
        env = self.env()
        run = subprocess.run([GIT, "config", "--get-urlmatch", "credential.helper",
                              "https://github.com"], env=env, capture_output=True, text=True)
        self.assertIn("auth git-credential", run.stdout)
        every = subprocess.run([GIT, "config", "--get-all", "credential.https://github.com.helper"],
                               env=env, capture_output=True, text=True).stdout
        self.assertEqual(every.split("\n")[0], "")  # empty entry resets earlier helpers

    def test_token_failure_stops(self):
        for script in ("exit 1", "exit 0"):
            self.fake("gh", script)
            with self.assertRaises(Abort):
                token_for("someone")

    def test_token_lookup_ignores_env_token(self):
        os.environ["GH_TOKEN"] = "stale"
        self.fake("gh", 'echo "${GH_TOKEN:-fresh}"')
        self.assertEqual(token_for("someone"), "fresh")


class Shim(Base):
    """Runs gitswap.py the way the installed git and gh links do."""

    def setUp(self):
        super().setUp()
        self.logs = self.tmp / "logs"
        self.logs.mkdir()
        os.environ.update(LOGS=str(self.logs), DISPLAY=":0", FAKE_PICK="work", FAKE_CODE="0")
        self.fake("git", 'echo "$*" >> "$LOGS/git.args"; env > "$LOGS/git.env"\n'
                         'case "$*" in *"config --get gitswap.account"*) echo "$FAKE_PIN"; exit;;\n'
                         '*"config --get"*|*"remote -v"*|*rev-parse*) exit 1;; esac')
        self.fake_gh("")
        self.fake("zenity", 'echo "$*" >> "$LOGS/zenity"; echo "$FAKE_PICK"; exit "$FAKE_CODE"')
        links = self.tmp / "links"
        links.mkdir()
        for name in ("git", "gh"):
            (links / name).symlink_to(ROOT / "gitswap.py")
        os.environ["PATH"] = f"{links}:{os.environ['PATH']}"
        self.links = links
        self.keys = {name: self.make_file(f"id_{name}") for name in ("work", "personal")}
        self.write_profiles(json.dumps({
            "work": {"login": "boss", "key": self.keys["work"], "name": "Worker",
                     "email": "w@example.com", "signingkey": ""},
            "personal": {"login": "me", "key": self.keys["personal"], "name": "Me",
                         "email": "me@example.com", "signingkey": ""}}))

    def fake_gh(self, then):
        self.fake("gh", f'case "$*" in "auth token"*) echo "tok-$6"; exit;; esac\n{then}')

    def write_profiles(self, text):
        folder = self.home / ".config" / "gitswap"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "profiles.json").write_text(text)

    def run_shim(self, tool, *args, **env):
        return subprocess.run([str(self.links / tool), *args], env={**os.environ, **env},
                              cwd=self.tmp, capture_output=True, text=True)

    def lines(self, name):
        path = self.logs / name
        return path.read_text().splitlines() if path.exists() else []

    def popups(self):
        return len(self.lines("zenity"))

    def seen(self):
        return dict(line.split("=", 1) for line in self.lines("git.env") if "=" in line)

    def test_prompts_once_and_passes_account(self):
        r = self.run_shim("git", "push")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.popups(), 1)
        self.assertEqual(self.seen()["GIT_AUTHOR_EMAIL"], "w@example.com")

    def test_picked_account_reaches_real_program(self):
        for pick, login, email in (("work", "boss", "w@example.com"),
                                   ("personal", "me", "me@example.com")):
            self.run_shim("git", "push", FAKE_PICK=pick)
            seen = self.seen()
            self.assertEqual(seen["GH_TOKEN"], f"tok-{login}")
            self.assertEqual(seen["GIT_AUTHOR_EMAIL"], email)
            self.assertIn(self.keys[pick], seen["GIT_SSH_COMMAND"])

    def test_bad_ssh_config_does_not_break_git(self):
        (self.home / ".ssh").mkdir()
        (self.home / ".ssh" / "config").write_bytes(b"# \xff\xfe\n")
        r = self.run_shim("git", "status")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_piped_input_reaches_git(self):
        self.fake("zenity", 'cat >/dev/null; echo "$FAKE_PICK"')
        self.fake("gh", 'cat >/dev/null; echo tok')
        self.fake("git", 'case "$*" in *"config --get"*|*"remote -v"*|*rev-parse*) '
                         'cat >/dev/null; exit 1;; *ls-remote*) exit 1;; esac\n'
                         'cat > "$LOGS/stdin"')
        r = subprocess.run([str(self.links / "git"), "commit", "-F", "-"], input="my message\n",
                           env=dict(os.environ), cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.logs / "stdin").read_text(), "my message\n")

    def test_cancel_and_timeout_stop(self):
        for code in (1, 5):
            r = self.run_shim("git", "push", FAKE_CODE=str(code))
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("push", self.lines("git.args"))

    def test_empty_selection_stops(self):
        r = self.run_shim("git", "push", FAKE_PICK="")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("push", self.lines("git.args"))

    def test_no_display_stops(self):
        r = self.run_shim("git", "push", DISPLAY="", WAYLAND_DISPLAY="")
        self.assertEqual(r.returncode, 1)
        self.assertIn("gitswap:", r.stderr)
        self.assertNotIn("push", self.lines("git.args"))

    def test_status_works_without_accounts(self):
        self.write_profiles("not json")
        r = self.run_shim("git", "status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.popups(), 0)
        self.assertIn("status", self.lines("git.args"))

    def test_broken_profiles_stop_push(self):
        self.write_profiles("not json")
        r = self.run_shim("git", "push")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith("gitswap:"), r.stderr)

    def test_no_accounts_says_how_to_add(self):
        self.write_profiles("{}")
        r = self.run_shim("git", "push")
        self.assertIn("gitswap add", r.stderr)

    def test_nested_command_reuses_pick(self):
        self.fake_gh("git push")
        r = self.run_shim("gh", "pr", "create")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.popups(), 1)
        self.assertIn("push", self.lines("git.args"))

    def test_stale_pick_prompts_again(self):
        self.run_shim("git", "push", GITSWAP_PICK="999999999:personal")
        self.assertEqual(self.popups(), 1)

    def test_pinned_project_runs_without_popup_or_desktop(self):
        r = self.run_shim("git", "push", FAKE_PIN="personal", DISPLAY="", WAYLAND_DISPLAY="")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.popups(), 0)
        self.assertEqual(self.seen()["GH_TOKEN"], "tok-me")
        self.assertEqual(self.seen()["GIT_AUTHOR_EMAIL"], "me@example.com")
        self.assertIn(self.keys["personal"], self.seen()["GIT_SSH_COMMAND"])
        self.assertIn("using personal (pinned)", r.stderr)

    def test_pin_to_unknown_account_stops(self):
        r = self.run_shim("git", "push", FAKE_PIN="wrok")
        self.assertEqual(r.returncode, 1)
        self.assertIn("wrok", r.stderr)
        self.assertEqual(self.popups(), 0)
        self.assertNotIn("push", self.lines("git.args"))

    def test_empty_pin_asks(self):
        self.run_shim("git", "push", FAKE_PIN="")
        self.assertEqual(self.popups(), 1)

    def test_clone_ignores_the_pin(self):
        self.run_shim("git", "clone", "git@github.com:o/r.git", FAKE_PIN="personal")
        self.assertEqual(self.popups(), 1)
        self.run_shim("gh", "repo", "clone", "o/r", FAKE_PIN="personal")
        self.assertEqual(self.popups(), 2)

    def test_parent_command_pick_beats_pin(self):
        self.run_shim("git", "push", FAKE_PIN="personal", GITSWAP_PICK=f"{os.getpid()}:work")
        self.assertEqual(self.seen()["GH_TOKEN"], "tok-boss")

    def test_pin_is_read_from_the_target_repo(self):
        self.run_shim("git", "-C", "x", "-c", "a=b", "push", FAKE_PIN="personal")
        self.assertIn("-C x -c a=b config --get gitswap.account", self.lines("git.args"))

    def test_gh_uses_the_folder_pin(self):
        self.fake_gh('env > "$LOGS/gh.env"')
        r = self.run_shim("gh", "pr", "list", "-R", "o/r", FAKE_PIN="personal")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.popups(), 0)
        self.assertIn("GH_TOKEN=tok-me", self.lines("gh.env"))

    def test_pin_inside_a_git_alias_wins(self):
        (self.tmp / "fake" / "git").unlink()  # real git from here on
        repo = str(self.tmp / "repo")
        subprocess.run([GIT, "init", "-q", repo], check=True)
        for key, value in (("gitswap.account", "personal"),
                           ("alias.cw", "-c gitswap.account=work commit")):
            subprocess.run([GIT, "-C", repo, "config", key, value], check=True)
        r = self.run_shim("git", "-C", repo, "cw", "--allow-empty", "-m", "x")
        self.assertEqual(r.returncode, 0, r.stderr)
        author = subprocess.run([GIT, "-C", repo, "log", "-1", "--format=%ae"],
                                capture_output=True, text=True).stdout.strip()
        self.assertEqual(author, "w@example.com")

    def test_pinned_account_without_token_stops(self):
        self.fake("gh", "exit 1")
        r = self.run_shim("git", "push", FAKE_PIN="personal")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no token for me", r.stderr)
        self.assertEqual(self.popups(), 0)
        self.assertNotIn("push", self.lines("git.args"))


def account(login, key="/k"):
    return {"login": login, "key": key, "name": "N", "email": "n@example.com", "signingkey": ""}


class Accounts(Base):
    def setUp(self):
        super().setUp()
        self.log = self.tmp / "gh.log"
        self.state = self.tmp / "active"
        os.environ.update(GH_LOG=str(self.log), STATE=str(self.state))
        self.fake("gh", 'echo "$*" >> "$GH_LOG"\ncase "$*" in\n'
                        '"api user"*) cat "$STATE";;\n'
                        '"auth login"*) echo "$NEW_LOGIN" > "$STATE";;\nesac')
        self.fake("ssh", 'echo "Hi $GREETS! You have authenticated." >&2; exit 1')
        self.fake("ssh-keygen", 'while [ "$1" != "-f" ]; do shift; done; echo k > "$2"; echo p > "$2.pub"')

    def add(self, name, greets, logged_in, was_active):
        self.state.write_text(was_active)
        os.environ.update(GREETS=greets, NEW_LOGIN=logged_in)
        with mock.patch("builtins.input", side_effect=["", "Me", "me@example.com", ""]), \
                mock.patch("builtins.print"):
            cmd_add(name)

    def test_add_saves_profile_and_restores_active_account(self):
        self.add("personal", greets="me", logged_in="me", was_active="boss")
        saved = load_profiles()["personal"]
        self.assertEqual(saved["login"], "me")
        self.assertEqual(saved["key"], str(self.home / ".ssh" / "id_ed25519_gitswap_personal"))
        self.assertIn("auth switch -h github.com -u boss", self.log.read_text())
        mode = (self.home / ".config" / "gitswap" / "profiles.json").stat().st_mode
        self.assertEqual(mode & 0o777, 0o600)

    def test_add_stores_absolute_key_path(self):
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, ROOT)
        self.state.write_text("boss")
        os.environ.update(GREETS="me", NEW_LOGIN="me")
        with mock.patch("builtins.input", side_effect=["relkey", "Me", "me@example.com", ""]), \
                mock.patch("builtins.print"):
            cmd_add("personal")
        self.assertEqual(load_profiles()["personal"]["key"], os.path.realpath(self.tmp / "relkey"))

    def test_add_rejects_wrong_greeting(self):
        with self.assertRaises(Abort):
            self.add("personal", greets="boss", logged_in="me", was_active="boss")
        self.assertNotIn("personal", load_profiles())
        self.assertIn("auth switch -h github.com -u boss", self.log.read_text())

    def test_add_rejects_login_already_used(self):
        save_profiles({"work": account("me")})
        with self.assertRaises(Abort):
            self.add("personal", greets="me", logged_in="me", was_active="me")
        self.assertNotIn("ssh-key add", self.log.read_text())

    def test_add_rejects_bad_name(self):
        with self.assertRaises(Abort):
            cmd_add("../x")

    def test_ls_and_rm(self):
        save_profiles({"work": account("boss")})
        with mock.patch("builtins.print") as out:
            cmd_ls()
        self.assertIn("boss", str(out.call_args_list))
        cmd_rm("work")
        self.assertEqual(load_profiles(), {})
        with self.assertRaises(Abort):
            cmd_rm("work")


class Pin(Base):
    """gitswap pin and unpin, against the real git."""

    def setUp(self):
        super().setUp()
        save_profiles({"work": account("boss")})
        self.repo = self.tmp / "repo"
        subprocess.run([GIT, "init", "-q", str(self.repo)], check=True)
        os.chdir(self.repo)
        self.addCleanup(os.chdir, ROOT)
        printed = mock.patch("builtins.print")
        self.printed = printed.start()
        self.addCleanup(printed.stop)

    def pinned(self):
        return subprocess.run([GIT, "config", "--local", "--get", "gitswap.account"],
                              capture_output=True, text=True).stdout.strip()

    def test_pin_saves_the_account(self):
        run_command(["pin", "work"])
        self.assertEqual(self.pinned(), "work")

    def test_unknown_name_saves_nothing(self):
        with self.assertRaises(Abort):
            cmd_pin("wrok")
        self.assertEqual(self.pinned(), "")

    def test_outside_a_repo_stops(self):
        os.chdir(self.tmp)
        with self.assertRaisesRegex(Abort, "git repository"):
            cmd_pin("work")

    def test_pin_warns_without_a_github_remote(self):
        self.fake("ssh", 'echo "hostname $2"')  # real ssh -G would read the user's own config
        cmd_pin("work")  # no remotes yet: the popup would apply, so no note
        self.assertNotIn("no GitHub remote", str(self.printed.call_args_list))
        subprocess.run([GIT, "remote", "add", "origin", "git@gitlab.com:o/r.git"], check=True)
        cmd_pin("work")
        self.assertIn("no GitHub remote", str(self.printed.call_args_list))
        self.assertEqual(self.pinned(), "work")
        subprocess.run([GIT, "remote", "set-url", "origin", "git@github.com:o/r.git"], check=True)
        self.printed.reset_mock()
        cmd_pin("work")
        self.assertNotIn("no GitHub remote", str(self.printed.call_args_list))

    def test_pin_alone_shows_the_pin(self):
        run_command(["pin"])
        self.assertIn("not pinned, will ask", str(self.printed.call_args))
        cmd_pin("work")
        run_command(["pin"])
        self.assertIn("'work'", str(self.printed.call_args))

    def test_unpin(self):
        cmd_pin("work")
        run_command(["unpin"])
        self.assertEqual(self.pinned(), "")
        with self.assertRaisesRegex(Abort, "~/.gitconfig"):
            cmd_unpin()


class Install(Base):
    def setUp(self):
        super().setUp()
        self.bin = self.home / ".local" / "bin"
        self.bin.mkdir(parents=True)
        self.fake("zenity", "exit 0")
        self.fake("gh", "echo tok")
        printed = mock.patch("builtins.print")
        self.printed = printed.start()
        self.addCleanup(printed.stop)

    def one_account(self):
        save_profiles({"work": account("boss", self.make_file("id_work"))})

    def greets(self, who):
        self.fake("ssh", f'echo "Hi {who}! You have authenticated." >&2; exit 1')

    def test_install_needs_an_account(self):
        with self.assertRaises(Abort):
            cmd_install()
        self.assertFalse((self.bin / "git").exists())

    def test_install_and_uninstall(self):
        self.one_account()
        cmd_install()
        cmd_install()  # running it again updates, does not fail
        self.assertFalse((self.bin / "gitswap").is_symlink())
        for name in ("git", "gh"):
            self.assertEqual((self.bin / name).resolve(), (self.bin / "gitswap").resolve())
        cmd_uninstall()
        for name in ("gitswap", "git", "gh"):
            self.assertFalse(os.path.lexists(self.bin / name), name)

    def test_project_copy_does_not_mistake_installed_links_for_real_git(self):
        self.one_account()
        cmd_install()
        os.environ["PATH"] = f"{self.bin}:/usr/bin:/bin"
        self.assertEqual(real_program("git"), "/usr/bin/git")

    def test_install_keeps_foreign_file(self):
        (self.bin / "gh").write_text("mine")
        self.one_account()
        with self.assertRaises(Abort):
            cmd_install()
        self.assertEqual((self.bin / "gh").read_text(), "mine")
        self.assertFalse((self.bin / "git").exists())

    def test_uninstall_keeps_foreign_file(self):
        (self.bin / "gh").write_text("mine")
        cmd_uninstall()
        self.assertEqual((self.bin / "gh").read_text(), "mine")

    def test_doctor_passes_when_all_is_well(self):
        self.one_account()
        cmd_install()
        self.greets("boss")
        os.environ["PATH"] = f"{self.bin}:{os.environ['PATH']}"
        self.assertEqual(cmd_doctor(), 0, self.printed.call_args_list)

    def test_doctor_fails_on_wrong_greeting(self):
        self.one_account()
        cmd_install()
        self.greets("other")
        os.environ["PATH"] = f"{self.bin}:{os.environ['PATH']}"
        self.assertEqual(cmd_doctor(), 1)
        self.assertIn("FAIL work: SSH", str(self.printed.call_args_list))


if __name__ == "__main__":
    unittest.main()
