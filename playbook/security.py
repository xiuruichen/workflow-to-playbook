"""On-prem guarantees: where requests may go and where recordings may be stored."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from pathlib import Path
from urllib.parse import urlparse


class SecurityError(RuntimeError):
    pass


def is_local_host(host: str) -> bool:
    """True if `host` resolves only to loopback or private-network addresses."""
    if not host:
        return False
    if host.lower() in ("localhost", "localhost.localdomain"):
        return True
    try:
        addrs = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    for addr in addrs:
        ip = ipaddress.ip_address(addr.split("%")[0])
        if not (ip.is_loopback or ip.is_private or ip.is_link_local):
            return False
    return bool(addrs)


def check_endpoint(url: str, allow_cloud: bool) -> None:
    """Refuse to send screenshots anywhere except this machine / the private network."""
    host = urlparse(url).hostname or ""
    if allow_cloud or is_local_host(host):
        return
    raise SecurityError(
        f"Refusing to send screenshots to {host or url}: it is not on this machine or the local network. "
        "Analysis is local by default. To use a cloud model anyway, set ALLOW_CLOUD=true (and PROVIDER=gemini)."
    )


_SYNC_MARKERS = ("onedrive", "dropbox", "google drive", "googledrive", "icloud", "icloud drive", "iclouddrive", "mobile documents", "box sync")


def synced_folder(path: Path) -> str | None:
    """Name of the cloud-sync service whose folder contains `path`, if any."""
    resolved = Path(path).expanduser().resolve()
    candidates = [os.environ.get(k) for k in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer")]
    for root in filter(None, candidates):
        try:
            resolved.relative_to(Path(root).resolve())
            return "OneDrive"
        except ValueError:
            pass
    for part in resolved.parts:
        low = part.lower()
        for marker in _SYNC_MARKERS:
            if low == marker or low.startswith(marker + " -") or low.startswith(marker + "-"):
                return marker.title()
    return None


def check_storage(path: Path, allow_synced: bool) -> None:
    service = synced_folder(path)
    if service and not allow_synced:
        raise SecurityError(
            f"{path} is inside a {service} folder, so recordings would be uploaded to the cloud. "
            "Use the default local data folder (unset SESSIONS_DIR), or set ALLOW_SYNCED_DIR=true to override."
        )


# Secrets that turn up in terminals, run commands and configs. Patterns favour precision on well-known
# token shapes; the generic `name=value` rule catches the rest. This reduces leaks, it does not prove none.
# Named group `pre` is kept (the name, so the text still reads), `q` is a quote around the value (kept, so a quoted
# value stays quoted). A bare value stops at a space, quote, comma, semicolon or closing bracket, so the text around it
# keeps its structure.
_NAME = r"(?:[A-Za-z0-9]+[_-])*[A-Za-z0-9]*(?:secret[ _-]?access[ _-]?key(?:[ _-]?base)?|(?:api|access|secret|private|auth|app|encryption|master|signing)[ _-]?key(?:[ _-]?base)?|passphrase|password|passwd|(?<=[_-])pass|(?<=[a-z0-9])(?-i:P)ass|(?-i:PASS)(?=\s*=)|(?<![A-Za-z])pass(?==)|(?:db|pg|sql|smtp|redis|ssh|user|admin|root|ftp|mail)pass|token|secret)"  # ends with the secret word: `token_count` is a metric
_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----(?:(?!-----BEGIN).)*?-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----(?:[ \t]+[A-Za-z0-9+/=_-]+)?(?:[ \t]*\n(?:[ \t]*[A-Za-z][A-Za-z0-9-]*:[^\n]*\n)*(?:[ \t]*\n)*(?:[ \t]*[A-Za-z0-9+/=_-]+[ \t]*(?:\n|\Z))+)?", re.S),  # complete, or unterminated (header + base64 lines only, bounded so repeated headers stay linear)
    re.compile(r"\b(?:sk|pk)-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}\b"),  # Stripe keys
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),  # Google API keys
    re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bwandb_v1_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"(?i)\b(?:Bearer|Basic)\s+(?=[A-Za-z0-9._~+/=-]*[\d./+=])[A-Za-z0-9._~+/=-]{8,}"),  # a short one must look like a token, not a word
    re.compile(r"(?i)(?P<pre>\bAuthorization:\s*(?:Basic|Bearer|Token)\s+)(?!\[REDACTED)[^\s\"']{6,}"),
    re.compile(r"(?i)(?P<pre>\b(?:password|passwd|passphrase|secret|token|api[ _-]?key)\s+(?:(?:(?:\w[\w.-]*,?\s+){0,9}?(?:is|was)|to)\s+)?[\"'`]?)(?=[^\s\"'`]*\d)(?=[^\s\"'`]*[a-z])(?!\[REDACTED)[^\s\"'`,;)]{8,}"),  # "my password is hunter2xyz": a word with letters and digits
    re.compile(r"\bsk_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*)?"),  # JWT
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bxapp-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?i)(?P<pre>--(?:password|passwd|token|secret|api-key|access-token|auth-token)(?:\s+|=))(?:(?P<q>\")(?!\[REDACTED\])[^\"\n]{4,}(?P=q)|(?P<q2>')(?!\[REDACTED\])[^'\n]{4,}(?P=q2)|(?!-|\[REDACTED|(?:flag|option|argument|parameter|and|is|to|the)\b)[^\s\"']{6,})"),
    re.compile(r"(?P<pre>\b[a-z][a-z0-9+.-]*://)[^\s/:@\"']*:[^\s/\"']+(?=@)", re.I),  # scheme://user:password@host
    re.compile(rf"(?i)(?P<pre>(?<![A-Za-z0-9_-])[-_]*{_NAME}[\"']?\s*[:=]\s*)(?:(?P<q>\")(?!\[REDACTED\])[^\"\n]{{4,}}(?P=q)|(?P<q2>')(?!\[REDACTED\])[^'\n]{{4,}}(?P=q2)|(?!\[REDACTED)[^\s\"',;)\]}}>]{{8,}})"),  # not a value already redacted: redact(redact(x)) == redact(x)
    # A 40-hex string is a W&B key or a git hash: keep hashes, remove one named as a key.
    re.compile(r"(?i)(?P<pre>\b(?:wandb|key|token|password|passwd|secret)\w*[\"']?[\s:=\"']{1,4})[0-9a-f]{40}\b"),
    re.compile(r"(?i)(?P<pre>\bwandb\s+login\b[^\n]*?\s)[0-9a-f]{40}\b"),  # wandb login [--relogin ...] <key>
    re.compile(r"(?i)\b[0-9a-f]{40}\b(?=[\s,:;]{0,3}(?:wandb|api[ _-]?key|key|token|password)\b)"),
]


def _replace(m: re.Match) -> str:
    groups = m.groupdict()
    q = groups.get("q") or groups.get("q2") or ""
    return (groups.get("pre") or "") + q + "[REDACTED]" + q


_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|.)")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_HOME = re.compile(r"(?i)(?<![\w~.])(?:[A-Z]:[\\/]+Users[\\/]+|/mnt/[a-z]/Users/|/Users/|(?:/var)?/home/)[^\\/\s\"'`:;,)]+(?:(?: (?-i:[A-Z])[\w.-]*){1,2}(?=[\\/]))?")  # a home folder, and the user's name in it


def redact(text: str) -> str:
    """Replace likely secrets in text with [REDACTED], home folders (and the user name in them) with ~, and remove control characters."""
    text = re.sub("[\ud800-\udfff]", "\ufffd", _CONTROL.sub("", _ANSI.sub("", text)))  # half of a character pair cannot be written to a file
    text = _HOME.sub("~", text)
    for pat in _SECRET_PATTERNS:
        text = pat.sub(_replace, text)
    return text


def redact_data(data):
    """`redact` applied to every string in nested dicts and lists, and to dictionary keys (readout names and labels are free text from a
    screen). Do this before `json.dumps`: a pattern run over serialised JSON can eat a closing quote and break the file. A key that
    redacts to one already present gets a count so no entry is lost."""
    if isinstance(data, str):
        return redact(data)
    if isinstance(data, dict):
        out: dict = {}
        for k, v in data.items():
            key = redact(k) if isinstance(k, str) else k
            n = 1
            while key in out:
                n += 1
                key = f"{redact(k)} ({n})"
            out[key] = redact_data(v)
        return out
    if isinstance(data, (list, tuple)):
        return [redact_data(v) for v in data]
    return data
