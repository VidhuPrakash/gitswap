#!/usr/bin/env python3
"""Ask which GitHub account to use before git and gh run."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys

PROMPT = {"push", "pull", "fetch", "clone", "ls-remote", "submodule", "commit",
          "merge", "rebase", "cherry-pick", "revert", "tag", "am",
          "subtree", "fetch-pack", "send-pack"}
MAYBE_NETWORK = {"remote", "archive"}
# only these take a remote name, so only these can be narrowed to one remote
TAKES_REMOTE = {"push", "fetch", "pull", "ls-remote", "archive", "remote", "subtree"}
REMOTE_NETWORK = {"update", "show", "prune"}
GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env",
                     "--attr-source", "--super-prefix"}
GH_NO_PROMPT = {"auth", "config", "alias", "completion", "help", "version"}
OWN_NAMES = ("gitswap", "gitswap.py")


class Abort(Exception):
    pass


def real_program(name):
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        path = os.path.join(folder or ".", name)
        # Skip gitswap itself, whether this copy or the installed one.
        target = os.path.basename(os.path.realpath(path))
        if os.path.isfile(path) and os.access(path, os.X_OK) and target not in OWN_NAMES:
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
    run = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 else ""


def split_url(url):
    """(scheme, userinfo, host) of a git address, or None for names and local paths."""
    found = (re.match(r"^([a-z][\w+.-]*)://(?:([^/]*)@)?([^/:@]+)", url, re.I)
             or re.match(r"^()(?:([^/@\s]+)@)?([\w.-]{2,}):(?!//)\S*$", url))
    if not found:
        return None
    return found.group(1).lower(), found.group(2) or "", found.group(3)


def github_host(url, hosts):
    """Host part of url if it leads to GitHub, else None."""
    parts = split_url(url)
    if not parts:
        return None
    scheme, _, host = parts
    name = host.lower()
    if name in ("github.com", "www.github.com", "ssh.github.com") or host in hosts:
        return host
    if scheme in ("", "ssh", "git+ssh") and not host.startswith("-") and shutil.which("ssh"):
        # ssh knows about Include files and wildcard Host entries
        for line in _output(["ssh", "-G", host]).splitlines():
            key, _, value = line.partition(" ")
            if key == "hostname" and value.lower() in ("github.com", "ssh.github.com"):
                return host
    return None


def check_url_logins(urls):
    """git prefers these over the picked account, so refuse to run."""
    web = [split_url(u) for u in urls if u.lower().startswith(("http://", "https://"))]
    if not web:
        return
    if any(":" in user or user.startswith(("gh", "github_pat_")) for _, user, _ in web):
        raise Abort("a GitHub address contains a password or token, remove it (git remote set-url)")
    try:
        with open(os.path.expanduser("~/.netrc"), errors="replace") as handle:
            text = handle.read()
    except OSError:
        return
    if re.search(r"machine\s+(www\.)?github\.com\b|^\s*default\b", text, re.I | re.M):
        raise Abort("~/.netrc has a GitHub login that would be used instead, remove it")


def needs_pick(tool, args, git, hosts, options=None):
    """Label for the popup, or None to run the command untouched.

    GitHub host names found in addresses are added to hosts, for rewriting.
    git's global options, including those inside an alias, are added to options.
    """
    if tool == "gh":
        words = [a for a in args if not a.startswith("-")]
        if not words or words[0] in GH_NO_PROMPT or {"--help", "--version"} & set(args):
            return None
        return " ".join(words[:2])

    before, sub, rest = parse_git(args)
    globals_ = [] if options is None else options
    globals_ += before
    if sub is None:
        return None
    for _ in range(10):
        if sub in PROMPT or sub in MAYBE_NETWORK:
            break
        value = _output([git, *globals_, "config", "--get", f"alias.{sub}"])
        if not value:
            # a git-<name> program of your own can push or fetch
            return sub if shutil.which(f"git-{sub}") else None
        if value.startswith("!"):
            return sub  # a shell alias can do anything, so always ask
        extra, sub, tail = parse_git(shlex.split(value))
        globals_ += extra
        rest = tail + rest
        if sub is None:
            return None
    flags = {a for a in rest if a.startswith("-")}
    words = [a for a in rest if not a.startswith("-")]
    if sub == "remote":
        action = words[0] if words else None
        if not (action in REMOTE_NETWORK
                or (action == "add" and flags & {"-f", "--fetch"})
                or (action == "set-head" and flags & {"-a", "--auto"})):
            return None
    elif sub == "archive":
        if not any(a.startswith("--remote") for a in rest):
            return None
    elif sub not in PROMPT:
        return None

    def expand(url):
        """Apply the user's own url.insteadOf shorthands."""
        return _output([git, *globals_, "ls-remote", "--get-url", url]) or url

    def github(urls):
        found = {u: github_host(u, hosts) for u in urls}
        hosts.extend(h for h in set(found.values()) if h and h != "github.com" and h not in hosts)
        return [u for u, host in found.items() if host]

    remotes = {}
    for line in _output([git, *globals_, "remote", "-v"]).splitlines():
        remotes.setdefault(line.split()[0], []).append(line.split()[1])

    given = [a.removeprefix("--remote=") for a in rest]
    given = [expand(a) for a in given if not a.startswith("-") and split_url(a)]
    targets = github(given)
    if not targets:
        if sub == "clone":
            if given:
                return None
        else:
            named = [a.removeprefix("--remote=") for a in rest]
            named = [a for a in named if a in remotes and sub in TAKES_REMOTE]
            if not named or flags & {"--all", "--multiple"}:
                named = list(remotes)
            urls = [url for name in named for url in remotes[name]]
            if sub in ("fetch", "pull", "submodule"):
                top = _output([git, *globals_, "rev-parse", "--show-toplevel"])
                if top:
                    listed = _output([git, "config", "--file", os.path.join(top, ".gitmodules"),
                                      "--get-regexp", r"\.url$"])
                    urls += [line.split(None, 1)[1] for line in listed.splitlines()]
            targets = github(urls)
            if urls and not targets:
                return None
    check_url_logins(targets)
    return sub


