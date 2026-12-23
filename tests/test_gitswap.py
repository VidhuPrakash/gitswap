import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gitswap import needs_pick, parse_git, ssh_aliases  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
