"""Keeps personal information out of this public repository: names, home folders, e-mail addresses, devices, network addresses,
passwords and private print projects.

  python scripts/private_guard.py install       # once per clone: git then asks here before every commit and push
  python scripts/private_guard.py commits REV…  # search these commits, given as for git rev-list; "--mine" for all that are not upstream's
  python scripts/private_guard.py files FILE…   # search files, also inside a .zip or .3mf
  python scripts/private_guard.py test          # real leaks and real false alarms

What is personal is read from this computer and from ~/.agents/private-terms.txt, and is never shown or stored here. In that file each line
is one term, "@FILE" reads the terms of another file, "!TERM" takes one of those out again (a filament brand that is also a supplier) and "#"
starts a comment. Without it (on GitHub, or in someone else's clone) only what
looks personal by its form is found. Only what our own commits add is searched: a line that upstream already published is left alone.
A wrong hit? Make the rule exact and add the case to FINE. There is no way to skip a file or a line.
"""
import io
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve()
TERMS = Path(os.environ.get("PRIVATE_TERMS", Path.home() / ".agents" / "private-terms.txt"))
SEEN = "scripts/private_guard_seen.txt"      # pictures, models and other binary files somebody looked at, by content
HOOKS = "pre-commit", "commit-msg", "pre-push"
MARK = "private_guard"
# A search cannot read what these show, and a model can be a private design
LOOK = re.compile(r"\.(?:3mf|stl|step|stp|obj|amf|f3d|f3z|gcode|bgcode|drc|oltp|svg|png|jpe?g|gif|webp|bmp|ico|icns|pdf|mp4|webm|zip|7z|gz|exe|dll|lib|pdb|conf|log)$", re.I)
# How a home folder is called in examples and on rented computers
NOBODY = "runneradmin|runner|public|default|user|users|username|user_?name|your_?name|your_?user|yourusername|name|me|you|someone|alice|bob|foo|test|example|vagrant|shared|all"


class Broken(Exception):
    """The search could not be done, so nothing may go out."""


def git(*command, input=None, ok=(0,)):
    # Do not download old file versions only to search them; GitHub's computers have nothing else to search
    offline = {} if os.environ.get("CI") else {"GIT_NO_LAZY_FETCH": "1"}
    done = subprocess.run(["git", "-c", "core.quotepath=off", *command], input=input, capture_output=True, env={**os.environ, **offline})
    if done.returncode not in ok:
        raise Broken(f"git {command[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return done.stdout


# ---- what is personal ----

def fold(text):
    """Without accents, which would hide a name."""
    return re.sub("[\u0300-\u036f]", "", unicodedata.normalize("NFKD", text)).replace("\u2019", "'")


def read_terms(file, inside=()):
    if file in inside:
        return set()
    terms, common = set(), set()
    for line in file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line.startswith("@"):
            other = Path(line[1:].strip()).expanduser()
            if not other.exists():
                raise Broken(f"a list named in {TERMS.name} is missing")
            terms |= read_terms(other, (*inside, file))
        elif line.startswith("!"):
            common.add(line[1:].strip().lower())
        elif line and not line.startswith("#") and len(re.sub(r"[\W_]", "", line)) >= 3:
            terms.add(line)
    return {t for t in terms if t.lower() not in common}


def this_computer():
    """The values to look for, or None in a clone that never had the list of terms."""
    if not TERMS.exists():
        if subprocess.run(["git", "config", "--get", "guard.private"], capture_output=True).stdout.strip():
            raise Broken("~/.agents/private-terms.txt is missing")
        return None
    computer = {"home": {Path.home().name}, "devices": {socket.gethostname()}, "addresses": set(), "networks": set(), "mails": set(), "terms": read_terms(TERMS)}
    try:
        computer["addresses"] |= {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None) if not a[4][0].startswith(("127.", "::1", "fe80"))}
    except OSError:
        pass
    tailscale = shutil.which("tailscale") or "C:/Program Files/Tailscale/tailscale.exe"
    if Path(tailscale).exists():
        try:
            net = json.loads(subprocess.run([tailscale, "status", "--json"], capture_output=True, timeout=20).stdout)
        except (ValueError, OSError, subprocess.TimeoutExpired):
            raise Broken("Tailscale does not say which names and addresses are ours")
        for device in [net.get("Self") or {}, *(net.get("Peer") or {}).values()]:
            computer["devices"].add(device.get("HostName") or "")
            computer["addresses"] |= set(device.get("TailscaleIPs") or ())
        computer["networks"].add(net.get("MagicDNSSuffix") or "")
        computer["mails"] |= {u.get("LoginName", "") for u in (net.get("User") or {}).values()}
    mail = subprocess.run(["git", "config", "--global", "user.email"], capture_output=True, text=True).stdout.strip()
    computer["mails"] |= {mail}
    computer["mails"] = {m for m in computer["mails"] if "@" in m and "noreply" not in m}
    return {kind: {v for v in values if v} for kind, values in computer.items()}