def token_for(login):
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    run = subprocess.run([real_program("gh"), "auth", "token", "-h", "github.com", "--user", login],
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env)
    token = run.stdout.strip()
    if run.returncode or not token:
        raise Abort(f"no token for {login}, run: gh auth login")
    return token


def build_env(profile, token, hosts, environ):
    """Environment that makes git and gh act as one account."""
    key = os.path.expanduser(profile["key"])
    if not (os.path.isabs(key) and os.path.isfile(key)):
        # A relative path would be looked up from git's folder, and ssh ignores a missing -i file and falls back to the default keys.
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
                   ("url.ssh://git@github.com/.insteadOf", f"ssh://git@{host}/"),
                   ("url.ssh://git@github.com/.insteadOf", f"ssh://{host}/"),
                   ("url.https://github.com/.insteadOf", f"https://{host}/")]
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
        with open(os.path.expanduser("~/.ssh/config"), errors="replace") as handle:
            return ssh_aliases(handle.read())
    except OSError:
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
        stdin=subprocess.DEVNULL, capture_output=True, text=True)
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


def save_profiles(profiles):
    os.makedirs(config_dir(), mode=0o700, exist_ok=True)
    path = os.path.join(config_dir(), "profiles.json")
    with os.fdopen(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:
        json.dump(profiles, out, indent=2)
    os.replace(path + ".tmp", path)


def gh(*args, capture=True):
    """Run real gh on its stored accounts, ignoring any token in the environment."""
    env = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
    return subprocess.run([real_program("gh"), *args], env=env, text=True, capture_output=capture)


def active_login():
    run = gh("api", "user", "--jq", ".login")
    return run.stdout.strip() if run.returncode == 0 else ""


def ssh_login(key):
    """GitHub account that this key, and no other, logs in as."""
    if not os.path.isfile(key):
        raise Abort(f"SSH key not found: {key}")
    run = subprocess.run([real_program("ssh"), "-F", "/dev/null", "-i", key,
                          "-o", "IdentitiesOnly=yes", "-T", "git@github.com"],
                         capture_output=True, text=True)
    found = re.search(r"Hi ([^!/]+)!", run.stderr + run.stdout)
    return found.group(1) if found else None


def cmd_add(name):
    if not re.fullmatch(r"[\w-]+", name):
        raise Abort("account name may only use letters, digits, - and _")
    profiles = load_profiles()
    previous = active_login()
    print(f"Sign in to the '{name}' account in the browser.\n"
          "If gh asks to upload an SSH key, choose Skip.")
    if gh("auth", "login", "-h", "github.com", "-p", "ssh", "--web",
          "-s", "admin:public_key", capture=False).returncode:
        raise Abort("GitHub login failed")
    login = ""
    try:
        login = active_login()
        if not login:
            raise Abort("could not read the GitHub login")
        for other, profile in profiles.items():
            if other != name and profile["login"] == login:
                raise Abort(f"'{login}' is already the '{other}' account. "
                            "Sign out in the browser, then try again.")
        default = os.path.expanduser(f"~/.ssh/id_ed25519_gitswap_{name}")
        key = input(f"SSH key [{default}]: ").strip() or default
        key = os.path.abspath(os.path.expanduser(key))
        if not os.path.exists(key):
            os.makedirs(os.path.dirname(key) or ".", mode=0o700, exist_ok=True)
            if subprocess.run([real_program("ssh-keygen"), "-t", "ed25519", "-f", key]).returncode:
                raise Abort("could not create the SSH key")
        if ssh_login(key) != login:
            added = gh("ssh-key", "add", f"{key}.pub", "--title", f"gitswap-{name}")
            if added.returncode:
                raise Abort(f"could not upload the key: {added.stderr.strip()}")
            greeted = ssh_login(key)
            if greeted != login:
                raise Abort(f"the key logs in as {greeted or 'nobody'}, not {login}")
        profile = {"login": login, "key": key,
                   "name": input("Commit name: ").strip(),
                   "email": input("Commit email: ").strip(),
                   "signingkey": input("Signing key id (blank for none): ").strip()}
        if not (profile["name"] and profile["email"]):
            raise Abort("commit name and email are required")
        save_profiles({**profiles, name: profile})
        print(f"Saved '{name}' ({login}).")
    finally:
        if previous and previous != login:
            gh("auth", "switch", "-h", "github.com", "-u", previous)


def cmd_ls():
    profiles = load_profiles()
    if not profiles:
        print("No accounts. Run: gitswap add <name>")
    for name, p in profiles.items():
        print(f"{name}: {p['login']}, {p['email']}, {p['key']}")


def cmd_rm(name):
    profiles = load_profiles()
    if profiles.pop(name, None) is None:
        raise Abort(f"no account named {name}")
    save_profiles(profiles)


def cmd_pin(name=None):
    git = real_program("git")
    if name is None:
        current = pinned_account(git, [])
        print(f"pinned to '{current}'" if current else "not pinned, will ask")
        return
    if name not in load_profiles():
        raise Abort(f"no account named {name}")
    run = subprocess.run([git, "config", "--local", "gitswap.account", name],
                         capture_output=True, text=True)
    if run.returncode:
        raise Abort(f"could not pin: {run.stderr.strip()}")
    print(f"Pinned this project to '{name}'.")
    urls = [line.split()[1] for line in _output([git, "remote", "-v"]).splitlines()]
    hosts = github_hosts()
    if urls and not any(github_host(url, hosts) for url in urls):
        print("Note: no GitHub remote here, so git commit, push and pull ignore the pin "
              "until one is added.")


def cmd_unpin():
    run = subprocess.run([real_program("git"), "config", "--local", "--unset", "gitswap.account"],
                         capture_output=True, text=True)
    if run.returncode:
        raise Abort(run.stderr.strip()
                    or "no pin in this repo's own config (a folder pin lives in ~/.gitconfig)")
    cmd_pin()  # a folder pin may still apply, so say what happens now


def installed():
    """Paths that install creates: the copy and the two links to it."""
    folder = os.path.expanduser("~/.local/bin")
    return [os.path.join(folder, name) for name in ("gitswap", "git", "gh")]


def is_ours(path, copy):
    if os.path.islink(path):
        return os.readlink(path) == copy
    if path != copy or not os.path.isfile(path):
        return False
    with open(path, errors="replace") as handle:
        return __doc__ in handle.read(500)


def cmd_install():
    if not load_profiles():
        raise Abort("add an account first: gitswap add <name>")
    copy, *links = installed()
    for path in (copy, *links):
        if os.path.lexists(path) and not is_ours(path, copy):
            raise Abort(f"{path} already exists and is not from gitswap")
    os.makedirs(os.path.dirname(copy), exist_ok=True)
    if os.path.realpath(__file__) != os.path.realpath(copy):
        shutil.copyfile(__file__, copy)
    os.chmod(copy, 0o755)
    for link in links:
        if not os.path.lexists(link):
            os.symlink(copy, link)
    print("Installed. Check with: gitswap doctor")


def cmd_uninstall():
    copy, *links = installed()
    for path in (*links, copy):
        if os.path.lexists(path) and is_ours(path, copy):
            os.remove(path)
            print(f"Removed {path}")


def cmd_doctor():
    failed = False

    def check(ok, text):
        nonlocal failed
        failed = failed or not ok
        print(("OK   " if ok else "FAIL ") + text)

    copy = installed()[0]
    check(bool(shutil.which("zenity")), "zenity found")
    for tool in ("git", "gh"):
        found = shutil.which(tool)
        check(bool(found) and os.path.realpath(found) == os.path.realpath(copy),
              f"{tool} goes through gitswap (found: {found})")
    desktop = _output(["systemctl", "--user", "show-environment"]) if shutil.which("systemctl") else ""
    for line in desktop.splitlines():
        folders = line[5:].split(":") if line.startswith("PATH=") else []
        if "/usr/bin" in folders:
            before = folders[:folders.index("/usr/bin")]
            check(os.path.dirname(copy) in before, "desktop apps find gitswap before /usr/bin")
    profiles = load_profiles()
    check(bool(profiles), "at least one account")
    for name, p in profiles.items():
        key = os.path.expanduser(p["key"])
        if not os.path.isfile(key):
            check(False, f"{name}: key not found: {key}")
            continue
        greeted = ssh_login(key)
        check(greeted == p["login"], f"{name}: SSH logs in as {greeted}, expected {p['login']}")
        try:
            token_for(p["login"])
            check(True, f"{name}: gh token")
        except Abort as error:
            check(False, f"{name}: {error}")
    return 1 if failed else 0


def run_command(args):
    commands = {("add", 1): cmd_add, ("ls", 0): cmd_ls, ("rm", 1): cmd_rm,
                ("install", 0): cmd_install, ("uninstall", 0): cmd_uninstall,
                ("doctor", 0): cmd_doctor, ("pin", 0): cmd_pin, ("pin", 1): cmd_pin,
                ("unpin", 0): cmd_unpin}
    command = commands.get((args[0], len(args) - 1)) if args else None
    if not command:
        raise Abort("usage: gitswap add <name> | ls | rm <name> | pin [name] | unpin | "
                    "install | uninstall | doctor")
    return command(*args[1:]) or 0


def pinned_account(git, globals_):
    """Account this project is pinned to in git config, "" if none."""
    return _output([git, *globals_, "config", "--get", "gitswap.account"])


def run_shim(tool, args):
    """Replace this process with the real program, as the picked or pinned account."""
    real = real_program(tool)
    git = real if tool == "git" else real_program("git")
    hosts = github_hosts()
    env = dict(os.environ)
    options = []  # git's global options, so the pin is read where the command will run
    label = needs_pick(tool, args, git, hosts, options)
    if label:
        profiles = load_profiles()
        name = inherited_pick(env)
        if name not in profiles:
            # a clone starts another project, so the pin of the folder it runs from does not apply
            name = "" if label in ("clone", "repo clone") else pinned_account(git, options)
            if not name:
                top = _output([git, *options, "rev-parse", "--show-toplevel"]) or os.getcwd()
                name = choose(label, os.path.basename(top), profiles)
            elif name in profiles:
                print(f"gitswap: using {name} (pinned)", file=sys.stderr)
            else:
                raise Abort(f"this project is pinned to '{name}', which is not an account. "
                            "Run: gitswap pin <name>")
        env = build_env(profiles[name], token_for(profiles[name]["login"]), hosts, env)
        env["GITSWAP_PICK"] = f"{os.getpid()}:{name}"
    os.execve(real, [real, *args], env)


def main(argv):
    tool = os.path.basename(argv[0])
    try:
        if tool in ("git", "gh"):
            run_shim(tool, argv[1:])
        return run_command(argv[1:])
    except Exception as error:  # anything unexpected must stop the command
        print(f"gitswap: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
