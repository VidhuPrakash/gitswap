#!/usr/bin/env python3
"""Ask which GitHub account to use before git and gh run."""
import json
import os
import re
import shlex
import subprocess
import sys

PROMPT = {"push", "pull", "fetch", "clone", "ls-remote", "submodule", "commit",
          "merge", "rebase", "cherry-pick", "revert", "tag", "am"}
REMOTE_NETWORK = {"update", "show", "prune"}
GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}
GH_NO_PROMPT = {"auth", "config", "alias", "completion", "help", "version"}
URL = re.compile(r"://|^[\w.-]+@?[\w.-]+:")


class Abort(Exception):
    pass


def real_program(name):
    me = os.path.realpath(__file__)
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        path = os.path.join(folder or ".", name)
        if os.path.isfile(path) and os.access(path, os.X_OK) and os.path.realpath(path) != me:
            return path
    raise Abort(f"{name} not found on PATH")


def parse_git(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in GLOBAL_WITH_VALUE else 1
    if i >= len(args):
        return list(args), None, []
    return list(args[:i]), args[i], list(args[i + 1:])


def ssh_aliases(config_text):
    aliases, names = [], []
    for line in config_text.splitlines():
        words = line.replace("=", " ").split()
        if len(words) < 2:
            continue
        key = words[0].lower()
        if key == "host":
            names = words[1:]
        elif key == "hostname" and words[1].lower() == "github.com":
            aliases += [n for n in names if n != "github.com" and not set(n) & set("*?!")]
    return aliases


def _output(cmd):
    run = subprocess.run(cmd, capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 else ""


def needs_pick(tool, args, git, hosts):
    """Label for the popup, or None to run the command untouched."""
    if tool == "gh":
        words = [a for a in args if not a.startswith("-")]
        if not words or words[0] in GH_NO_PROMPT or {"--help", "--version"} & set(args):
            return None
        return " ".join(words[:2])

    globals_, sub, rest = parse_git(args)
    if sub is None:
        return None
    for _ in range(10):
        if sub in PROMPT or sub == "remote":
            break
        value = _output([git, *globals_, "config", "--get", f"alias.{sub}"])
        if not value:
            return None
        if value.startswith("!"):
            return sub  # a shell alias can do anything, so always ask
        extra, sub, tail = parse_git(shlex.split(value))
        globals_, rest = globals_ + extra, tail + rest
        if sub is None:
            return None
    if sub == "remote":
        action = next((a for a in rest if not a.startswith("-")), None)
        if action not in REMOTE_NETWORK:
            return None
    elif sub not in PROMPT:
        return None

    github = re.compile(r"(^|[@/])(%s)([:/]|$)" % "|".join(map(re.escape, ["github.com", *hosts])))
    if any(github.search(a) for a in rest):
        return sub
    if sub == "clone":
        return None if any(URL.search(a) for a in rest) else sub
    remotes = _output([git, *globals_, "remote", "-v"]).splitlines()
    if remotes and not any(github.search(line.split()[1]) for line in remotes):
        return None
    return sub


def token_for(login):
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    run = subprocess.run([real_program("gh"), "auth", "token", "-h", "github.com", "--user", login],
                         capture_output=True, text=True, env=env)
    token = run.stdout.strip()
    if run.returncode or not token:
        raise Abort(f"no token for {login}, run: gh auth login")
    return token


def build_env(profile, token, hosts, environ):
    """Environment that makes git and gh act as one account."""
    key = os.path.expanduser(profile["key"])
    if not os.path.isfile(key):
        # ssh ignores a missing -i file and falls back to the default keys.
        raise Abort(f"SSH key not found: {key}")
    env = dict(environ)
    for who in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{who}_NAME"] = profile["name"]
        env[f"GIT_{who}_EMAIL"] = profile["email"]
    env["GH_TOKEN"] = token
    env["GIT_SSH_COMMAND"] = shlex.join(
        ["ssh", "-F", "/dev/null", "-i", key, "-o", "IdentitiesOnly=yes"])

    helper = "credential.https://github.com.helper"
    config = [(helper, ""), (helper, f"!{shlex.quote(real_program('gh'))} auth git-credential")]
    if profile.get("signingkey"):
        config.append(("user.signingkey", profile["signingkey"]))
    else:
        config += [("user.signingkey", ""), ("commit.gpgsign", "false"),
                   ("tag.gpgsign", "false"), ("tag.forceSignAnnotated", "false")]
    for host in hosts:
        config += [("url.git@github.com:.insteadOf", f"git@{host}:"),
                   ("url.git@github.com:.insteadOf", f"{host}:"),
                   ("url.ssh://git@github.com/.insteadOf", f"ssh://git@{host}/")]
    start = int(env.get("GIT_CONFIG_COUNT") or 0)
    for n, (name, value) in enumerate(config, start):
        env[f"GIT_CONFIG_KEY_{n}"] = name
        env[f"GIT_CONFIG_VALUE_{n}"] = value
    env["GIT_CONFIG_COUNT"] = str(start + len(config))
    return env


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "gitswap")


def load_profiles():
    path = os.path.join(config_dir(), "profiles.json")
    try:
        with open(path) as handle:
            return json.load(handle)
    except FileNotFoundError:
        return {}
    except ValueError:
        raise Abort(f"cannot read {path}: not valid JSON")


def github_hosts():
    try:
        with open(os.path.expanduser("~/.ssh/config")) as handle:
            return ssh_aliases(handle.read())
    except FileNotFoundError:
        return []


def choose(label, repo, profiles):
    """Show the popup and return the picked account name."""
    if not profiles:
        raise Abort("no accounts, run: gitswap add <name>")
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise Abort("no desktop session, cannot ask which account to use")
    rows = [cell for name, p in profiles.items() for cell in (name, p["login"])]
    run = subprocess.run(
        [real_program("zenity"), "--list", f"--title=gitswap: {label}", f"--text={repo}",
         "--column=Account", "--column=Login", "--print-column=1", "--timeout=60", *rows],
        capture_output=True, text=True)
    name = run.stdout.strip()
    if run.returncode or name not in profiles:
        raise Abort("no account picked, command not run")
    return name


def inherited_pick(environ):
    """Account picked by a parent command that is still running."""
    owner, _, name = environ.get("GITSWAP_PICK", "").partition(":")
    pid = os.getpid()
    while name and pid > 1:
        if str(pid) == owner:
            return name
        try:
            with open(f"/proc/{pid}/status") as handle:
                pid = next(int(line.split()[1]) for line in handle if line.startswith("PPid:"))
        except (OSError, StopIteration):
            break
    return None


def run_shim(tool, args):
    """Replace this process with the real program, as the picked account."""
    real = real_program(tool)
    git = real if tool == "git" else real_program("git")
    hosts = github_hosts()
    env = dict(os.environ)
    label = needs_pick(tool, args, git, hosts)
    if label:
        profiles = load_profiles()
        name = inherited_pick(env)
        if name not in profiles:
            globals_ = parse_git(args)[0] if tool == "git" else []
            top = _output([git, *globals_, "rev-parse", "--show-toplevel"]) or os.getcwd()
            name = choose(label, os.path.basename(top), profiles)
        env = build_env(profiles[name], token_for(profiles[name]["login"]), hosts, env)
        env["GITSWAP_PICK"] = f"{os.getpid()}:{name}"
    os.execve(real, [real, *args], env)


def main(argv):
    tool = os.path.basename(argv[0])
    try:
        if tool in ("git", "gh"):
            run_shim(tool, argv[1:])
        raise Abort("usage: gitswap add|ls|rm|install|uninstall|doctor")
    except Exception as error:  # anything unexpected must stop the command
        print(f"gitswap: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