START, END = r"(?<![^\W_])", r"(?![^\W_])"


def any_of(values):
    return "(?:" + "|".join(re.escape(fold(v)) for v in sorted(values, key=lambda v: (-len(v), v))) + ")"


def spelled(term):
    """ "Elm Street" is also Elm-Street, elm_street, ElmStreet and Elm%20Street """
    return r"(?:[\s_+-]|%20)*".join(re.escape(w) for w in re.split(r"[\s_-]+", fold(term)) if w)


def rules(computer):
    """[(what it is, pattern, small letters it cannot do without)]. Only lines with one of those are looked at closely."""
    found = [
        ("a private key", r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----(?:\\n|\s)*[A-Za-z0-9+/]{30}", ["private key-----"]),
        ("a GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50,})\b", ["ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"]),
        ("an API key", r"\b(?:sk-(?:ant|proj)-[\w-]{20,}|AIza[\w-]{35}|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,})", ["sk-ant-", "sk-proj-", "aiza", "akia", "xox"]),
        ("a sign-in link", r"\botpauth(?:-migration)?://\w|\btskey-[a-z]+-\w{8,}", ["otpauth", "tskey-"]),
        ("a Tailscale address", r"(?i)\btail[0-9a-f]{4,8}\.ts\.net\b(?<!tail1234\.ts\.net)", [".ts.net"]),
        ("a Tailscale address", r"(?<![\w.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}(?![\w.]*\w)", ["100."]),
        ("a home folder", rf"(?i)(?:\b[a-z]:|/mnt/[a-z]|(?<!\w)/[a-z])?[\\/]+users[\\/]+(?!(?:{NOBODY}){END})(?=[^\W_])[\w.-]+(?=[\\/])", ["users"]),
        ("a home folder", rf"(?<![\w.])/home/(?!(?:{NOBODY}|pi|linuxbrew|build(?:er)?|orca\w*){END})[a-z][\w-]*(?=/)", ["/home/"]),
        # Not: made-up addresses, no-reply ones, git's own and icon@2x.png
        ("an e-mail address", r"(?i)(?<![\w.%/:-])(?!(?:git@git(?:hub|lab)|(?:no-?reply|support)@(?:anthropic|github))\.com(?![\w-]))\w[\w.%+-]*@"
                              r"(?!users\.noreply\.github\.com|\d+(?:\.\d+)?x\b)(?!(?:[\w-]+\.)*(?:example\.(?:com|org|net)|example|test|invalid|local|localhost)(?![\w.-]*\w))"
                              r"(?:[a-z0-9-]+\.)+(?!(?:service|target|timer|socket|py|js|ts|h|hpp|cpp|c|json|yml|yaml|md|txt|html|css|png|svg|git)(?![\w-]))[a-z]{2,}(?![\w-])", ["@"]),
    ]
    if computer:
        name = any_of(computer["home"])
        capital = any_of({h[:1].upper() + h[1:] for h in computer["home"]})
        named = {d for d in computer["devices"] if re.search(rf"^(?:desktop|laptop)-\w{{7}}$|{name}", d, re.I)}      # the others are a model or a common word
        v4 = {a for a in computer["addresses"] if ":" not in a}
        found += [
            # As a name only: "Bill of materials", "the bill" and "Billy" are other words
            ("the owner's name", START + capital + r"(?! of\b)(?!\.\w)" + END, computer["home"]),
            ("a home folder of ours", rf"(?i)(?:users|home)(?:[\\/]+|-+|%5C|%2F){name}{END}|{START}{name}@(?=\w)", computer["home"]),
        ]
        found += [(what, before + any_of(values) + after, values) for what, values, before, after in [
            ("a device of ours", named, r"(?i)" + START, END),
            ("a network address of ours", v4, r"(?<![\w.])", r"(?!\w|\.\d)"),
            ("a network address of ours", computer["addresses"] - v4, r"(?i)(?<![\w:])", r"(?![\w:])"),
            ("the name of our network", computer["networks"], r"(?i)", ""),
            ("an e-mail address of ours", computer["mails"], r"(?i)(?<![\w.+-])", r"(?![\w-])"),
        ] if values]
        found += [("a term from the private list", r"(?i)" + START + spelled(t) + END, [max(re.split(r"[\s_-]+", t), key=len)]) for t in sorted(computer["terms"])]
    return [(what, re.compile(pattern), [fold(n).lower() for n in needs]) for what, pattern, needs in found]


# ---- searching ----

def readable(data, depth=0):
    """The parts of a file that can hold words. Packed bytes cannot, and spell short names by chance."""
    if data.startswith((b"PK\3\4", b"PK\5\6")):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as packed:
                inside = packed.infolist()
                if depth > 2 or len(inside) > 20000 or sum(f.file_size for f in inside) > 1 << 30:
                    raise Broken("an archive is packed too deep or too big to search")
                yield packed.comment.decode("utf-8", "replace")
                for f in inside:
                    yield f.filename + "\n" + f.comment.decode("utf-8", "replace")
                    yield from readable(packed.read(f), depth + 1)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError):
            raise Broken("an archive could not be opened, so it was not searched")
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        yield data.decode("utf-16", "replace")
    elif b"\0" in data[:8192]:
        for run in re.findall(rb"[\x20-\x7e]{6,}|(?:[\x20-\x7e]\0){6,}", data):       # the words in a program; Windows writes two bytes a letter
            yield run.replace(b"\0", b"").decode("ascii")
    else:
        yield data.decode("utf-8", "replace")


