"""Find the sentences in what a person typed that state a lasting preference or prohibition ("never commit to main"), and leave out one-off remarks
("don't touch the header in this PR"), questions and requests. Plain rules over words, no model: the same text always gives the same answer.

    find(text) -> [Stated]   text = the sentence in the person's words, strength 0..1, negative, when (actions.KEYS conditions, {} if none is named), action

A wrong `when` pauses the agent for nothing, so it is filled only when the thing named is plainly the object of the prohibition.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .actions import RUNNERS, SUBCOMMANDS
from .security import redact

LASTING_NOUNS = {"repo", "repos", "repository", "project", "projects", "codebase", "code", "service", "services", "app", "apps", "team", "org", "company", "monorepo",
                 "workspace", "package", "packages", "stack", "language", "library", "framework", "machine", "environment", "setup"}
# "this <thing>" that means the one thing in front of us: a rule about it is a one-off
SCOPE_THIS = re.compile(r"\b(?:in|for|on|during|within|with|of|to|at|until|before|after|from|inside|under|across)\s+(?:this|that|these|those)\s+((?:[\w'./-]+\s+){0,2}[\w'./-]+)", re.I)
ONE_OFF = re.compile(
    r"\bnever\s?mind\b|\bfor now\b|\bfor today\b|\btoday\b|\btonight\b|\btomorrow\b|\bthis (?:time|once|week|sprint|morning|afternoon|session|round|turn|run|pr|branch|ticket|one|task|fix|change|commit|file)\b"
    r"|\bnext (?:week|sprint|time i|release)\b|\bright now\b|\bat the moment\b|\bfor the (?:moment|time being|demo|release|rest of|duration)\b|\bjust (?:this|for|once|here for)\b"
    r"|\bone-?offs?\b|\bmy wip\b|\b(?:that|it|this) again\b|(?<!we )\b(?:do|use|run|touch|say|delete|commit|push|change|edit|add|remove)\s+(?:that|it|this|them)\b(?!\s+(?:in|for|on|when|if|unless)\b.*\b(?:repo|project|codebase|everywhere))"
    r"|\bonly for\b|\bone[- ]time\b|\btemporar\w+|\bthrowaway\b|\buntil (?:i|we|the|next|tomorrow|further|then|later|\d|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b|\bthis once\b|\bfor a (?:while|bit|sec)\b|\bfor the moment\b"
    r"|\b(?:just )?for (?:this|that|these|those)(?!\s+(?:[\w'-]+\s+){0,2}?(?:repos?|repositor(?:y|ies)|projects?|code ?bases?|monorepos?|services?|apps?|teams?)\b)\b|\bthis \w+ only\b|\bonly (?:in|on|for) (?:this|that)\b|\bjust to (?:test|check|see|try)\b|\bfor (?:testing|reproducing|debugging)\b|\bin this (?:pr|branch|ticket|run|fix)\b",
    re.I)
EXPLICIT = re.compile(
    r"\bgoing forward\b|\bfrom now on\b|\bfrom here on\b|\bin (?:the )?future\b|\bfor (?:the )?future\b|\bfuture (?:work|changes|prs|sessions|tasks|commits)\b|\bnext time\b|\bpermanent\w*\b"
    r"|\bgeneral rule\b|\bas a rule\b|\bstanding (?:rule|order|instruction)\b|\beverywhere\b|\ball (?:projects|repos|my projects|of my projects)\b|\bin general\b|\bevery time\b|\beach time\b"
    r"|\bwhenever\b|\bby default\b|\bdefault to\b|\bin (?:this|our|the) (?:repo|repository|project|codebase|code base|monorepo|service|app|team)\b|\bfor (?:this|that|these|those|our) (?:[\w'-]+\s+){0,2}?(?:repos?|repositor(?:y|ies)|projects?|code ?bases?|monorepos?|services?|apps?|teams?)\b"
    r"|\b(?:our|the team'?s|the project'?s|house) (?:convention|standard|rule|policy)s?\b|\bwe(?: all)? (?:always|never|don'?t|do not|use|banned|ban|standardi[sz]ed|prefer|only|keep|avoid|stick|require)\b|\bbanned\b"
    r"|\bin new code\b|\bin all (?:new )?(?:code|files|prs|commits|tests)\b|\bno matter what\b|\bevery (?:bug ?fix|pr|commit|change|test|query|call|file|endpoint|function|view|component)\b|\bremember (?:that |to |we |for )|\bfor later\b|\bfor the next \w+ too\b",
    re.I)
ALWAYS = re.compile(r"\b(?:always|never|ever again|don'?t ever|do not ever)\b", re.I)
NOT_SUBJECT = {"i", "it", "this", "that", "they", "he", "she", "there", "which", "who", "what", "you", "its", "he's", "it's", "that's", "i've", "you've", "they've"}
NEG = re.compile(r"\b(?:never|don'?t|dont|do not|stop|avoid|no more|not allowed|banned?|forbid\w*|shouldn'?t|must not|mustn'?t|without (?:asking|checking|permission|approval)|rather than|instead of)\b|,\s*not\b|\bno\s+\w+|\bnot\s+(?:bare|global|plain|raw)\b", re.I)
START_BAD = re.compile(r"^(?:i|i'm|i've|i'll|i'd|it|it's|that|that's|this|thanks|thank|thx|ok|okay|yes|no|yeah|nope|nice|great|perfect|lgtm|looks|hmm|wow|done|status|what|why|how|where|when|who|which|is|are|was|were|does|do you|did|can|could|would|will|should i|shall|have|has|any|there|here's|here)\b", re.I)
LEAD = re.compile(r"^(?:(?:hey|hi|ok|okay|so|and|also|btw|fyi|oh|well|please|pls|plz|quick thing|quick reminder|quick note|one more thing|by the way|just a note|note|reminder|heads up|remember|but|then|too)\b[\s,:;.\-—–]*)+", re.I)
BAD_DONT = re.compile(r"\b(?:don'?t|do not)\s+(?:worry|forget|bother|stop|panic|know|understand|see|think|have|like|want|mind|care|need|remember|recall|get|mean|believe)\b", re.I)
DEICTIC = re.compile(r"\b(?:it|that|this|these|those|them|now|again|anymore|just now|you just|you did|you added|yet)\b", re.I)
VERBS = ("use|keep|run|add|write|ask|prefer|avoid|make|ensure|check|default|put|follow|name|commit|push|test|format|wrap|pin|read|store|log|return|call|import|install|delete|remove|edit|touch|"
         "hardcode|hand-edit|mock|stick|open|branch|squash|rebase|merge|document|comment|handle|validate|sort|tag|prefix|lint|typecheck|build|deploy|review|update|create|set|treat|take|pass|give|show|list|print|save|load|split")
IMPERATIVE = re.compile(rf"^(?:{VERBS}|don'?t|do not|never|always|stop|no|not|only|every|default|for|in|when|with|before|after|unless|all)\b", re.I)


# "the docs say: always x", "my boss said never y": someone else's rule, not the person's own
ATTRIBUTED = re.compile(r"\b(?:docs?|documentation|readme|manual|guide|wiki|spec|ticket|boss|manager|lead|teammate|colleague|coworker|he|she|they|someone|everyone|people|stack ?overflow|chatgpt)\s+(?:\w+\s+)?"
                        r"(?:says?|said|wrote|writes?|states?|stated|told|tells|claims?|recommends?|suggested|suggests)\b|\baccording to\b", re.I)
EXCEPTION = re.compile(r"^(?:unless|except|otherwise)\b", re.I)


@dataclass
class Stated:
    text: str
    strength: float
    negative: bool
    when: dict = field(default_factory=dict)
    action: str = "tell"


def _sentences(text: str) -> list[str]:
    """Sentences and clauses: people type without punctuation, so a dash, a colon after a lead-in, `also` and `btw` split too."""
    out = []
    for chunk in re.split(r"(?<=[.!?])\s+|\n+", text.replace("’", "'")):
        if ATTRIBUTED.search(chunk):
            continue  # the colon would otherwise cut the quoted rule loose from "the docs say"
        for part in re.split(r";\s+|\s[-—–]\s|\s[-—–]{1,2}(?=\s)|\b(?:also|btw|oh and|and also)\b[,:]?\s+|(?<=\w):\s+", chunk):
            part = (part or "").strip(" \t\"'`")
            if len(part) > 3:
                out.append(part)
    return out


def _generic_object(clause: str) -> bool:
    """False if the clause is about one specific thing in front of us ("the header", "it") rather than a kind of thing."""
    return not DEICTIC.search(clause.split(",", 1)[0])  # what follows a comma is usually the alternative ("use X and narrow it")


def _is_rule(clause: str, explicit: bool, lenient: bool) -> float:
    """Strength 0 if this clause is not a lasting rule."""
    c = clause.strip()
    if c.endswith("?") or BAD_DONT.search(c):
        return 0.0
    body = LEAD.sub("", c).strip()
    body = re.sub(r"^(?:no|nope|yes|yeah|yep|ok|okay|thanks?|sure|right|perfect|great|nice|lgtm)\s*(?:,\s*|\s+)(?=(?:never|always|don'?t|do not|stop|avoid|no|not|only|every|use|prefer|keep|ask|check|make|ensure|follow|stick|default|in|for|when|with|before|after|unless|all|actually)\b)", "", body, flags=re.I)
    if not body or re.match(r"^(?:actually|never\s?mind|instead of)\b", body, re.I):
        return 0.0
    if re.match(r"^stop\b(?!\s+(?:\w+ing)\b)", body, re.I):  # "stop the server", "stop, revert": an order, not a habit
        return 0.0
    if re.match(r"^(?:can|could|would|will|should|shall)\s+(?:you|we|i)\b", body, re.I):
        return 0.0
    if ONE_OFF.search(body):
        return 0.0
    for m in SCOPE_THIS.finditer(body):
        words = re.findall(r"[\w']+", m[1].lower())
        if not any(w in LASTING_NOUNS for w in words):
            return 0.0
    if PAUSE_RX.search(body) and CONCRETE.search(body) and not re.match(r"^(?:i|it|that|this|you)\b", body, re.I) and not re.search(r"\bpr\b|\bthis (?:branch|run|time)\b", body, re.I):
        return 0.8  # "pause before X", "ask me before X", "hands off X": a standing request to be asked
    exp = explicit or bool(EXPLICIT.search(body))
    always = False
    for m in ALWAYS.finditer(body):
        prev = re.findall(r"[\w']+", body[:m.start()].lower())[-1:]
        if prev and prev[0] in NOT_SUBJECT:
            continue
        if re.match(r"^\s*(?:\w+ed|saw|did|was|were|had|been)\b", body[m.end():], re.I) and not re.match(r"^\s*(?:used|prefer\w*|banned|committed)\b", body[m.end():], re.I):
            continue  # "it never worked": a report
        always = True
    if re.match(r"^(?:i|it|that|this|you|they)\b", body, re.I) and not re.match(r"^you (?:should|must|need to|have to)\b", body, re.I) and not exp:
        return 0.0
    if exp and (IMPERATIVE.match(body) or always or re.match(r"^we\b", body, re.I)):
        return 0.95 if (always or EXPLICIT.search(body) or re.match(r"^we\b", body, re.I)) else 0.85
    if exp and re.search(r"\b(?:use|keep|run|ask|add|write)\b", body, re.I):
        return 0.85
    if always and (IMPERATIVE.match(body) or re.search(r"\b(?:should|must|need to|make sure|ensure)\b", body, re.I)) and not START_BAD.match(body):
        if re.match(r"^make sure\b", body, re.I) and not EXPLICIT.search(body):
            return 0.0 if not re.search(r"\b(?:always|never)\b.*\b(?:when|every|all|each|any)\b", body, re.I) else 0.6
        return 0.85
    if always and re.match(r"^(?:[\w`./-]+\s+){1,5}?(?:should|must|shall)\b", body, re.I):
        return 0.8
    if re.match(r"^(?:stop|quit)\s+\w+ing\b", body, re.I) and _generic_object(body):
        return 0.75
    if re.match(r"^(?:ask|check with|tell|confirm with)\b.{0,20}\bbefore (?:adding|installing|introducing|using|changing|deleting|removing|pushing|merging|running|doing|making|touching|deploying|creating)\b", body, re.I) and _generic_object(body):
        return 0.65
    if re.match(r"^(?:don'?t|do not|avoid|no more)\b", body, re.I) and _generic_object(body) and not (len(body.split()) <= 5 and re.search(r"\b(?:the|my|our)\b", body, re.I)):
        return 0.65
    if re.match(r"^(?:please\s+)?(?:use|prefer|keep|default to|stick to|only use)\b", body, re.I) and re.search(r"(?:,|\b)\s*(?:not|instead of|rather than|never)\b|\bhere\b", body, re.I) and _generic_object(body):
        return 0.7
    if re.search(r"\b(?:prefer|rather than|instead of)\b", body, re.I) and re.search(r"\b(?:here|we|in)\b", body, re.I) and not re.match(r"^(?:i|it|that|this)\b", body, re.I) and _generic_object(body):
        return 0.65
    if lenient and re.match(r"^(?:no,?\s+)?(?:use|prefer|we (?:use|prefer|do)|should|it should|stick|follow|keep|this (?:repo|project|codebase) (?:uses|prefers|needs))\b", body, re.I):
        return 0.55
    return 0.0


def _negative(body: str) -> bool:
    b = LEAD.sub("", body)
    if PAUSE_RX.search(b):
        return True
    if re.match(r"^(?:always|every)\b", b, re.I) and not re.search(r",\s*not\b|\bnever\b|instead of|rather than|don'?t|avoid", b, re.I):
        return False
    return bool(NEG.search(b)) and not (re.match(r"^(?:always|make sure|ensure)\b[^,]*$", b, re.I) and not re.search(r"\b(?:never|don'?t|do not|not|avoid)\b", b, re.I))


# ---- `when`: the act a prohibition is about. Built from the words of the sentence, not from a list of programs: the span after run/use/before/no/never is
# read by the same `actions.describe` a hook uses, so a rule fits exactly the calls the hook will see. Anything the sentence says that `when` cannot hold
# (a value of a flag, "to prod", "an .env file") makes the whole `when` {}: a pause that fires too widely is worse than none.
INTRO = {"run", "running", "runs", "use", "using", "do", "doing", "before", "no", "never", "dont", "don't", "not", "allow", "let", "call", "invoke", "execute", "try", "if", "when", "whenever", "flag", "pause",
         "with", "add", "make", "via", "sets", "hits", "uses", "tries", "attempts", "grabs", "sends", "pushing", "without", "ask", "check"}
FILL = {"a", "an", "the", "any", "anyone", "anybody", "agent", "claude", "it", "me", "ever", "first", "directly", "to", "up", "off", "on", "just", "even", "ok", "my", "real", "actual", "that", "silently", "anything", "someone", "they", "i"}
SPAN_STOP = {"pls", "please", "plz", "because", "since", "while", "when", "if", "or", "and", "so", "but", "that", "it", "unless", "without", "ok", "okay", "on", "in", "at", "from", "is", "are", "for",
             "as", "which", "they", "i", "me", "ask", "pause", "ping", "first", "to", "over", "into", "onto", "instead", "then", "once", "after", "until", "anywhere", "directly", "manually", "by", "hand", "again", "style", "paths", "path", "files", "file", "anything", "everything", "stuff", "ever", "here", "there", "now", "whenever", "just", "only", "really", "actually", "automatically", "silently", "myself"}
ENGLISH = {"a", "an", "the", "any", "all", "every", "more", "new", "my", "your", "our", "it", "this", "that", "those", "these", "direct", "directly", "force", "forcing", "skip", "bypass", "ignore", "edit", "editing", "touch", "touching", "push", "pushing", "commit", "committing",
           "delete", "deleting", "remove", "removing", "change", "changing", "modify", "modifying", "write", "writing", "overwrite", "create", "creating", "add", "adding", "ever", "anything", "everything", "someone", "anyone", "agent", "claude", "real",
           "actual", "big", "build", "dump", "nuke", "wipe", "drop", "merge", "revert", "leak", "expose", "print", "attach", "upload", "download", "send", "share", "bare", "fire", "top-level", "hand-edit", "direct-edit", "overwrite", "hardcode", "main", "master", "develop", "release", "just", "one", "long", "heavy", "full", "whole", "stuff", "things", "thing", "files", "file", "code", "work", "changes", "then", "just", "here", "there", "once", "twice", "again", "silently", "let", "make", "do", "run", "use", "using", "running", "be", "get", "go", "so", "up", "down", "out", "off", "on", "in", "with", "without", "not", "no", "nothing", "something", "somebody", "somewhere", "install", "my"}
BENIGN = {"pls", "please", "plz", "ok", "okay", "first", "again", "directly", "manually", "ever", "anything", "everything", "stuff", "without", "asking", "me", "checking", "permission", "my", "the", "a", "an", "it", "this", "that", "i", "unless", "ask", "check", "with",
          "hard", "no", "just", "silently", "automatically", "by", "hand", "myself", "approval", "ok?", "pls?", "on", "while", "when", "we", "are", "re", "you", "youre", "were", "branch", "off", "switch", "is", "if", "still", "ping", "instead", "of", "anyone", "agent", "claude", "to", "so", "and", "or", "id", "like", "can", "say", "so"}
BRANCH = re.compile(r"\b(?:(?:while|when|if|whenever)\s+)?(?:(?:we|you|i)(?:'re|’re| are|'m| am)?\s+)?(?:on|off|in)\s+(?:the\s+)?([\w*-][\w./*-]*?)(?:\s+(branch))?(?=[\s,;.!?)]|$)", re.I)
BRANCH_NAMES = {"main", "master", "develop", "trunk", "release/*", "release", "dev", "production-branch"}
EDIT_VERB = re.compile(r"\b(?:hand[- ]?edit\w*|edit\w*|touch\w*|modif\w+|overwrit\w+|chang\w+|alter\w*|rewrit\w+|writ\w+ (?:to|into)|hands? off|delet\w+|truncat\w+|direct-?edit\w*|clobber\w*|updat\w+|replac\w+|mess with|tweak\w*)\b", re.I)
FILENAME = re.compile(r"^(?:\.{0,2}/|~/|/)?(?:[\w@.*+-]+/)*(?:\.[\w.-]*[\w]|[\w*@+-]+\.[\w.*+-]*[\w*]|Makefile|Dockerfile|Procfile|Gemfile|Jenkinsfile|Vagrantfile)(?:/[\w*.-]*)?$")
REQUIRE = re.compile(r"\b(?:needs?|requires?|must (?:have|use|include|pass)|always (?:use|add|pass|include)|should (?:have|use|include)|has to have|only with)\s+(?:the\s+)?(?:`?--?\w)", re.I)
PAUSE_RX = re.compile(r"\b(?:pause|ask(?: me)?|check with me|confirm with me|ping me|hold off|stop and ask|get my (?:ok|approval|go-ahead)|run it by me)\b[^.?!]*?\b(?:before|first|if|on|when)\b|\bhands off\b|\bneeds? (?:my|your) (?:ok|approval|okay|sign-?off)\b|\bmake it (?:ask|pause|stop)\b|\bpause (?:if|on|for|when|before)\b|\bflag (?=\S)|\bno (?:[\w`.-]+ ){1,5}?(?:pls|please)\b", re.I)
CONCRETE = re.compile(r"`|(?<!\w)--?[a-z]\w|\w/\w|\w\.\w|\b(?:git|npm|npx|pnpm|yarn|pip3?|docker|kubectl|rm|sudo|make|terraform|aws|gcloud|az|cargo|brew|psql|mysql|rails|prisma|curl|ssh|rsync|helm|gh|conda|uv|bun|deno|sed|cp|mv|scancel|sbatch|srun|go|mvn|ruff|poetry|alembic|python|pytest)\b", re.I)


def _clean(tok: str) -> str:
    return tok.strip(" \t\"'()?!")


PROGRAMS = SUBCOMMANDS | RUNNERS | set("rm mv cp dd sed find chmod chown kill pkill killall curl wget ssh scp rsync sudo psql mysql mongosh redis-cli sqlite3 pytest jest vitest mocha tox black isort mypy "
    "eslint prettier tsc webpack vite next node ts-node python python3 ruby rake java javac gcc g++ clang cmake ninja bazel msbuild xcodebuild xcrun pod fastlane adb swift kotlin r rscript jupyter papermill "
    "sbatch srun scancel torchrun accelerate deepspeed ansible ansible-playbook packer pulumi vault serverless sam cdk firebase netlify railway render doppler goose flyway liquibase dbt airflow spark-submit "
    "truncate shutdown reboot crontab tmux screen nohup open code vim nano tar zip unzip git-lfs pre-commit semantic-release twine lerna changeset playwright cypress k6 locust ollama huggingface-cli".split())


def _command_like(tok: str) -> bool:
    t = _clean(tok).replace("\\", "/").lower()
    return bool(t) and t not in ENGLISH and not t.endswith("ing") and not t.startswith("-") and not re.search(r"\.(?:py|sh|js|ts|rb|ps1|bat)$", t) and not EDIT_VERB.fullmatch(t) and bool(re.match(r"^[a-z][\w.:/+-]*$", t)) or bool(re.match(r"^(?:\./|\.\./|/)[\w./-]+$|^[A-Za-z]:[\\/]", t))


def _spans(clause: str):
    """Candidate command spans of one clause: from each word that may introduce a command up to the next word that ends it."""
    words = clause.replace("`", " ").replace("\\", "/").split()
    for i, w in enumerate(words):
        low = _clean(w).lower()
        if not (low in INTRO or (low in ("to", "with", "on", "in") and i and words[i - 1].startswith("-"))):
            continue
        j = i + 1
        while j < len(words) and _clean(words[j]).lower() in FILL | INTRO:
            j += 1
        if j >= len(words) or not _command_like(words[j]):
            continue
        end = j + 1
        while end < len(words):
            low = _clean(words[end]).lower()
            if low == "with" and end + 1 < len(words) and words[end + 1].startswith("-"):
                end += 1
                continue
            if low in SPAN_STOP or (low == "check" and end + 1 < len(words) and words[end + 1].lower() in ("with", "before", "first")):
                break
            end += 1
        yield j, end, words


def _flag_literal(span: list[str], act: dict) -> str:
    """The flag the sentence names; a bundle (`-rf`) is read as its first letter, and its long form if the program has one."""
    for w in span:
        if w.startswith("--"):
            return w.split("=", 1)[0]
        if w in act.get("flags", []) and not w.startswith("--"):
            return w
        if re.match(r"^-[A-Za-z0-9]+$", w):
            longs = [f for f in act.get("flags", []) if f.startswith("--" + w[1])]
            return longs[0] if len(w) > 2 and longs else (w if len(w) == 2 or w[1:].isdigit() else "-" + w[1])
    return ""


def _command_when(clause: str) -> dict | None:
    """{"cmd", "flag"?, "arg"?} read from the first command-like span of the clause, None if there is none or it says more than `when` can hold."""
    from .actions import describe

    if re.search(r"\b[A-Z][a-z]+[A-Z]\w*\b", clause):
        return None  # a named value ("AdministratorAccess") the act would have to carry
    flags_all = [w for w in clause.replace("`", " ").split() if re.match(r"^--?[A-Za-z]", w)]
    if re.search(r"\bwithout\s+(?:the\s+|a\s+|any\s+)?--?\w|\b(?:needs?|requires?|must)\b[^,]*--?\w", clause, re.I) or len({f.split("=")[0] for f in flags_all}) > 1 and re.search(r"\bor\b", clause, re.I):
        return None
    for j, end, words in _spans(clause):
        span = words[j:end]
        text = " ".join(span)
        if any(w in ("--", ".", "..", "-") for w in span):
            return None  # arguments `describe` does not keep
        if re.search(r"[()'\"$|><;&]|\bDROP\b|\bDELETE\b|\bSELECT\b|\bTRUNCATE\b|=\S*\d", text):
            return None
        # a flag with a value ("--lr 0.01", "-n auto") is a different call for every value
        for k, w in enumerate(span):
            if w.startswith("-") and k + 1 < len(span) and not span[k + 1].startswith("-") and (re.search(r"\d|/|=", span[k + 1]) or (len(w) == 2 and not w[1].isdigit() and k + 1 < len(span))):
                return None
            if w.startswith("-") and "=" in w:
                return None
        acts = describe("Bash", {"command": text})
        if not acts or acts[0]["cmd"].lower() != _clean(words[j]).lower().lstrip("./").rsplit("/", 1)[-1].replace(".exe", "") and not acts[0]["cmd"].lower().startswith(_clean(words[j]).lower().rsplit("/", 1)[-1]):
            continue
        act = acts[0]
        if "`" not in clause and not any(w.startswith("-") for w in span) and act["cmd"].split()[0] not in PROGRAMS:
            continue  # "don't prioritize room": a word that is no known program is only a word
        when: dict = {"cmd": act["cmd"]}
        if flag := _flag_literal(span, act):
            when["flag"] = flag
        if "flag" not in when and len({f.split("=")[0] for f in flags_all}) == 1:
            when["flag"] = _flag_literal(flags_all, act)  # "don't add --force to prisma migrate reset": the flag came before the command
        args = [a for a in act.get("args", []) if a.lower() not in SPAN_STOP and a.lower() not in BENIGN and not re.match(r"^-+$", a)]
        pathlike = [a for a in args if re.search(r"[/.*~]|\d", a)]
        if len(pathlike) > 1 or (len(args) > 1 and pathlike and args[-1] != pathlike[0]):
            return None
        if act["cmd"] == "git push" and args:
            args = [a for a in args if a not in ("origin", "upstream", "HEAD")]
        if len(args) > 1:
            args = [pathlike[0]] if pathlike else [args[-1]]
        if args and not (act["cmd"] == "git push" and when.get("flag")):
            if act["cmd"] in ("git push", "git commit") and args[0] in BRANCH_NAMES:
                when["branch"] = args[0]
            elif act["cmd"] not in ("git push",) or args[0] not in BRANCH_NAMES:
                when["arg"] = args[0]
        if any(_clean(t).lower() not in BENIGN | SPAN_STOP and _clean(t) and not re.match(r"^[-]+$", _clean(t)) for t in words[end:]):
            return None  # the sentence goes on to narrow the act ("on prod", "that cats id_rsa"): `when` cannot say that
        return {"_end": end, "_n": len(words), **when}
    return None


def _branch_of(s: str) -> tuple[str, str]:
    """(branch, the sentence without the phrase that named it)."""
    for m in BRANCH.finditer(s):
        name = m[1].strip(".")
        if name.lower() in BRANCH_NAMES or m[2] or ("/" in name and name.split("/")[0] in ("release", "feature", "hotfix", "fix", "exp")) or name.endswith("/*"):
            return name, s[:m.start()] + s[m.end():]
    m = re.search(r"\b(?:push|commit)\w*\s+(?:\S+\s+){0,3}?(?:directly\s+|straight\s+)?(?:to|into)\s+(?:the\s+)?(main|master|develop|trunk|release/\*|release|production|prod)\b", s, re.I)
    if m:
        return m[1], s[:m.start(1) - 3] + s[m.end():]
    return "", s


def _edit_when(s: str) -> dict | None:
    """{"tool": "edit", "path"} when an edit verb is followed by a file or folder name; keeps the case of the letters."""
    for m in EDIT_VERB.finditer(s):
        rest = s[m.end():].replace("`", " ").replace("\\", "/")
        toks = rest.split()
        for k, t in enumerate(toks[:6]):
            tok = t.strip(",;:!?)(\"'").rstrip(".")  # a leading dot is part of the name (.github/, .env)
            if tok.lower() in ("except", "unless", "but"):
                return None  # the file after it is the one that may be edited
            if tok.lower() in ("in", "under", "inside", "of", "the", "real", "actual", "anything", "any", "all", "files", "file", "by", "hand", "directly", "that"):
                continue
            if tok.startswith("/") and not tok.startswith("//") and tok.count("/") >= 2 and not tok.startswith(("/src", "/app")):
                return None  # outside the project the path is only a file name: too wide
            if tok.startswith("~/"):
                return None  # a redacted home path: the act's relative path never carries it, so a pause would be dead
            if re.match(r"^[\w.*@+-]+(?:(?:/[\w.*@+-]+)+/?|/)$", tok) and not FILENAME.match(tok) and tok not in ("./", "../"):
                return {"tool": "edit", "path": tok.removeprefix("./").rstrip("/") + "/*"}  # a folder: everything under it
            if FILENAME.match(tok):
                path = tok.removeprefix("./")
                nxt = toks[k + 1].strip(".,;:!?").lower() if k + 1 < len(toks) else ""
                if path.startswith(".") and "/" not in path and nxt in ("files", "snapshot") and re.match(r"^\.[a-z]+$", path) and re.search(r"\bfiles\b", " ".join(toks[k + 1:k + 4]), re.I):
                    path = "*" + path
                elif "/" in path and not path.endswith("*") and not re.search(r"\.\w+$", path.rsplit("/", 1)[-1]):
                    path = path.rstrip("/") + "/*"
                return {"tool": "edit", "path": path}
            m2 = re.match(r"^([\w-]+)$", tok)
            if m2 and k + 1 < len(toks) and toks[k + 1].strip(".,;:!?").lower() in ("folder", "directory", "dir"):
                return {"tool": "edit", "path": m2[1] + "/*"}
    return None


WIDE = SUBCOMMANDS | {"chmod", "chown", "curl", "ssh"}
NEUTRAL = {"repo", "repository", "project", "codebase", "command", "commands", "cli", "tool", "package", "manager", "machine", "computer", "laptop", "please", "okay", "permission", "asking", "approval", "dont", "never"}


NEGATED = re.compile(r"^(?:please |pls )?(?:no|avoid|stop)\b|(?<![\w-])(?:never|don'?t|do not|not|cannot|\w+n't)\b", re.I)  # not the "stop" of `docker stop` or the "no" of `--no-cache`
WANTED = re.compile(r"\b(?:use|run|edit|change|push|commit|prefer|always|instead)\b", re.I)


def _when(body: str) -> dict:
    """Conditions on the act a sentence forbids; {} when unsure. "Use X, don't use Y" names two acts: the pause must never land on the one that is asked for."""
    clauses = [c for c in re.split(r"\s*[,;]\s*|\s+(?:and|but)\s+", body.replace("\u2019", "'")) if c]
    against, wanted = [c for c in clauses if NEGATED.search(c)], [c for c in clauses if not NEGATED.search(c) and WANTED.search(c)]
    if against and wanted and (when := next((w for c in against if (w := _act_named(c))), None)):
        return when
    when = _act_named(body)
    for c in wanted if when else []:
        c = re.split(r"\s+(?:instead of|rather than)\s+", c, maxsplit=1)[0]
        if _act_named("never " + re.sub(r"^.*?\b(?=(?:use|run|edit|change|push|commit)\b)|\s+instead\b", "", c, flags=re.I)) == when:
            return {}
    return when


def _act_named(body: str) -> dict:
    """The act in one demand; {} when the sentence does not plainly name it."""
    s = re.sub(r"(?<=[^\s.])[.!?\u2026]+(?=[\"'`)]*$)", "", LEAD.sub("", body).replace("’", "'").strip())  # the full stop of the sentence is not part of the command ("git add ." keeps its dot)
    if re.search(r"\b(?:except|other than|apart from|besides)\s+(?:for\s+|in\s+)?`?[\w.-]*[/.]\w", s, re.I):
        return {}  # a file that may be changed: `when` cannot leave it out
    if REQUIRE.search(s) or re.search(r"\b(?:at the (?:repo )?root|top-?level|root of)\b", s, re.I):
        return {}
    branch, rest = _branch_of(s)
    rest = rest.strip()
    first = re.split(r"\s+[—–-]\s+|(?<=[\w`/)])[.;]\s|;\s|[?!]\s", rest)[0]  # what follows a dash or a full stop is the reason
    segs = [x.strip() for x in first.split(",") if x.strip()]
    low = rest.lower()
    # "use X, not Y" and "use X instead of Y" prohibit Y: look at what comes after the negation first
    segs = ["not " + re.split(r"\b(?:instead of|rather than)\s+", x, maxsplit=1)[-1] if re.search(r"\b(?:instead of|rather than)\s+\w", x, re.I) and not NEGATED.search(re.split(r"\b(?:instead of|rather than)\b", x, maxsplit=1, flags=re.I)[0])
            else re.split(r"\s+\b(?:instead of|rather than)\s+", x, maxsplit=1)[0] for x in segs]  # "don't use X instead of Y" prohibits X
    segs = sorted(segs, key=lambda x: not re.match(r"^(?:not|no|never|don'?t|do not)\b\s*[\w-]", x, re.I))  # keeps the order within both kinds
    # an edit of a named file or folder
    if segs:
        edit = None
        if re.match(r"^(?:not|no|never)\b(?!\s+(?:use|run|call)\b)", segs[0], re.I):
            bare = re.sub(r"^(?:not|no|never)\s+", "", segs[0], flags=re.I)
            verb = EDIT_VERB.search(first)
            edit = _edit_when(segs[0]) or (_edit_when(f"{verb[0]} {bare}") if verb else None)
        if not edit:  # "never use X, edit Y instead" asks for that edit: only what is said with the negation counts
            against = [x for x in segs if NEGATED.search(x)]
            edit = next((w for x in against or [first] if not re.search(r"\b(?:never|don'?t|do not|not)\s+(?:\w+\s+)?(?:use|run|call)\b", x, re.I) and (w := _edit_when(x))), None)
        if edit and not re.fullmatch(r"\.(?:md|py|js|tsx?|json|ya?ml|txt|sh|toml|lock)", edit["path"]):  # half of a file name
            return {**edit, **({"branch": branch} if branch else {})}
    when = None
    for n, seg in enumerate(segs[:3]):
        if n and not re.match(r"^(?:not|no|instead of|rather than|never|pause|ask|check|hold|flag|stop|make it|hands off)\b", seg, re.I):
            continue
        when = _command_when(seg)
        if when:
            break
    if not when:
        other_program = bool({_clean(t).strip(".,;:`").lower() for t in s.split()} & (PROGRAMS - {"git"}))
        if re.search(r"\bforce[- ]?push", rest, re.I):
            when = {"cmd": "git push", "flag": "--force"}
        elif (m := next(iter(sorted(re.finditer(r"--force(?:-with-lease)?(?![\w-])", rest, re.I), key=lambda x: not re.search(r"\b(?:not|no|never|without|instead of|rather than)\s+(?:us(?:e|ing)\s+)?[`'\"]?$", rest[:x.start()], re.I))), None)) and (re.search(r"\bpush\w*\b", next(x for x in re.split(r"[,;]", rest + ",") if m[0] in x), re.I) or not other_program):  # --force-with-lease is its own flag; with another program named, --force belongs to that program
            when = {"cmd": "git push", "flag": m[0].lower()}
        elif m := re.search(r"\b(?:never|don'?t|do not|not|stop|avoid|no)\s+(?:to\s+)?(?:ever\s+)?(?:directly\s+)?(commit|push)(?:ting)?\s*(?:anything|code|changes)?(?:\s+(?:unless|without|until|automatically|on your own|yourself|by yourself)\b|\s*$|\s*[,.](?:\s|$))", rest, re.I):
            when = {"cmd": f"git {m[1].lower()}"}  # "don't push unless I ask": the act itself, not a file or a message
        elif branch and (m := re.search(r"\b(?:never|don'?t|do not|not|stop|avoid|no)\s+(?:to\s+)?(?:ever\s+)?(?:directly\s+)?(commit|push)\w*\b", s, re.I)):
            when = {"cmd": f"git {m[1].lower()}"}
        else:
            return {}
    when = {k: v for k, v in when.items() if not k.startswith("_")}
    named = {t.strip(".,;:!?)(\"'`") for t in first.split() if re.search(r"\w/\w|^/\w", t)} - {str(when.get("arg")), branch}
    if any(t not in str(when.get("cmd")) for t in named) or re.search(r"\b(?:ALTER|DROP|DELETE|SELECT|INSERT|UPDATE|TRUNCATE) [A-Z]", first):
        return {}  # the sentence narrows the act to a path or a statement that `when` does not hold
    cmd = str(when.get("cmd", ""))
    if when == {"cmd": "git"}:
        return {}  # a pause before every git command is never what was meant
    if cmd and re.search(rf"\b(?:always|only)\s+(?:use|run|call|do)\s+`?{re.escape(cmd)}\b", s, re.I):
        return {}  # "always use rm -i" asks for the act
    if cmd in WIDE and set(when) == {"cmd"} and not branch:  # "never delete services via kubectl" is not about every kubectl call
        about = re.split(r"\b(?:because|since|as|so)\b", next((x for x in segs if cmd in x.lower()), first), maxsplit=1)[0].lower().replace("'", "")
        if any(w not in ENGLISH and w not in INTRO and w not in SPAN_STOP and w not in NEUTRAL for w in re.findall(r"[a-z]{3,}", about.replace(cmd, " "))):
            return {}
    if branch:
        when["branch"] = branch
    return when


# Words about how the work is done. Without one, "it must always open upwards" or "never show sold-out items" is a wish about the product, not a rule for the agent; on messy
# realistic messages those were most of the wrong proposals. What this misses, `/playbook:learn` can still find.
WORK = re.compile(r"\b(?:me|my (?:ok|go|approval|permission|machine|laptop)|you|your|yourself|unless (?:i|we)|commits?|committing|push\w*|pull requests?|prs?|merg\w+|rebas\w+|squash\w*|amend\w*|branch\w*|diffs?|"
                  r"git\w*|tests?|testing|readmes?|docs?|documentation|docstrings?|changelog|roadmap|code|coding|comments?|files?|folders?|director(?:y|ies)|scripts?|functions?|class(?:es)?|modules?|variables?|"
                  r"types?|typed|typing|typescript|javascript|python|rust|java|imports?|lint\w*|format(?:ter|ting)|refactor\w*|dependenc\w+|librar\w+|packages?|install\w*|npm|npx|pnpm|yarn|bun|pip|uv|poetry|"
                  r"conda|cargo|docker\w*|kubectl|terraform|deploy\w*|prod|production|staging|main|master|migrations?|schema|databases?|sql|quer(?:y|ies)|configs?|env|secrets?|tokens?|api keys?|credentials?|"
                  r"claude|agents?|subagents?|models?|opus|sonnet|haiku|prompts?|plans?|planning|repl(?:y|ies)|answers?|explanations?|summar\w+|checkpoints?|hyperparameters?|notebooks?|logs?|logging|"
                  r"mocks?|fixtures?|snapshots?|endpoints?|exceptions?|errors? handling|abstractions?|patterns?|naming|names?|conventions?|one-?liners?|todos?|releases?|versions?|tags?|ci|pipelines?|"
                  r"black|ruff|prettier|eslint|mypy|pytest|jest|vitest|var|let|const|async|await|tabs|spaces|indent\w*|quotes|semicolons?|f-strings?|orm|rest|graphql|servers?|shell|terminal|bash|powershell|commands?)\b|`|(?<!\w)--?[a-z]\w|\w/|\bedit\w*|\w\.(?:py|js|ts|tsx|md|json|ya?ml|toml|sql|sh|go|rs|env|lock|ipynb)\b", re.I)
PRODUCT = re.compile(r"\b(?:ensure|make sure|make it|make the|so that|add (?:a|an|the)|build (?:a|an|the|me)|create (?:a|an|the)|implement|pages?|buttons?|menu|dropdowns?|sidebar|cards?|columns?|icons?|"
                     r"dashboards?|screens?|forms?|fields?|users?|customers?|visitors?|players?|charts?|popups?|modals?|tooltips?|homepage|headlines?|checkout|cart|scroll\w*|hover\w*|click\w*|scraper|search)\b", re.I)
PROCESS = re.compile(r"\b(?:ask|show|tell|explain|check with|confirm with|run|test|commit|push|merge|review|write|code|files?|diff|docs?|readme|dependenc\w+|librar\w+|packages?|branch|repl\w+)\b", re.I)
REPORT = re.compile(r"^(?:please\s+|pls\s+|always\s+)?(?:ask|show|tell|check with|warn|ping)\s+me\b.*\b(?:before|every time|whenever|each time|first|after every|when you(?:'re| are)? (?:not sure|unsure))\b.*\b(?:any|anything|new|a|files?|commit\w*|"
                    r"delet\w+|chang\w+|big|every|each|unsure|not sure)\b|^(?:please\s+)?keep (?:your|the) (?:repl\w+|answers?|explanations?|summar\w+|messages?)\b|^prefer\b", re.I)


STANDING = re.compile(r"\b(?:from now on|going forward|from here on|for (?:all|every) (?:future|my)|as a (?:general )?rule|in general|remember (?:that|this|to|for)|whenever you|every time you)\b", re.I)


def _about_the_work(s: str) -> bool:
    if PRODUCT.search(s):
        return bool(re.search(r"\b(?:me|you|your|commit\w*|push\w*|readme|docs|tests?|files?|dependenc\w+|librar\w+|code)\b", s, re.I) and PROCESS.search(s) and not re.match(r"^\W*(?:make (?:it|the)|add|build|create|implement)\b", s, re.I))
    return bool(WORK.search(s))


def find(text: str, lenient: bool = False) -> list[Stated]:
    """The lasting rules a person states in `text`. `lenient` also accepts weaker wording (the reason typed when rejecting an act)."""
    if not isinstance(text, str) or not text.strip():
        return []
    text = redact(re.sub(r"[\ud800-\udfff]", "\ufffd", text[:4096]))
    sents = _sentences(re.sub(r"^(?:no|nope|wait|hmm|ugh|actually no)[,.!]?\s+", "", text.strip(), flags=re.I) if lenient else text)
    out: list[Stated] = []
    explicit_lead = prev_kept = False
    for s in sents:
        # a short clause that only says "this lasts" ("quick reminder for all future changes too") sets the mood of the clause after it
        lead_only = bool(EXPLICIT.search(s)) and not ALWAYS.search(s) and len(s.split()) < 9 and not re.search(rf"\b(?:{VERBS})\b", s, re.I) and bool(re.match(r"^(?:\W|hey|ok|okay|quick|one|just|a|note|reminder|heads|remember|general|btw|fyi|for|permanent|standing|as|so)\b", s, re.I))
        strength = _is_rule(s, explicit_lead, lenient)
        if strength == 0 and REPORT.search(s) and not re.search(r"\b(?:this|that|these|today|now|here)\b", s, re.I):
            strength = 0.7  # "ask me before you delete anything", "keep your replies short"
        if strength and not lenient and not explicit_lead and not STANDING.search(s) and not _about_the_work(s):
            strength = 0
        if strength == 0 and explicit_lead and not lead_only:
            strength = _is_rule(s, True, lenient)
        if lead_only:
            explicit_lead = True
            continue
        explicit_lead = False
        if EXCEPTION.match(s) and out and prev_kept:
            out[-1].text += " " + s  # "never push to main. Unless I say so." is one rule
            continue
        prev_kept = strength > 0
        if strength <= 0:
            continue
        body = re.sub(r"^(?:(?:and|also|btw|please|pls|so)\b[\s,:]*)+", "", LEAD.sub("", s) if re.match(r"^(?:hey|hi|ok|okay|btw|also|quick|note|reminder|heads up|remember|by the way|one more)", s, re.I) else s, flags=re.I).strip()
        neg = _negative(body)
        when = _when(body) if neg else {}
        out.append(Stated(body.rstrip(" ,"), round(strength, 2), neg, when, "ask" if neg and when else "tell"))
    return out
