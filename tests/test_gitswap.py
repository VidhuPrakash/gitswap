import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gitswap import (Abort, build_env, needs_pick, parse_git, ssh_aliases,  # noqa: E402
                     token_for)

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


if __name__ == "__main__":
    unittest.main()