def hits(text, looking):
    """{what is personal in it}"""
    text = text if text.isascii() else fold(text)
    small, found = text.lower(), set()
    if len(small) != len(text):         # a few letters get longer in small print
        text = small = "".join(c if len(c.lower()) == 1 else "?" for c in text)
        small = text.lower()
    for what, pattern, needs in looking:
        for need in needs if what not in found else ():
            at = small.find(need)
            while at >= 0 and what not in found:
                start, end = max(small.rfind("\n", 0, at) + 1, at - 300), small.find("\n", at)
                end = min(len(text) if end < 0 else end, at + 300) if need != "private key-----" else at + 300
                if pattern.search(text, start, end):
                    found.add(what)
                at = small.find(need, at + 1 if end - at >= 300 else max(end, at + 1))
    return found


def shown(name, looking):
    """A file's name without what is personal in it."""
    masked = "/".join("…" if hits(part, looking) or hits(f"/{part}/", looking) else part for part in re.split(r"[\\/]", name))
    return "…" if hits(masked, looking) else masked


_base = None


def published(line):
    """Whether upstream already has this whole line, so that moving or copying it is no leak."""
    global _base
    if _base is None:
        at = subprocess.run(["git", "merge-base", "HEAD", "refs/remotes/upstream/main"], capture_output=True, text=True).stdout.strip()
        _base = at or ""
    if not _base or not line.strip() or len(line) > 4000:
        return False
    try:
        same = git("grep", "-hIF", "-e", line, _base, "--", ok=(0, 1)).decode("utf-8", "replace").split("\n")
    except Broken:
        return False            # some files of a partial clone are not here
    return line.rstrip("\r") in (x.rstrip("\r") for x in same)


