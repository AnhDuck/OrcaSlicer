"""Keeps personal information out of this public repository: names, home folders, e-mail addresses, devices, network addresses,
passwords and private print projects.

  python scripts/private_guard.py install       # once per clone: git then asks here before every commit and push
  python scripts/private_guard.py commits REV…  # search these commits, given as for git rev-list; "--mine" for all that are not upstream's
  python scripts/private_guard.py files FILE…   # search files, also inside a .zip or .3mf
  python scripts/private_guard.py gh ARGS…      # like gh, but searches the texts and files first. The only way for agents to write on GitHub
  python scripts/private_guard.py test          # real leaks and real false alarms

What is personal is read from this computer and from ~/.agents/private-terms.txt, and is never shown or stored here. In that file each line
is one term, "@FILE" reads the terms of another file, "!TERM" takes one of those out again (a filament brand that is also a supplier) and "#"
starts a comment. Without it (on GitHub, or in someone else's clone) only what
looks personal by its form is found. Only what our own commits add is searched: a line that upstream already published is left alone.
A wrong hit? Make the rule exact and add the case to FINE. There is no way to skip a file or a line.
"""
import functools
import glob
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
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

def fold(text, only_names=False):
    """Without accents, which would hide a name. Without its accents, a common word can equal a name, as in Vietnamese: those start small."""
    if only_names:
        text = re.sub(r"[^\W\d_]+", lambda word: word[0] if word[0][0].islower() else fold(word[0]), unicodedata.normalize("NFKC", text))
        return text.replace("\u2019", "'")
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


ANY_MAIL = "an e-mail address"
START, END = r"(?<![^\W_])", r"(?![^\W_])"


def forms(value):
    """Without its accents and with them: fold() leaves them on small words."""
    return list(dict.fromkeys([fold(value), unicodedata.normalize("NFKC", value).replace("\u2019", "'")]))


def any_of(values):
    return "(?:" + "|".join(re.escape(f) for v in sorted(values, key=lambda v: (-len(v), v)) for f in forms(v)) + ")"


def spelled(term):
    """ "Elm Street" is also Elm-Street, elm_street, ElmStreet and Elm%20Street """
    return r"(?:[\s_+-]|%20)*".join(any_of({w}) for w in re.split(r"[\s_-]+", term) if w)


