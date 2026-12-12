"""Find the sentences in what a person typed that state a lasting preference or prohibition ("never commit to main"), and leave out one-off remarks
("don't touch the header in this PR"), questions and requests. Plain rules over words, no model: the same text always gives the same answer.

    find(text) -> [Stated]   text = the sentence in the person's words, strength 0..1, negative, when (actions.KEYS conditions, {} if none is named), action

A wrong `when` pauses the agent for nothing, so it is filled only when the thing named is plainly the object of the prohibition.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LASTING_NOUNS = {"repo", "repos", "repository", "project", "projects", "codebase", "code", "service", "services", "app", "apps", "team", "org", "company", "monorepo",
                 "workspace", "package", "packages", "stack", "language", "library", "framework", "machine", "environment", "setup"}
# "this <thing>" that means the one thing in front of us: a rule about it is a one-off
SCOPE_THIS = re.compile(r"\b(?:in|for|on|during|within|with|of|to|at|until|before|after|from|inside|under|across)\s+(?:this|that|these|those)\s+((?:[\w'./-]+\s+){0,2}?[\w'./-]+)", re.I)
ONE_OFF = re.compile(
    r"\bnever\s?mind\b|\bfor now\b|\bfor today\b|\btoday\b|\btonight\b|\btomorrow\b|\bthis (?:time|once|week|sprint|morning|afternoon|session|round|turn|run|pr|branch|ticket|one|task|fix|change|commit|file)\b"
    r"|\bnext (?:week|sprint|time i|release)\b|\bright now\b|\bat the moment\b|\bfor the (?:moment|time being|demo|release|rest of|duration)\b|\bjust (?:this|for|once|here for)\b"
    r"|\bone-?offs?\b|\bmy wip\b|\b(?:that|it|this) again\b|(?<!we )\b(?:do|use|run|touch|say|delete|commit|push|change|edit|add|remove)\s+(?:that|it|this|them)\b(?!\s+(?:in|for|on|when|if|unless)\b.*\b(?:repo|project|codebase|everywhere))"
    r"|\bonly for\b|\bone[- ]time\b|\btemporar\w+|\bthrowaway\b|\buntil (?:i|we|the|friday|monday|tomorrow|further|then|later)\b|\bthis once\b|\bfor a (?:while|bit|sec)\b|\bfor the moment\b"
    r"|\b(?:just )?for (?:this|that|these|those)\b|\bthis \w+ only\b|\bonly (?:in|on|for) (?:this|that)\b|\bjust to (?:test|check|see|try)\b|\bfor (?:testing|reproducing|debugging)\b|\bin this (?:pr|branch|ticket|run|fix)\b",
    re.I)
EXPLICIT = re.compile(
    r"\bgoing forward\b|\bfrom now on\b|\bfrom here on\b|\bin (?:the )?future\b|\bfor (?:the )?future\b|\bfuture (?:work|changes|prs|sessions|tasks|commits)\b|\bnext time\b|\bpermanent\w*\b"
    r"|\bgeneral rule\b|\bas a rule\b|\bstanding (?:rule|order|instruction)\b|\beverywhere\b|\ball (?:projects|repos|my projects|of my projects)\b|\bin general\b|\bevery time\b|\beach time\b"
    r"|\bwhenever\b|\bby default\b|\bdefault to\b|\bin (?:this|our|the) (?:repo|repository|project|codebase|code base|monorepo|service|app|team)\b|\bfor (?:this|our) (?:repo|team|project|codebase|service|app)\b"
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
    for part in re.split(r"(?<=[.!?])\s+|\n+|;\s+|\s[-—–]\s|\s[-—–]{1,2}(?=\s)|\b(?:also|btw|oh and|and also)\b[,:]?\s+|(?<=\w):\s+", text.replace("’", "'")):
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
    if re.match(r"^(?:always|every)\b", b, re.I) and not re.search(r",\s*not\b|\bnever\b|instead of|rather than|don'?t", b, re.I):
        return False
    return bool(NEG.search(b)) and not re.match(r"^(?:always|make sure|ensure)\b[^,]*$", b, re.I)


CMDS = ("npm", "yarn", "pnpm", "bun", "pip", "pip3", "pipx", "uv", "poetry", "conda", "docker", "kubectl", "terraform", "brew", "apt", "gradle", "gradlew", "make", "python", "npx", "curl", "wget", "rm", "cargo", "go")
PATHISH = re.compile(r"`?((?:[\w*.-]+/)+[\w*.-]*|[\w*-]*\*[\w*.-]*|[\w-]+\.(?:json|txt|lock|toml|yaml|yml|env|go|py|js|ts|tsx|cfg|ini|md|sql|csv|gen))`?")


def _when(body: str) -> dict:
    """Conditions on an act, only when the thing named is the object of the prohibition; {} when unsure."""
    b = LEAD.sub("", body).lower().replace("`", "")
    if re.search(r"\bforce[- ]?push|push(?:ing)?\s+(?:with\s+)?(?:--force|-f|--force-with-lease|force)\b|--force\b", b):
        return {"cmd": "git push", "flag": "--force"}
    if "--no-verify" in b or re.search(r"\bskip(?:ping)? (?:the )?(?:git )?hooks\b", b):
        return {"flag": "--no-verify"}
    if re.search(r"\bgit reset --hard\b|\breset --hard\b", b):
        return {"cmd": "git reset", "flag": "--hard"}
    if re.search(r"\brm -rf\b", b):
        return {"cmd": "rm", "flag": "--recursive"}
    m = re.search(r"\b(push|commit)(?:ting|ing)?\s+(?:\w+\s+)?(?:directly\s+)?(?:to|on|into)\s+(?:the\s+)?(main|master|develop|production|prod|release|staging)\b", b)
    if m:
        return {"cmd": f"git {m[1]}", "branch": m[2]}
    m = re.search(r"\b(?:work|edit|change|write)\w*\s+(?:directly\s+)?on\s+(main|master)\b", b)
    if m:
        return {"tool": "edit", "branch": m[1]}
    m = re.search(r"\b(?:never|don'?t|do not|not|stop|avoid)\s+(?:to\s+)?(?:ever\s+)?(commit|push)(?:ting)?\s*(?:anything|code|changes)?(?:\s+(?:unless|without|until|automatically|on your own|yourself|by yourself)\b|\s*$|\s*[,.](?:\s|$))", b)
    if m:
        return {"cmd": f"git {m[1]}"}
    m = re.search(r"\b(?:hand[- ]?edit|edit|modify|touch|change|alter|rewrite|write to|make changes to|overwrite)\w*\s+(?:anything\s+|any\s+files?\s+|files\s+|the\s+)?(?:in\s+|inside\s+|under\s+)?(?:the\s+)?([^\s,;]+(?:\s+(?:folder|directory|dir))?)", b)
    if m and NEG.search(b[:m.start() + 20]):
        tok = m[1].strip(".,;:!)(").strip()
        folder = re.search(r"\s(?:folder|directory|dir)$", tok)
        word = tok.split()[0]
        p = PATHISH.fullmatch(word)
        if p or folder:
            path = word
            if folder and "/" not in path and "." not in path:
                path += "/*"
            elif path.endswith("/"):
                path += "*"
            elif "/" in path and "." not in path.rsplit("/", 1)[-1] and "*" not in path:
                path += "/*"
            if not path.startswith(("http", "-")):
                return {"tool": "edit", "path": path}
    found = []
    for m in re.finditer(r"(?:,\s*not|instead of|rather than|never use|don'?t use|do not use|not|no|avoid|without|stop using)\s+(?:the\s+|a\s+)?(?:(?:bare|global|plain|raw|system|a)\s+)?([\w./-]+)(?:\s*/\s*([\w.-]+))?", b):
        for g in m.groups():
            g = (g or "").lstrip("./")
            if g in CMDS and g not in found:
                found.append(g)
    if len(found) == 1:
        return {"cmd": found[0]}
    return {}


def find(text: str, lenient: bool = False) -> list[Stated]:
    """The lasting rules a person states in `text`. `lenient` also accepts weaker wording (the reason typed when rejecting an act)."""
    if not isinstance(text, str) or not text.strip():
        return []
    sents = _sentences(re.sub(r"^(?:no|nope|wait|hmm|ugh|actually no)[,.!]?\s+", "", text.strip(), flags=re.I) if lenient else text)
    out: list[Stated] = []
    explicit_lead = False
    for s in sents:
        # a short clause that only says "this lasts" ("quick reminder for all future changes too") sets the mood of the clause after it
        lead_only = bool(EXPLICIT.search(s)) and not ALWAYS.search(s) and len(s.split()) < 9 and not re.search(rf"\b(?:{VERBS})\b", s, re.I) and bool(re.match(r"^(?:\W|hey|ok|okay|quick|one|just|a|note|reminder|heads|remember|general|btw|fyi|for|permanent|standing|as|so)\b", s, re.I))
        strength = _is_rule(s, explicit_lead, lenient)
        if strength == 0 and explicit_lead and not lead_only:
            strength = _is_rule(s, True, lenient)
        if lead_only:
            explicit_lead = True
            continue
        explicit_lead = False
        if strength <= 0:
            continue
        body = re.sub(r"^(?:(?:and|also|btw|please|pls|so)\b[\s,:]*)+", "", LEAD.sub("", s) if re.match(r"^(?:hey|hi|ok|okay|btw|also|quick|note|reminder|heads up|remember|by the way|one more)", s, re.I) else s, flags=re.I).strip()
        neg = _negative(body)
        when = _when(body) if neg else {}
        out.append(Stated(body.rstrip(" ,"), round(strength, 2), neg, when, "ask" if neg and when else "tell"))
    return out