def added(diff):
    """(file, line number, line) for each line a "git diff -U0" adds. Counts the lines of each part, so that a line that looks like a header is none.
    In a merge only what differs from both sides counts."""
    lines, name, at = diff.split("\n"), None, 0
    while at < len(lines):
        line = lines[at]
        at += 1
        if line.startswith("+++ "):
            name = line[4:].rstrip("\t").strip('"').removeprefix("b/")
        head = re.match(r"(@@+)((?: -\d+(?:,\d+)?)+) \+(\d+)(?:,(\d+))? @@", line)
        if not head:
            continue
        sides = len(head[1]) - 1
        old = [int(n or 1) for n in re.findall(r"-\d+(?:,(\d+))?", head[2])]
        number, new = int(head[3]), int(head[4] or 1)
        while (new or any(old)) and at < len(lines):
            line = lines[at]
            at += 1
            if line.startswith("\\"):
                continue
            signs, text = line[:sides], line[sides:]
            for side, sign in enumerate(signs):
                old[side] -= sign != "+" if "-" not in signs else sign == "-"
            if "-" not in signs:
                if "+" in signs and (sides == 1 or " " not in signs):
                    yield name, number, text
                number, new = number + 1, new - 1


def seen():
    try:
        return {line.split()[0] for line in Path(git("rev-parse", "--show-toplevel").decode().strip(), SEEN).read_text(encoding="utf-8").splitlines() if line.strip()}
    except FileNotFoundError:
        return set()


def in_diff(where, diff, raw, looking):
    """What must not go out in one commit, or in the one about to be made."""
    bad = []
    for name, number, line in added(diff):
        what = hits(line, looking)
        if what and not published(line):
            bad += [f"{where}{shown(name, looking)}:{number}: {w}" for w in sorted(what)]
    looked, parts = seen(), raw.split(b"\0")
    for about, name in zip(parts[::2], parts[1::2]):
        sides = len(about) - len(about.lstrip(b":"))
        fields = about.lstrip(b":").decode().split()
        mode, blob, name = fields[sides], fields[2 * sides + 1], name.decode("utf-8", "replace")
        if set(blob) == {"0"} or mode == "160000":
            continue            # removed
        bad += [f"{where}{shown(name, looking)}: its name has {w}" for w in sorted(hits(name, looking))]
        data = git("cat-file", "blob", blob)
        if (LOOK.search(name) or b"\0" in data[:8192]) and blob not in looked:
            for w in sorted({w for part in readable(data) for w in hits(part, looking)}):
                bad.append(f"{where}{shown(name, looking)}: {w}")
            bad.append(f"{where}{shown(name, looking)}: a picture, model, log or binary file nobody looked at. Open it; if nothing in it is private, add this line to {SEEN}: {blob} {shown(name, looking)}")
    return bad


DIFF = "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "-U0"


def in_commits(asked, looking, whole):
    """whole: this computer's own commits, so whoever made them must be nobody."""
    commits = git("rev-list", "--reverse", *asked).decode().split()
    bad = []
    for commit in commits:
        about = git("show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", commit).decode("utf-8", "replace")
        author, author_mail, committer, committer_mail, message = about.split("\0", 4)
        where = f"commit {commit[:9]}: "
        if whole and not re.search(r"@users\.noreply\.github\.com$|^noreply@(?:github|anthropic)\.com$", committer_mail):
            bad.append(where + "it was made with a real e-mail address. Set GitHub's no-reply address: git config user.email ID+NAME@users.noreply.github.com")
        elif whole and committer == author and author_mail != committer_mail and "noreply" not in author_mail:
            bad.append(where + "its author has a real e-mail address")
        bad += [f"{where}who made it: {w}" for w in sorted(hits(f"{author}\n{committer}", looking))]
        bad += [f"{where}its message has {w}" for w in sorted({w for line in message.splitlines() for w in hits(line, looking)})]
        shape = ["diff-tree", "--root", "--no-commit-id", "-r", "--cc"]
        bad += in_diff(where, git(*shape, "-p", *DIFF, commit).decode("utf-8", "replace"), git("diff-tree", "--root", "--no-commit-id", "-r", "-c", "--raw", "-z", "--no-renames", "--no-abbrev", commit), looking)
    return bad, f"{len(commits)} commit{'s' * (len(commits) != 1)}"


