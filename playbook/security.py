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


_SYNC_MARKERS = ("onedrive", "dropbox", "google drive", "googledrive", "icloud", "icloud drive", "mobile documents", "box sync")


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
# token shapes; the generic `key=value` rule catches the rest. This reduces leaks, it does not prove none.
_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\b(?:sk|pk)-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"(?i)(?:api[_-]?key|token|secret|password|passwd)\s*[:=]\s*\S{8,}"),
    re.compile(r"(?i)(WANDB_API_KEY\s*=\s*)\S+"),
    re.compile(r"\b[0-9a-f]{40}\b"),  # W&B keys and git-style hashes: a 40-hex string is never worth keeping
]


def redact(text: str) -> str:
    """Replace likely secrets in text with [REDACTED]."""
    for pat in _SECRET_PATTERNS:
        text = pat.sub(lambda m: (m.group(1) if pat.groups else "") + "[REDACTED]", text)
    return text