def rules(computer):
    """[(what it is, pattern, small letters it cannot do without)]. Only lines with one of those are looked at closely."""
    found = [
        ("a private key", r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----(?:\\n|\s)*[A-Za-z0-9+/]{30}", ["private key-----"]),
        ("a GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50,})\b", ["ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"]),
        ("an API key", r"\b(?:sk-(?:ant|proj)-[\w-]{20,}|AIza[\w-]{35}|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,})", ["sk-ant-", "sk-proj-", "aiza", "akia", "xox"]),
        ("a sign-in link", r"\botpauth(?:-migration)?://\w|\btskey-[a-z]+-\w{8,}", ["otpauth", "tskey-"]),
        ("a Tailscale address", r"(?i)\btail[0-9a-f]{4,8}\.ts\.net\b(?<!tail1234\.ts\.net)", [".ts.net"]),
        ("a Tailscale address", r"(?<![\w.])100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}(?![\w.]*\w)", ["100."]),
        ("a home folder", rf"(?:(?i:\b[a-z]:|/mnt/[a-z]|(?<![\w.])/[a-z])[\\/]+(?i:users)|(?<![\w.)}}>*-])/Users)[\\/]+(?!(?i:{NOBODY}){END})(?=[^\W_])[\w.-]+(?=[\\/])", ["users"]),
        ("a home folder", rf"(?<![\w.])/home/(?!(?:{NOBODY}|pi|linuxbrew|build(?:er)?|orca\w*){END})[a-z][\w-]*(?=/)", ["/home/"]),
        # Not: made-up addresses, no-reply ones, git's own and icon@2x.png
        (ANY_MAIL, r"(?i)(?<![\w.%/:-])(?!(?:git@git(?:hub|lab)|(?:no-?reply|support)@(?:anthropic|github))\.com(?![\w-]))\w[\w.%+-]*@"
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
    return [(what, re.compile(pattern), [f.lower() for n in needs for f in forms(n)]) for what, pattern, needs in found]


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
    text = text if text.isascii() else fold(text, only_names=True)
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
    bad, block, last = [], [], None
    keys = [rule for rule in looking if rule[0] == "a private key"]        # the one thing that is only recognized over several lines
    for name, number, line in [*added(diff), (None, 0, "")]:
        if last != (name, number - 1):
            if hits("\n".join(block), keys):
                bad.append(f"{where}{shown(last[0], looking)}:{last[1]}: a private key")
            block = []
        block.append(line.rstrip("\r"))
        last = name, number
        what = hits(line, looking)
        if what and not published(line):
            bad += [f"{where}{shown(name, looking)}:{number}: {w}" for w in sorted(what)]
    looked, parts = seen(), raw.split(b"\0")
    for about, name in zip(parts[::2], parts[1::2]):
        sides = len(about) - len(about.lstrip(b":"))
        fields = about.lstrip(b":").decode().split()
        mode, blob, name = fields[sides], fields[2 * sides + 1], name.decode("utf-8", "replace")
        if set(blob) == {"0"}:
            continue            # removed
        bad += [f"{where}{shown(name, looking)}: its name has {w}" for w in sorted(hits(name, looking))]
        if mode == "160000":
            continue            # another repository
        data = git("cat-file", "blob", blob)
        if not (LOOK.search(name) or b"\0" in data[:8192]):
            continue
        bad += [f"{where}{shown(name, looking)}: {w}" for w in sorted({w for part in readable(data) for w in hits(part, looking)})]
        if blob not in looked:
            bad.append(f"{where}{shown(name, looking)}: a picture, model, log or binary file nobody looked at. Open it; if nothing in it is private, add this line to {SEEN}: {blob} {shown(name, looking)}")
    return bad


DIFF = "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "-U0"


def by_whom(where, names, mails, looking):
    """Someone else's name and address stay with their work. Ours must not be there, under whatever name."""
    exact = [rule for rule in looking if rule[0] != ANY_MAIL]
    bad = [f"{where}who made it: {w}" for w in sorted({w for x in (*names, *mails) for w in hits(x, exact)})]
    if any(name == names[-1] and not re.search(r"@users\.noreply\.github\.com$|^noreply@(?:github|anthropic)\.com$", mail) for name, mail in zip(names, mails)):
        bad.append(where + "it was made with a real e-mail address. Set GitHub's no-reply address: git config user.email ID+NAME@users.noreply.github.com")
    return bad


def in_commits(asked, looking):
    commits = git("rev-list", "--reverse", *asked).decode().split()
    bad = []
    for commit in commits:
        about = git("show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", commit).decode("utf-8", "replace")
        author, author_mail, committer, committer_mail, message = about.split("\0", 4)
        where = f"commit {commit[:9]}: "
        bad += by_whom(where, (author, committer), (author_mail, committer_mail), looking)
        bad += [f"{where}its message has {w}" for w in sorted(hits(message, looking))]
        shape = ["diff-tree", "--root", "--no-commit-id", "-r"]
        bad += in_diff(where, git(*shape, "--cc", "-p", *DIFF, commit).decode("utf-8", "replace"),
                       git(*shape, "-c", "--raw", "-z", "--no-renames", "--no-abbrev", commit), looking)
    return bad, f"{len(commits)} commit{'s' * (len(commits) != 1)}"


def in_push(remote, lines, looking):
    """What git is about to send, one "<our ref> <our object> <their ref> <their object>" a line."""
    bad, counts = [], []
    # Published already: the official project, and what this very remote has
    known = ["--not", "--remotes=upstream", *([f"--remotes={remote}"] if re.fullmatch(r"[\w.-]+", remote) else [])]
    for line in lines:
        _, new, theirs, _ = line.split()
        if set(new) == {"0"}:
            continue            # deleted there
        bad += [f"the name of the branch or tag has {w}" for w in sorted(hits(theirs, looking))]
        while git("cat-file", "-t", new).strip() == b"tag":
            head, _, message = git("cat-file", "tag", new).decode("utf-8", "replace").partition("\n\n")
            bad += [f"the tag's own name has {w}" for w in sorted(hits(re.search(r"^tag (.*)$", head, re.M)[1], looking))]
            tagger = re.search(r"^tagger (.*) <(.*)>", head, re.M)
            bad += by_whom("the tag: ", [tagger[1]], [tagger[2]], looking) if tagger else []
            bad += [f"the tag's description has {w}" for w in sorted(hits(message, looking))]
            new = head.split()[1]
        more, count = in_commits([new, *known], looking)
        bad += more
        counts.append(count)
    return bad, ", ".join(counts) or "nothing new"


# ---- writing on GitHub ----

MERGE = ("GitHub signs a merge or commit made there with the full name on the owner's profile. Make it here and push, which also closes the pull request: "
         "git switch main && git merge --no-ff BRANCH && git push origin main")
THROUGH = ("What goes on GitHub is searched for personal information first. Run the same command as: python scripts/private_guard.py gh … "
           "(all of gh's arguments work; one command a time)")
SKIPS = "This skips the search for personal information. Commit and push without it; if the guard is wrong, correct scripts/private_guard.py."
WRITES = {"pr": {"create", "new", "edit", "comment", "review", "close", "reopen", "merge", "update-branch", "revert"}, "issue": {"create", "new", "edit", "comment", "close", "reopen"},
          "release": {"create", "new", "edit", "upload"}, "gist": {"create", "new", "edit", "rename"}, "repo": {"create", "new", "edit", "rename"},
          "discussion": {"create", "comment", "edit"}, "label": {"create", "edit"}, "project": {"create", "edit", "item-create", "item-edit"}}
SIGNED = "pr merge", "pr update-branch", "pr revert"
SIGNED_PATH = re.compile(r"(?:https://api\.github\.com)?/?repos/\S+?/(?:pulls/[^/\s]+/(?:merge|update-branch)|merges|contents/\S+|git/commits)$")
SIGNED_QUERY = re.compile(r"\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch|updatePullRequestBranch|revertPullRequest|createCommitOnBranch)\b")
# Options with a value that is not a file to upload
WITH_TEXT = {"release": {"-t", "--title", "-n", "--notes", "--target", "--discussion-category", "--notes-start-tag", "-R", "--repo"},
             "gist": {"-d", "--desc", "-f", "--filename", "-r", "--remove"}}
UPLOADS = "release create", "release new", "release upload", "gist create", "gist new", "gist edit"
SENDING_TOOLS = re.compile(r"^mcp__t3[-_]code__(?:pull_request_(?:create|update|respond|review|merge)|comment_on_issue|create_issue)$")
LOCAL = {"cwd", "environmentId", "threadId", "projectId", "repository", "host"}       # what a tool does not publish


def gh_writes(args):
    """"pr comment", "api" and so on, or None if these arguments of gh only read."""
    rest, skip = [], False
    if "--help" in args:
        return None
    for word in args:
        if skip or word.startswith("-"):
            skip = not skip and word in ("-R", "--repo", "--hostname")
        else:
            rest.append(word)
    if not rest:
        return None
    if rest[0] == "api":
        method = next((m[1] or after for word, after in zip(args, [*args[1:], ""]) if (m := re.fullmatch(r"(?:-i?X|--method)=?(\w*)", word))), None)
        sends = any(option for option, _ in pieces(args, "api"))
        return "api" if (method or ("POST" if sends else "GET")).upper() not in ("GET", "HEAD") else None
    return " ".join(rest[:2]) if len(rest) > 1 and rest[1] in WRITES.get(rest[0], ()) else None


def pieces(args, writes):
    """[(option, its value)] for the options that name a file or a field, however they are joined, ("text", value) for other options of an upload,
    and (None, word) for the rest."""
    takes = {"-f", "-F", "--field", "--raw-field", "--input"} if writes == "api" else {"-F", "--body-file", "--notes-file", "-T", "--template"}
    switches = {"api": "i", "pr review": "acr"}.get(writes, "defw")          # may stand before another letter, as in -dF FILE
    words = iter(args)
    for word in words:
        short = re.match(rf"-[{switches}]*([fFT])=?(.*)$", word, re.S)
        if word in takes:
            yield word, next(words, "")
        elif word in WITH_TEXT.get(writes.split()[0], ()):
            yield "text", next(words, "")
        elif short and "-" + short[1] in takes:
            yield "-" + short[1], short[2] or next(words, "")
        elif joined := re.match(r"(--[\w-]+)=(.*)$", word, re.S):
            yield joined.groups() if joined[1] in takes else (None, word)
        else:
            yield None, word


def gh(args, looking, stdin):
    """Why these arguments must not go to GitHub, or None. They are what the shell made of the command, so nothing in them is still to be worked out."""
    writes = gh_writes(args)
    if not writes:
        return None
    if writes in SIGNED:
        return MERGE
    looking, what, texts, uploaded = looking(), set(), [], False

    def text(value):
        texts.append(value)
        what.update(hits(value, looking))

    def file(name, upload=False):
        if name != "-" and not Path(name).is_file():
            raise Broken(f"there is no file {shown(Path(name).name, looking)}")
        data = stdin() if name == "-" else Path(name).read_bytes()
        if upload:
            text(Path(name).name)
            blob = git("hash-object", "--stdin", input=data).decode().strip()
            if (LOOK.search(name) or b"\0" in data[:8192]) and blob not in seen():
                what.add(f"a picture, model, log or binary file nobody looked at. If nothing in it is private, add this line to {SEEN}: {blob} {shown(Path(name).name, looking)}")
        for part in readable(data):
            text(part)
        if writes == "api":
            try:
                said(json.loads(data))
            except ValueError:
                pass            # not JSON

    def said(value):
        """What JSON says: in its own spelling, a new line is a letter before the next word."""
        for part in [*value, *value.values()] if isinstance(value, dict) else value if isinstance(value, list) else ():
            said(part)
        if isinstance(value, str):
            text(value)

    for option, value in pieces(args, writes):
        if option in ("-f", "-F", "--field", "--raw-field") and writes == "api":
            name, _, given = value.partition("=")
            if given.startswith("@") and option in ("-F", "--field"):
                text(name)
                file(given[1:])
            else:
                text(value)
        elif option in ("-T", "--template") and not Path(value).is_file():
            text(value)         # the name of one that is in the repository
        elif option == "text":
            text(value)
        elif option:
            file(value)
        elif writes in UPLOADS and not value.startswith("-") and (
                found := [value] if Path(value).is_file() else [f for f in glob.glob(value.partition("#")[0]) if Path(f).is_file()]):
            text(value.partition("#")[2])
            for name in found:
                file(name, upload=True)
            uploaded = True
        elif writes == "api" and SIGNED_PATH.match(value.partition("?")[0]):
            return MERGE
        else:
            text(value)
            text(re.sub(r"^-\w=?", "", value))      # -bTEXT
    if writes in ("gist create", "gist new") and ("-" in args or not uploaded):
        file("-", upload=True)
    if writes == "api" and {"graphql", "/graphql"} & set(args) and any(SIGNED_QUERY.search(t) for t in texts):
        return MERGE
    return f"This has {'; '.join(sorted(what))}. Everybody can read it on GitHub: write it without." if what else None


COMMAND = re.compile(r"(?:^|[;&|({\n`]|\$[\w:]+\s*\+?=|\b(?:do|then|else|if|while|until|env|command|exec|time|nohup|return)\s|\btimeout\s+\S+\s|\bxargs\s+(?:-\S+\s+)*|!\s)"
                     r"\s*(?:\w+=\S*\s+)*&?\s*(?:\S*[\\/])?(git|gh)(?:\.exe)?(?=\s)([^;&|\n)`]*)", re.I)
RUNS = re.compile(r"(?:\b(?:ba|da|z)?sh(?:\.exe)?\s+(?:-\w+\s+)*-\w*c|\b(?:pwsh|powershell)(?:\.exe)?\s[^;|&\n]*-c(?:ommand)?|\beval)\s+$", re.I)


def unquoted(source, escape):
    """The shell command with each text in quotes cut to one word: what it says is not run. What is run from inside quotes, $(…) and sh -c "…", gets its own line."""
    runs = []

    def word(text, before):
        if RUNS.search(before[-200:]):
            runs.append(unquoted(text, escape))
        if program := re.search(r"[\\/](gh|git)(?:\.exe)?$", text, re.I):
            return program[1]
        return text if re.fullmatch(r"[\w.,:=/+@-]+", text) else "TEXT"

    def read(at, inside):
        """Up to the end, or to the bracket that closes $( """
        out, open_brackets = "", 0
        while at < len(source):
            c = source[at]
            if c == escape:
                out, at = out + source[at:at + 2], at + 2
            elif c == "'":
                end = source.find("'", at + 1)
                end = len(source) if end < 0 else end
                out, at = out + word(source[at + 1:end], out), end + 1
            elif c == '"':
                text, at = "", at + 1
                while at < len(source) and source[at] != '"':
                    if source.startswith("$(", at):
                        run, at = read(at + 2, True)
                        runs.append(run)
                        text += " "
                    else:
                        step = 2 if source[at] == escape else 1
                        text, at = text + source[at:at + step], at + step
                out, at = out + word(text, out), at + 1
            elif c == "#" and (not out or out[-1].isspace()):
                end = source.find("\n", at)
                at = len(source) if end < 0 else end
            elif c == ")" and inside and not open_brackets:
                return out, at + 1
            else:
                open_brackets += (c == "(") - (c == ")" and open_brackets > 0)
                out, at = out + c, at + 1
        return out, at

    return "\n".join([read(0, False)[0], *runs])


def commands(source, escape):
    """(git or gh, its words) for each call in a shell command."""
    source = re.sub(re.escape(escape) + r"\r?\n", " ", source)
    source = re.sub(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n(?:[\s\S]*?\n)??[ \t]*\2(?=[ \t]*(?:[\r\n)]|$))", r" \3 ", source)
    source = re.sub(r"@'\r?\n[\s\S]*?\n'@|@\"\r?\n[\s\S]*?\n\"@", " TEXT ", source)
    for m in COMMAND.finditer(unquoted(source, escape)):
        yield m[1].lower(), re.sub(r"\d?>>?\s*\S+", " ", m[2]).split()


def objection(call, looking):
    """Why an agent's tool call must not run, or None. looking() gives the rules, and is only asked if something is to be searched."""
    tool, given = call.get("tool_name", ""), call.get("tool_input") or {}
    if SENDING_TOOLS.search(tool):
        if tool.endswith("merge"):
            return MERGE

        def strings(value):
            if isinstance(value, dict):
                return [s for k, v in value.items() if k not in LOCAL for s in strings(v)]
            return [s for v in value for s in strings(v)] if isinstance(value, list) else [value] if isinstance(value, str) else []
        what = {w for text in strings(given) for w in hits(text, looking())}
        return f"This has {', '.join(sorted(what))}. Everybody can read it on GitHub: write it without." if what else None
    for program, args in commands(given["command"], "`" if tool == "PowerShell" else "\\") if isinstance(given.get("command"), str) else ():
        if program == "gh":
            if writes := gh_writes(args):
                return MERGE if writes in SIGNED else THROUGH
            continue
        skips = False
        while args and args[0].startswith("-"):          # git's own options, before the name of its command
            skips |= args[0] in ("-c", "--config-env") and "core.hookspath" in "".join(args[1:2]).lower()
            args = args[2 if args[0] in ("-c", "-C", "--git-dir", "--work-tree", "--config-env") else 1:]
        if args and args[0] in ("commit", "push", "merge", "am", "cherry-pick", "rebase") and (
                skips or "--no-verify" in args or args[0] == "commit" and any(re.match(r"-[^\W_mFCctuS]*n", w) for w in args)):
            return SKIPS
        if args[:1] == ["config"] and re.search(r"(?i)\bcore\.hookspath \S", " ".join(args)):         # with a value
            return SKIPS
    return None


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
    if way == "tool":           # an agent's tool call, from .claude/settings.json; 2 stops it
        try:
            why = objection(json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}"), functools.cache(lambda: rules(this_computer())))
        except Exception as e:
            why = f"Not searched for personal information, so not allowed: {e}"
        if why:
            print(why, file=sys.stderr)
            sys.exit(2)
        return None
    if way == "gh":
        given = []

        def stdin():
            if not given:
                given.append(b"" if sys.stdin.isatty() else sys.stdin.buffer.read())
            return given[0]
        if why := gh(rest, lambda: rules(this_computer()), stdin):
            sys.exit(why)
        sys.exit(subprocess.run([shutil.which("gh") or "gh", *rest], **({"input": given[0]} if given else {})).returncode)
    computer = this_computer()
    looking = rules(computer)
    if way == "pre-commit":
        copy = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip(), "hooks", HERE.name)
        if copy.exists() and copy.read_bytes() != HERE.read_bytes():
            shutil.copyfile(HERE, copy)         # for branches without this file
        bad, count = in_diff("", git("diff", "--cached", *DIFF).decode("utf-8", "replace"), git("diff", "--cached", "--raw", "-z", "--no-renames", "--no-abbrev"), looking), "this change"
        mail = git("config", "user.email", ok=(0, 1)).decode().strip()
        if "noreply" not in mail:
            bad.append("git would sign this commit with a real e-mail address: git config user.email ID+NAME@users.noreply.github.com")
    elif way == "commit-msg":
        text = re.split(r"(?m)^# -+ >8 -+$", Path(rest[0]).read_text(encoding="utf-8", errors="replace"))[0]
        bad, count = [f"the message has {w}" for w in sorted(hits(re.sub(r"(?m)^#.*$", "", text), looking))], "the message"
    elif way == "pre-push":
        bad, count = in_push(rest[0] if rest else "", sys.stdin.buffer.read().decode("utf-8", "replace").splitlines(), looking)
    elif way == "commits":
        mine = ["--branches", "HEAD", "--not", "--remotes=upstream"] if rest == ["--mine"] else rest
        bad, count = in_commits(mine, looking)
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
    "Someone@¦quill.example", "mail somebody.else@¦gmail.com", "by quillfeather", "jos\u00e9-garc\u00eda.txt", "jose garcia", "Jos\u00e9 garc\u00eda", "jos\u00e9 Garc\u00eda", "JOS\u00c9 GARC\u00cdA", "Qu\u00edllfeather", "lives at 12 elm street", "12-Elm-Street", "12%20Elm%20Street", "gyro_bracket_v2.3mf", "GyroBracketV2", "por José García",
    "-----BEGIN PRI¦VATE KEY-----\n" + "MIIEvQIBADANBg" * 3, "ghp_" + "a1B2" * 9, "sk-ant-" + "a1B2" * 9,
    # by their form alone, also on GitHub
    "D:\\Use¦rs\\jsmith\\orca\\build", "/Use¦rs/jsmith/orca/build", "/ho¦me/jsmith/orca/", "box.tail9f8e7d.ts.n¦et", "http://100.9¦9.3.4/",
])
BY_FORM = LEAKS[-8:]
FINE = real([
    "laptop", "a Pixel 7", "feature creep", "Creep of materials", "Creeping, Creepy", "creep_rate", "crEEp", "C:/Use¦rs/runneradmin/x", "C:\\Use¦rs\\<name>\\AppData", "/Use¦rs/runner/work", "/ho¦me/runner/work/", "%USERPROFILE%/scratch",
    "/ho¦me/user/orca/", "/ho¦me/pi/moonraker/", "git@github.com:x/y", "Co-Authored-By: Claude <noreply@anthropic.com>", "16238448+x@users.noreply.github.com", "someone@example.com.", "icon@2x.png", "actions/checkout@v7", "std::string@¦plt", "v1.100.8¦1.2.3",
    "100.0.0.1", "200.100.8¦1.2", "100.200.2.31", "192.168.7.3", "192.168.1.20", "G1 X100.81 Y2.3", "quillfeathers", "12 Elm Streetlights", "https://your-pc.tail1234.ts.n¦et", "-----BEGIN PRI¦VATE KEY-----", "user@¦1000.service",
    "https://github.com/OrcaSlicer/OrcaSlicer/issues/100", "the users/groups table", "v\u1eabn quillfe\u00e2ther", "[profile](https://github.com/users/octocat/projects/1)", "https://api.github.com/users/octocat/repos", "src/Users/Settings/foo.cpp", "GET /users/octocat/repos", "src/slic3r/GUI/Use¦rs/", "smtp://a:b@", "@@ -1,2 +3,4 @@", "gyro bracket",
])
# (tool, what it was given): shortened from what agents ran for this repository, and what a second pair of eyes got through
STOPPED = real([
    ("Bash", 'gh pr create -R x/y --title "Faster" --body "Measured"'), ("Bash", "cd /tmp && gh pr comment 3 -b 'x'"), ("Bash", "gh -R x/y pr comment 1 -b x"), ("Bash", "gh -R x/y pr merge 1 --merge"),
    ("PowerShell", "GH pr comment 1 -b x"), ("Bash", "gh pr create --title ok --body \\\n  'x'"), ("Bash", 'msg=x; gh issue comment 1 -b "$msg"'), ("Bash", "gh pr comment 1 -F - <<EOF\nx\nEOF"),
    ("PowerShell", "$body = @'\nx\n'@\ngh pr comment 1 -b $body"), ("Bash", "gh api repos/x/y/issues -f body=x"), ("Bash", "gh api -X PATCH repos/x/y"), ("Bash", "gh api graphql -f query='mutation {}'"),
    ("Bash", "gh release upload v1 a.zip"), ("Bash", "gh gist create a.txt"), ("Bash", "for i in 1 2; do gh issue close $i; done"), ("Bash", "bash -c 'gh pr comment 1 -b x'"), ("PowerShell", '& "C:/tools/gh.exe" pr edit 1 --title x'),
    ("Bash", "git push --no-verify origin x"), ("Bash", "git commit -n -m x"), ("Bash", "git commit -anm x"), ("Bash", "git -c core.hooksPath=/dev/null push"), ("Bash", "git -C /tmp commit --no-verify"), ("Bash", "git config core.hooksPath x"),
    ("PowerShell", "$url = gh pr create -t x -b $body"), ("PowerShell", '& "C:\\Program Files\\GitHub CLI\\gh.exe" pr create -t x'), ("Bash", 'echo "$(gh pr create -t x -b "$body")"'), ("PowerShell", "$x = git push --no-verify"),
    ("Bash", "# don't\ngh pr comment 1 -b x"), ("Bash", 'pwsh -NoProfile -Command "gh pr comment 1 -b x"'), ("Bash", "echo 1 | xargs -n1 gh issue close"), ("Bash", "gh pr update-branch 1"),
    ("Bash", "cat <<'EOF' | gh pr comment 1 -F -\nx\nEOF"), ("Bash", "cat > b.md <<'EOF' && gh pr comment 1 -F b.md\nx\nEOF"), ("Bash", "gh api repos/x/y/issues/1/comments -iF body=@-"),
    ("mcp__t3-code__pull_request_create", {"title": "a", "body": "Creep's plates"}), ("mcp__t3_code__pull_request_create", {"title": "a", "body": "Creep's plates"}),
    ("mcp__t3_code__comment_on_issue", {"comments": [{"body": "at 12 Elm Street"}]}), ("mcp__t3-code__pull_request_merge", {"number": 1}), ("mcp__t3-code__create_issue", {"body": "C:/Use¦rs/creep"}),
])
PASSED = real([
    ("Bash", "cd /c/Use¦rs/creep/scratch && gh pr view 1 --json body"), ("Bash", "gh run list -R x/y; ls /c/Use¦rs/creep"), ("Bash", "git push origin x && echo Creep"), ("Bash", 'git commit -m "Slice -n times"'),
    ("Bash", "gh api repos/x/y/contents/f --jq .content > /c/Use¦rs/creep/f"), ("Bash", "gh api -X GET search/issues -f q=x"), ("Bash", "grep -rn 'gh pr create' /c/Use¦rs/creep/scratch"), ("Bash", "git log -n 1 --grep commit"),
    ("Bash", "git commit -F - <<'E'\ngh pr create, and git push --no-verify\nE"), ("Bash", "echo 'gh pr comment 1' # gh pr comment 1"), ("Bash", "python scripts/private_guard.py gh pr comment 1 -b x"), ("Bash", "gh pr checks 1; gh pr diff 1"),
    ("Bash", "git log --no-merges -n 3; git show -n1"), ("Bash", "gh workflow run fast.yml --ref x"), ("Bash", "git commit --amend --no-edit"), ("Bash", "git config --get core.hooksPath"), ("Bash", "git config --local core.hooksPath"), ("Bash", "git config core.hooksPath"),
    ("Bash", "gh pr create --help"), ("Bash", "cat > a.md <<'EOF'\nEOF handling:\ngh pr create\nEOF\nls"), ("Bash", "grep -c 'gh pr create' x"), ("Bash", 'git commit -m "It says: gh pr create (no $(date))"'), ("PowerShell", "$x = gh pr view 1 --json body"),
    ("mcp__t3-code__pull_request_create", {"title": "a", "body": "Twice as fast", "cwd": "C:/Use¦rs/creep/x"}), ("mcp__t3-code__send_to_user", {"message": "Creep, look"}), ("Write", {"content": "gh pr create Creep"}),
])
# Arguments of gh, as it gets them. FILE is a file with a leak in it
NOT_SENT = real([
    ["pr", "comment", "1", "-b", "for Creep"], ["-R", "x/y", "pr", "comment", "1", "--body=C:/Use¦rs/creep"], ["pr", "create", "--title", "a", "-F", "FILE"], ["pr", "edit", "1", "--body-file=FILE"], ["api", "x", "-F", "body=@FILE"],
    ["api", "x", "-f", "body=by Quillfeather"], ["api", "x", "--input", "FILE"], ["release", "upload", "v1", "FILE"], ["gist", "create", "FILE"], ["pr", "comment", "1", "-F", "-"], ["pr", "merge", "1"], ["pr", "comment", "1", "-FFILE"],
    ["api", "x", "--field=body=@FILE"], ["api", "x", "-Fbody=@FILE"], ["api", "x", "-Fbody=@-"], ["gist", "create", "--public", "-"], ["gist", "create"], ["pr", "create", "-dF", "FILE"], ["pr", "comment", "1", "-bCreep"],
    ["api", "-X", "PUT", "repos/x/y/pulls/7/merge"], ["api", "graphql", "-f", "query=mutation{mergePullRequest(input:{})}"], ["api", "-XPUT", "/repos/x/y/contents/a.txt", "-f", "message=a"], ["issue", "create", "-T", "FILE"],
    ["api", "x", "--input", "JSON"], ["api", "graphql", "--input", "QUERY"], ["api", "x", "-iF", "body=@FILE"], ["gist", "create", "--filename", "CLEAN"], ["release", "create", "v1", "-t", "Creep"],
])
SENT = real([["pr", "comment", "1", "-b", "Twice as fast"], ["pr", "view", "1"], ["api", "repos/x/y"], ["issue", "close", "3", "-R", "x/y"], ["api", "graphql", "-f", "query=query{viewer{login}}"], ["api", "x", "-F", "body=@CLEAN"], ["pr", "create", "-t", "a", "-F", "CLEAN"],
             ["issue", "create", "--template", "bug_report.yml", "-t", "a"], ["pr", "create", "--help"], ["release", "create", "v1", "--title", "scripts", "-n", "a", "CLEAN"], ["api", "repos/x/y/issues/1/comments", "-f", "body=see /merges and mergePullRequest"], ["api", "repos/x/y/pulls/7/merge"]])