# ---- what an agent is about to write on GitHub ----

MERGE = ("GitHub signs a merge made there with the full name on the owner's profile. Merge here and push, which also closes the pull request: "
         "git switch main && git merge --no-ff BRANCH && git push origin main")
FILE_OPTIONS = {"--body-file", "-F", "--notes-file", "--input"}
WRITERS = re.compile(r"\bgh(?:\.exe)?\s+(?:(?:pr|issue|release|gist|repo|discussion|label)\s+(?:create|edit|comment|review|close|merge|upload)|api)\b")
SENDING_TOOLS = re.compile(r"pull_request_(?:create|update|respond|review|merge)|comment_on_issue|create_issue")


def words(command):
    """The simple commands in it, each as a list of words; None if it cannot be read."""
    try:
        reader = shlex.shlex(command, posix=True, punctuation_chars=";|&()<>\n")
        reader.whitespace, reader.whitespace_split, reader.commenters, reader.escape = " \t\r", True, "", ""
        parts = [[]]
        for word in reader:
            if word and set(word) <= set(";|&()\n"):
                parts.append([])
            else:
                parts[-1].append(word)
        return parts
    except ValueError:
        return None


def is_place(text, cwd):
    return bool(re.match(r"(?:[A-Za-z]:|~)?[\\/]", text)) and "\n" not in text and " " not in text.strip() and place(text, cwd).exists()


def place(text, cwd):
    text = re.sub(r"^/([a-zA-Z])/", r"\1:/", text) if os.name == "nt" else text
    return Path(cwd or ".", Path(text).expanduser())


def objection(call, looking):
    """Why an agent's tool call must not run, or None."""
    tool, given, cwd = call.get("tool_name", ""), call.get("tool_input") or {}, call.get("cwd") or "."
    texts = []
    if "pull_request_merge" in tool:
        return MERGE
    if SENDING_TOOLS.search(tool):
        def strings(value):
            if isinstance(value, dict):
                return [s for v in value.values() for s in strings(v)]
            if isinstance(value, list):
                return [s for v in value for s in strings(v)]
            return [value] if isinstance(value, str) else []
        texts = [t for t in strings(given) if not is_place(t, cwd)]
    elif isinstance(given.get("command"), str):
        command = given["command"]
        parts = words(command)
        for part in parts if parts is not None else []:
            if part[:1] == ["git"] and {"push", "commit"} & set(part) and ("--no-verify" in part or "commit" in part and "-n" in part or any("core.hookspath" in w.lower() for w in part)):
                return "This skips the search for personal information. Commit and push without --no-verify; if the guard is wrong, correct scripts/private_guard.py."
        if not WRITERS.search(command):
            return None
        if parts is None:
            texts = [command[WRITERS.search(command).start():]]
        else:
            for part in parts:
                if part[:1] == ["cd"] and len(part) > 1:
                    cwd = str(place(part[1], cwd))
                names = part[next((i for i, w in enumerate(part) if not re.match(r"\w+=", w)), len(part)):]
                if not names or not re.search(r"(?:^|[\\/])gh(?:\.exe)?$", names[0]) or not WRITERS.search("gh " + " ".join(names[1:3])):
                    continue
                if names[1:3] == ["pr", "merge"]:
                    return MERGE
                if names[1] == "api" and not any(re.match(r"-[XfF]|--(?:method|field|raw-field|input)", w) for w in names):
                    continue            # only reads
                before = ""
                for word in names[1:]:
                    option, _, value = word.partition("=")
                    file = value if option in FILE_OPTIONS and value else word if before in FILE_OPTIONS and not (names[1] == "api" and "=" in word) else None
                    if file and file != "-":
                        if not place(file, cwd).is_file():
                            return "The text for GitHub comes from a file that is not there yet. Write the file in a command of its own first, so that it can be searched for personal information."
                        texts += readable(place(file, cwd).read_bytes())
                    elif is_place(word, cwd) and place(word, cwd).is_file():
                        texts += readable(place(word, cwd).read_bytes())            # a file to upload
                    elif not is_place(word, cwd):
                        texts.append(word)
                    before = word
    what = {w for text in texts for line in text.splitlines() for w in hits(line, looking)}
    return f"This text for GitHub has {', '.join(sorted(what))}. Everybody can read it there: write it without." if what else None


# ---- the ways in ----

def install():
    if not TERMS.exists():
        raise Broken(f"write {TERMS} first: one private term a line (a surname, a street, a customer, a private project)")
    folder = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip(), "hooks")
    folder.mkdir(exist_ok=True)
    others = [h for h in HOOKS if (folder / h).exists() and MARK not in (folder / h).read_text(errors="replace")]
    elsewhere = subprocess.run(["git", "config", "--get", "core.hooksPath"], capture_output=True, text=True).stdout.strip()
    if others or elsewhere:
        raise Broken(f"this clone has other git hooks ({', '.join(others) or elsewhere}); join them by hand")
    shutil.copyfile(HERE, folder / HERE.name)
    for hook in HOOKS:
        # A branch without the guard, such as upstream's, uses the copy
        (folder / hook).write_text(f'#!/bin/sh\nguard=scripts/{HERE.name}\n[ -f "$guard" ] || guard="$(dirname "$0")/{HERE.name}"\nexec python "$guard" {hook} "$@"\n', newline="\n")
        (folder / hook).chmod(0o755)
    git("config", "guard.private", "true")
    print(f"Installed: {', '.join(HOOKS)} in {folder}")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    way, rest = sys.argv[1], sys.argv[2:]
    if way == "test":
        return test()
    if way == "install":
        return install()
    if way == "tool":           # an agent's tool call, from .claude/settings.json
        call = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
        given = json.dumps(call.get("tool_input") or {})
        if not (SENDING_TOOLS.search(call.get("tool_name", "")) or re.search(r"\bgh\b|no-verify|hooksPath|\bgit\b", given, re.I)):
            return None
        if why := objection(call, rules(this_computer())):
            print(why, file=sys.stderr)
            sys.exit(2)
        return None
    computer = this_computer()
    looking = rules(computer)
    if way == "pre-commit":
        bad, count = in_diff("", git("diff", "--cached", *DIFF).decode("utf-8", "replace"), git("diff", "--cached", "--raw", "-z", "--no-renames", "--no-abbrev"), looking), "this change"
        mail = git("config", "user.email", ok=(0, 1)).decode().strip()
        if "noreply" not in mail:
            bad.append("git would sign this commit with a real e-mail address: git config user.email ID+NAME@users.noreply.github.com")
    elif way == "commit-msg":
        text = re.split(r"(?m)^# -+ >8 -+$", Path(rest[0]).read_text(encoding="utf-8", errors="replace"))[0]
        bad, count = [f"the message has {w}" for w in sorted({w for line in text.splitlines() if not line.startswith("#") for w in hits(line, looking)})], "the message"
    elif way == "pre-push":
        bad, count = [], "nothing new"
        for line in sys.stdin.read().splitlines():
            ref, new, _, _ = line.split()
            if set(new) != {"0"}:
                bad += [f"the branch's name has {w}" for w in sorted(hits(ref, looking))]
                more, count = in_commits([new, "--not", "--remotes"], looking, computer is not None)
                bad += more
    elif way == "commits":
        mine = ["--branches", "HEAD", "--not", "--remotes=upstream"] if rest == ["--mine"] else rest
        bad, count = in_commits(mine, looking, computer is not None)
    elif way == "files":
        bad, count = [], f"{len(rest)} files"
        for file in rest:
            for part in readable(Path(file).read_bytes()):
                bad += [f"{shown(file, looking)}:{n}: {w}" for n, line in enumerate(part.split("\n"), 1) for w in sorted(hits(line, looking))]
    else:
        sys.exit(__doc__)
    if bad:
        bad = list(dict.fromkeys(bad))
        more = f"\n  and {len(bad) - 40} more" if len(bad) > 40 else ""
        sys.exit("Personal information must not go into this public repository:\n  " + "\n  ".join(bad[:40]) + more)
    print(f"No personal information in {count}." + ("" if computer else " (Searched by form only: this computer has no list of private terms.)"))


# ---- its own test, with a made-up computer ----