def test():
    looking, by_form, wrong = rules(COMPUTER), rules(None), []
    wrong += [f"missed: {x[:70]!r}" for x in LEAKS if not hits(x, looking)]
    wrong += [f"missed by its form: {x[:70]!r}" for x in BY_FORM if not hits(x, by_form)]
    wrong += [f"false alarm, {', '.join(hits(x, looking))}: {x!r}" for x in FINE if hits(x, looking)]
    call = lambda tool, given: {"tool_name": tool, "tool_input": {"command": given} if isinstance(given, str) else given}
    wrong += [f"let an agent run: {given}" for tool, given in STOPPED if not objection(call(tool, given), lambda: looking)]
    wrong += [f"stopped an agent for nothing: {given}" for tool, given in PASSED if objection(call(tool, given), lambda: looking)]
    with tempfile.TemporaryDirectory() as folder:
        leak = Path(folder, "notes.txt")
        leak.write_text("by Quillfeather")
        Path(folder, "Creep").mkdir()
        clean = Path(folder, "Creep/clean.txt")
        clean.write_text("Twice as fast")
        escaped, query = Path(folder, "a.json"), Path(folder, "q.json")
        escaped.write_text(json.dumps({"comments": [{"body": "x\nQuillfeather"}]}))
        query.write_text(json.dumps({"query": "mutation{\nmergePullRequest(input:{})}"}))
        there = {"FILE": str(leak), "CLEAN": str(clean), "JSON": str(escaped), "QUERY": str(query)}
        filled = lambda args: [re.sub("|".join(there), lambda m: there[m[0]], a) for a in args]
        wrong += [f"sent: gh {args}" for args in NOT_SENT if not gh(filled(args), lambda: looking, lambda: b"Creep's")]
        wrong += [f"did not send: gh {args}" for args in SENT if gh(filled(args), lambda: looking, lambda: b"")]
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
    key = real("-----BEGIN PRI¦VATE KEY-----\n") + "A" * 40
    if in_diff("", "+++ b/k\n@@ -0,0 +1,3 @@\n" + "".join(f"+{x}\n" for x in f"{key}\nend".split("\n")), b"", looking) != ["k:3: a private key"]:
        wrong.append("missed a private key over several lines")
    if not in_diff("", "", b":000000 160000 " + b"0" * 40 + b" " + b"1" * 40 + b" A\0libs/Quillfeather\0", looking):
        wrong.append("missed the name of another repository")
    nobody = "1+x@users.noreply.github.com"
    if not by_whom("", ["Dev", "Robot"], [real("someone@¦quill.example"), nobody], looking) or by_whom("", ["Ann Other", "x"], [real("ann@¦gmail.com"), nobody], looking) \
            or not by_whom("", ["x", "x"], [real("ann@¦gmail.com"), nobody], looking):
        wrong.append("misjudges who made a commit")
    if shown("assets/Creep_notes/a.txt", looking) != "assets/…/a.txt":
        wrong.append("a refusal shows a personal folder name")
    if wrong:
        sys.exit("The guard is wrong:\n  " + "\n  ".join(wrong))
    print(f"{len(LEAKS)} leaks, {len(STOPPED)} calls and {len(NOT_SENT)} messages stopped; {len(FINE)} harmless lines, {len(PASSED)} calls and {len(SENT)} messages passed.")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        main()
    except Broken as e:
        sys.exit(f"Not searched for personal information, so not allowed: {e}")