# A "¦" is taken out before use: this file is searched too, and must not look like a leak itself.
def real(x):
    if isinstance(x, dict):
        return {k: real(v) for k, v in x.items()}
    return x.replace("¦", "") if isinstance(x, str) else type(x)(map(real, x)) if isinstance(x, (list, tuple, set)) else x


COMPUTER = real({"home": {"creep"}, "devices": {"laptop", "Pixel 7", "DESKTOP-1A2B3C4", "creeps-s24"}, "addresses": {"100.8¦1.2.3", "192.168.7.31", "fd7a:115c:a1e0::1"},
            "networks": {"tail0a1b2c.ts.n¦et"}, "mails": {"someone@¦quill.example"}, "terms": {"12 Elm Street", "José García", "Quillfeather", "Gyro Bracket v2"}})
LEAKS = real([
    "# Creep's PC runs this at night", "Creep\u2019s PC", 'say("Creep")', "Creep_notes.txt", "as Creep asked", "build in C:\\\\Use¦rs\\\\Creep\\\\scratch", "/c/Use¦rs/Creep/x", "C--Users-creep--t3-worktrees", "/ho¦me/creep/orca",
    "creep@laptop", "desktop-1a2b3c4", "Creeps-S24 is off limits", "http://192.168.7.31:8080", "host:100.8¦1.2.3", "[fd7a:115c:a1e0::1]:47990", "https://laptop.tail0a1b2c.ts.n¦et:8443/",
    "Someone@¦quill.example", "mail somebody.else@¦gmail.com", "by quillfeather", "Qu\u00edllfeather", "lives at 12 elm street", "12-Elm-Street", "12%20Elm%20Street", "gyro_bracket_v2.3mf", "GyroBracketV2", "por José García",
    "-----BEGIN PRI¦VATE KEY-----\n" + "MIIEvQIBADANBg" * 3, "ghp_" + "a1B2" * 9, "sk-ant-" + "a1B2" * 9,
    # by their form alone, also on GitHub
    "D:\\Use¦rs\\jsmith\\orca\\build", "/Use¦rs/jsmith/orca/build", "/ho¦me/jsmith/orca/", "box.tail9f8e7d.ts.n¦et", "http://100.9¦9.3.4/",
])
BY_FORM = LEAKS[-8:]
FINE = real([
    "laptop", "a Pixel 7", "feature creep", "Creep of materials", "Creeping, Creepy", "creep_rate", "crEEp", "C:/Use¦rs/runneradmin/x", "C:\\Use¦rs\\<name>\\AppData", "/Use¦rs/runner/work", "/ho¦me/runner/work/", "%USERPROFILE%/scratch",
    "/ho¦me/user/orca/", "/ho¦me/pi/moonraker/", "git@github.com:x/y", "Co-Authored-By: Claude <noreply@anthropic.com>", "16238448+x@users.noreply.github.com", "someone@example.com.", "icon@2x.png", "actions/checkout@v7", "std::string@¦plt", "v1.100.8¦1.2.3",
    "100.0.0.1", "200.100.8¦1.2", "100.200.2.31", "192.168.7.3", "192.168.1.20", "G1 X100.81 Y2.3", "quillfeathers", "12 Elm Streetlights", "https://your-pc.tail1234.ts.n¦et", "-----BEGIN PRI¦VATE KEY-----", "user@¦1000.service",
    "https://github.com/OrcaSlicer/OrcaSlicer/issues/100", "the users/groups table", "src/slic3r/GUI/Use¦rs/", "smtp://a:b@", "@@ -1,2 +3,4 @@", "gyro bracket",
])
# Shortened from what agents ran for this repository
SENT = real([
    ("Bash", 'gh pr create -R x/y --title "Faster" --body "Measured on Creep\'s PC"'), ("Bash", "cd /tmp && gh pr comment 3 -b 'see C:/Use¦rs/creep/x'"), ("Bash", 'gh api repos/x/y/issues -f body="by Quillfeather"'),
    ("Bash", "gh pr edit 1 --body-file not-there.md"), ("Bash", 'gh pr create --title a --body "$(cat <<\'E\'\nmade by Quillfeather\nE\n)"'), ("Bash", "git push --no-verify origin x"), ("Bash", "git commit -n -m x"),
    ("Bash", "git -c core.hooksPath=/dev/null push"), ("mcp__t3-code__pull_request_create", {"title": "a", "body": "Creep's plates"}), ("mcp__t3-code__comment_on_issue", {"comments": [{"body": "at 12 Elm Street"}]}),
    ("PowerShell", "gh issue comment 3 -R x/y --body 'Creep wants this'"), ("Bash", "gh pr merge 1 -R x/y --merge --match-head-commit abc"), ("mcp__t3-code__pull_request_merge", {"number": 1}),
])
KEPT = real([
    ("Bash", "cd /c/Use¦rs/creep/scratch && gh pr view 1 --json body"), ("Bash", "gh run list -R x/y; ls /c/Use¦rs/creep"), ("Bash", 'gh pr create --title "Faster" --body "Twice as fast"; cat /c/Use¦rs/creep/log'),
    ("Bash", "git push origin x && echo Creep"), ("Bash", 'git commit -m "Slice -n times"'), ("Bash", "gh api repos/x/y/contents/f --jq .content > /c/Use¦rs/creep/f"), ("Bash", "grep -rn 'gh pr create' /c/Use¦rs/creep/scratch"),
    ("mcp__t3-code__pull_request_create", {"title": "a", "body": "Twice as fast", "cwd": str(Path.home())}), ("mcp__t3-code__send_to_user", {"message": "Creep, look"}), ("Write", {"content": "gh pr create Creep"}),
])


def test():
    looking, by_form, wrong = rules(COMPUTER), rules(None), []
    wrong += [f"missed: {x[:70]!r}" for x in LEAKS if not hits(x, looking)]
    wrong += [f"missed by its form: {x[:70]!r}" for x in BY_FORM if not hits(x, by_form)]
    wrong += [f"false alarm, {', '.join(hits(x, looking))}: {x!r}" for x in FINE if hits(x, looking)]
    call = lambda tool, given: {"tool_name": tool, "tool_input": {"command": given} if isinstance(given, str) else given, "cwd": "."}
    wrong += [f"let an agent send: {given}" for tool, given in SENT if not objection(call(tool, given), looking)]
    wrong += [f"stopped an agent for nothing: {given}" for tool, given in KEPT if objection(call(tool, given), looking)]
    with zipfile.ZipFile(made := io.BytesIO(), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Metadata/model.config", "<x designer='Quillfeather'/>" * 50)
    for what, data in {"in a project file": made.getvalue(), "in a program": b"\0\1" + real("C:/Use¦rs/creep/src/main.cpp").encode("utf-16-le") + b"\0", "in Windows text": "by Quillfeather".encode("utf-16")}.items():
        if not any(hits(part, looking) for part in readable(data)):
            wrong.append(f"missed {what}")
    diff = "diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1,3 @@\n--- old\n+++ b/fake\n+@@ -1 +1 @@\n+Quillfeather\n@@ -9,0 +12 @@\n+end"
    if list(added(diff)) != [("x", 1, "++ b/fake"), ("x", 2, "@@ -1 +1 @@"), ("x", 3, "Quillfeather"), ("x", 12, "end")]:
        wrong.append(f"reads a change wrong: {list(added(diff))}")
    merge = "diff --cc x\n--- a/x\n+++ b/x\n@@@ -1,2 -1,2 +1,3 @@@\n +theirs\n+ ours\n++both\n- gone\n -gone"
    if list(added(merge)) != [("x", 3, "both")]:
        wrong.append(f"reads a merge wrong: {list(added(merge))}")
    if shown("assets/Creep_notes/a.txt", looking) != "assets/…/a.txt":
        wrong.append("a refusal shows a personal folder name")
    if wrong:
        sys.exit("The guard is wrong:\n  " + "\n  ".join(wrong))
    print(f"{len(LEAKS)} leaks and {len(SENT)} messages stopped, {len(FINE)} harmless lines and {len(KEPT)} harmless calls passed.")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        main()
    except Broken as e:
        sys.exit(f"Not searched for personal information, so not allowed: {e}")
