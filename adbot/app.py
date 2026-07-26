"""
TELEGRAM ADBOT - Terminal Edition
=================================

A Claude Code style terminal UI for running Telegram advertisement forwarding
across multiple accounts.

Everything lives in this one file, organised into classes:

    Paths              file locations
    Store              config.json persistence (global + per account)
    StateStore         skiplist / spam / banned / needs-login, with expiry
    FileLogger         logs/adbot.log  (never writes to the terminal)
    MessageLink        builds t.me links for forwarded messages
    ErrorPolicy        maps every Telegram error to a concrete action
    TelegramLogChannel posts success-only logs to your bot channel
    ProfileManager     name / bio / username / profile photo
    AddListJoiner      shareable chat folder (t.me/addlist/...) joining
    AdAccount          one Telegram account: login, forward, cycle
    Engine             runs all accounts in parallel, staggered
    UI                 prompt_toolkit interface + slash commands

Accounts are identified by the last digits of their phone number.

Run with:  python main.py
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import queue
import random
import re
import string
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

# ---------------------------------------------------------------------------
# Third party
# ---------------------------------------------------------------------------

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

try:
    from PIL import Image, ImageOps

    # Pillow moved the resampling constants in 9.1; support both spellings.
    LANCZOS = getattr(
        getattr(Image, "Resampling", Image), "LANCZOS", getattr(Image, "LANCZOS", 1)
    )
except ImportError:  # pragma: no cover
    Image = None
    ImageOps = None
    LANCZOS = 1

from telethon import TelegramClient, errors, functions, types, utils
from telethon.sessions import StringSession


# ===========================================================================
#  Paths & constants
# ===========================================================================

ORANGE = "#ff8c42"

# Telegram hard limits we design around.
BIO_MAX_LEN = 70
FIRST_NAME_MAX_LEN = 64
LAST_NAME_MAX_LEN = 64
USERNAME_MIN_LEN = 5
USERNAME_MAX_LEN = 32
PFP_MIN_SIDE = 160          # Telegram rejects profile photos smaller than this
PFP_TARGET_SIDE = 800       # what we upscale/downscale square crops to
ADDLIST_CHUNK = 50          # peers per JoinChatlistInvite call

# Set by main.py once the licence gate has passed. The UI reads it for /license
# and the greeting; the app never gates on it again, that already happened.
LICENSE_STATE: Any = None


class Paths:
    """
    Resolves every file the app touches. Frozen-exe safe.

    Frozen  -> everything sits next to AdBot.exe.
    Source  -> everything sits in the repo root (this file is adbot/app.py, so
               the root is one level up).

    Runtime directories are created on demand and are all gitignored; a fresh
    clone or a freshly copied exe builds its own tree on first launch.
    """

    @staticmethod
    def base() -> Path:
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent
        return Path(__file__).resolve().parent.parent

    @classmethod
    def data_dir(cls) -> Path:
        return cls.base() / "data"

    @classmethod
    def sessions_dir(cls) -> Path:
        return cls.base() / "sessions"

    @classmethod
    def logs_dir(cls) -> Path:
        return cls.base() / "logs"

    @classmethod
    def cache_dir(cls) -> Path:
        return cls.base() / "cache"

    @classmethod
    def groups_file(cls) -> Path:
        return cls.base() / "GROUPS.txt"

    @classmethod
    def logs_file(cls) -> Path:
        return cls.logs_dir() / "adbot.log"

    @classmethod
    def config_file(cls) -> Path:
        return cls.data_dir() / "config.json"

    @classmethod
    def state_file(cls) -> Path:
        return cls.data_dir() / "state.json"

    @classmethod
    def session_file(cls, account_id: str) -> Path:
        return cls.sessions_dir() / f"{account_id}.session"

    @classmethod
    def runtime_dirs(cls) -> Tuple[Path, ...]:
        return (cls.data_dir(), cls.sessions_dir(), cls.logs_dir(), cls.cache_dir())

    @classmethod
    def ensure(cls) -> None:
        for directory in cls.runtime_dirs():
            directory.mkdir(parents=True, exist_ok=True)
        for f in (cls.groups_file(), cls.logs_file()):
            if not f.exists():
                f.touch()


def now_ts() -> float:
    return time.time()


def human_duration(seconds: float) -> str:
    """1h 05m style formatting, used all over the UI."""
    seconds = int(max(0, seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    hours, rem = divmod(seconds, 3600)
    if hours < 24:
        return f"{hours}h {rem // 60:02d}m"
    days, rem_h = divmod(hours, 24)
    return f"{days}d {rem_h:02d}h"


def word_case(text: str) -> str:
    """
    Capitalise the first letter of each word for UI text.

    Tokens that carry meaning in their exact form are left alone: links,
    file paths, @usernames, /commands, snake_case keys and anything with a
    digit or capital already in it. So 'set the api_id' becomes
    'Set The api_id' rather than 'Set The Api_id'.
    """
    keep = set("/@:._\\+&")
    out: List[str] = []
    for token in str(text).split(" "):
        if not token:
            out.append(token)
            continue
        core = token.strip("(),'\"[]")
        # Trailing sentence punctuation is not "interior" punctuation, so
        # "remember." still gets capitalised while "LOGS.txt" does not.
        probe = core.rstrip(".,!?;:")
        if (
            any(ch in keep for ch in probe)
            or any(ch.isdigit() for ch in probe)
            or any(ch.isupper() for ch in probe)
        ):
            out.append(token)
            continue
        index = 0
        while index < len(token) and not token[index].isalpha():
            index += 1
        if index < len(token):
            token = token[:index] + token[index].upper() + token[index + 1 :]
        out.append(token)
    return " ".join(out)


def atomic_write_json(path: Path, payload: Any) -> None:
    """Write via a temp file + os.replace so a crash can't truncate config."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


# ===========================================================================
#  Store - config.json
# ===========================================================================

DEFAULT_GLOBAL: Dict[str, Any] = {
    "api_id": "",
    "api_hash": "",
    "forward_url": "",          # source message link, used when account has none
    "msg_delay": 20,            # seconds between each forward
    "cycle_delay": 1800,        # seconds between full cycles
    "stagger": 60,              # seconds between account starts
    "join_delay": 20,           # seconds between addlist join chunks
    "log_bot_token": "",
    "log_channel": "",
    "addlist_url": "",
    "skip_expiry_hours": 24,    # how long a recoverable group stays skipped
    "spam_cooldown_hours": 24,  # how long a spam-flagged account rests
    "flood_threshold": 3600,    # FloodWait above this = spam cooldown
}

DEFAULT_ACCOUNT: Dict[str, Any] = {
    "phone": "",
    "password": "",
    "forward_url": "",          # "" means inherit the global one
    "msg_delay": None,          # None means inherit
    "cycle_delay": None,
    "enabled": True,
    "username": "",
    "display_name": "",
    "user_id": 0,
    "added_at": 0.0,
}

# Per-account keys that fall back to the global value when unset.
INHERITABLE = ("forward_url", "msg_delay", "cycle_delay")


class Store:
    """config.json: global settings plus a dict of accounts keyed by phone suffix."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = {"global": dict(DEFAULT_GLOBAL), "accounts": {}}
        self.load()

    # -- persistence --------------------------------------------------------

    def load(self) -> None:
        with self._lock:
            path = Paths.config_file()
            data: Dict[str, Any] = {}
            if path.exists():
                try:
                    with path.open("r", encoding="utf-8") as fh:
                        data = json.load(fh)
                except Exception:
                    data = {}
            if not isinstance(data, dict):
                data = {}

            glob = data.get("global")
            if not isinstance(glob, dict):
                glob = {}
            for key, val in DEFAULT_GLOBAL.items():
                glob.setdefault(key, val)

            accounts = data.get("accounts")
            if not isinstance(accounts, dict):
                accounts = {}
            for acc_id, acc in list(accounts.items()):
                if not isinstance(acc, dict):
                    accounts[acc_id] = dict(DEFAULT_ACCOUNT)
                    continue
                for key, val in DEFAULT_ACCOUNT.items():
                    acc.setdefault(key, val)
                # We never need the 2FA password once a session exists, so
                # drop any that an older config left sitting on disk.
                if acc.get("password"):
                    acc["password"] = ""

            self._data = {"global": glob, "accounts": accounts}
            self.save()

    def save(self) -> None:
        with self._lock:
            atomic_write_json(Paths.config_file(), self._data)

    # -- global -------------------------------------------------------------

    def get_global(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data["global"].get(key, DEFAULT_GLOBAL.get(key, default))

    def set_global(self, key: str, value: Any) -> None:
        with self._lock:
            self._data["global"][key] = value
            self.save()

    def has_api(self) -> bool:
        return bool(str(self.get_global("api_id", "")).strip()) and bool(
            str(self.get_global("api_hash", "")).strip()
        )

    def api_pair(self) -> Tuple[int, str]:
        api_id = str(self.get_global("api_id", "")).strip()
        api_hash = str(self.get_global("api_hash", "")).strip()
        return int(api_id) if api_id.isdigit() else 0, api_hash

    # -- accounts -----------------------------------------------------------

    def accounts(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return json.loads(json.dumps(self._data["accounts"]))

    def account_ids(self) -> List[str]:
        with self._lock:
            return list(self._data["accounts"].keys())

    def account(self, acc_id: str) -> Dict[str, Any]:
        with self._lock:
            return dict(self._data["accounts"].get(acc_id, {}))

    def exists(self, acc_id: str) -> bool:
        with self._lock:
            return acc_id in self._data["accounts"]

    def allocate_id(self, phone: str) -> str:
        """
        Account ids are the last 3 digits of the phone number. If two numbers
        collide we widen to 4, 5, ... digits until the id is unique; if the
        numbers are genuinely identical we fall back to a -2, -3 suffix.
        """
        digits = re.sub(r"\D", "", phone or "")
        with self._lock:
            taken = set(self._data["accounts"].keys())
        if not digits:
            base = "acc"
            idx = 1
            while f"{base}{idx}" in taken:
                idx += 1
            return f"{base}{idx}"

        # Start at 3 digits, but never ask for more digits than we have.
        for width in range(min(3, len(digits)), len(digits) + 1):
            candidate = digits[-width:]
            if candidate not in taken:
                return candidate

        base = digits[-3:] if len(digits) >= 3 else digits
        idx = 2
        while f"{base}-{idx}" in taken:
            idx += 1
        return f"{base}-{idx}"

    def find_by_phone(self, phone: str) -> Optional[str]:
        """Returns an existing account id for this exact phone number, if any."""
        target = re.sub(r"\D", "", phone or "")
        if not target:
            return None
        with self._lock:
            for acc_id, acc in self._data["accounts"].items():
                if re.sub(r"\D", "", str(acc.get("phone", ""))) == target:
                    return acc_id
        return None

    def upsert_account(self, acc_id: str, values: Dict[str, Any]) -> None:
        with self._lock:
            acc = self._data["accounts"].get(acc_id)
            if not isinstance(acc, dict):
                acc = dict(DEFAULT_ACCOUNT)
                acc["added_at"] = now_ts()
            acc.update(values)
            for key, val in DEFAULT_ACCOUNT.items():
                acc.setdefault(key, val)
            self._data["accounts"][acc_id] = acc
            self.save()

    def delete_account(self, acc_id: str) -> bool:
        with self._lock:
            if acc_id not in self._data["accounts"]:
                return False
            del self._data["accounts"][acc_id]
            self.save()
        try:
            Paths.session_file(acc_id).unlink(missing_ok=True)
        except Exception:
            pass
        return True

    def resolve(self, acc_id: str, key: str) -> Any:
        """Per-account value when set, otherwise the global one."""
        acc = self.account(acc_id)
        val = acc.get(key)
        if key in INHERITABLE:
            if val in (None, "", 0):
                return self.get_global(key)
            return val
        if val is None:
            return self.get_global(key)
        return val

    def label(self, acc_id: str) -> str:
        """What the user sees: @username when known, else the phone suffix."""
        acc = self.account(acc_id)
        username = str(acc.get("username", "") or "").strip()
        if username:
            return f"@{username}"
        return acc_id


# ===========================================================================
#  StateStore - state.json (skiplist, spam, banned, needs-login)
# ===========================================================================

# Account availability states
ACC_OK = "ok"
ACC_SPAM = "spam"
ACC_BANNED = "banned"
ACC_RELOGIN = "needs_login"
ACC_DISABLED = "disabled"


class StateStore:
    """
    Tracks everything that should stop us re-trying something.

    skiplist[account_id][chat_key] = {reason, until|None, at}
        until=None  -> permanent, only cleared by hand
        until=<ts>  -> expires and is retried automatically

    spam[account_id]        = {until, reason}   auto-recovers
    banned[account_id]      = {at, reason}      permanent
    needs_login[account_id] = {at, reason}      cleared on successful login
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._data: Dict[str, Any] = {
            "skiplist": {},
            "spam": {},
            "banned": {},
            "needs_login": {},
        }
        self.load()

    def load(self) -> None:
        with self._lock:
            path = Paths.state_file()
            data: Dict[str, Any] = {}
            if path.exists():
                try:
                    with path.open("r", encoding="utf-8") as fh:
                        data = json.load(fh)
                except Exception:
                    data = {}
            if not isinstance(data, dict):
                data = {}
            for key in ("skiplist", "spam", "banned", "needs_login"):
                if not isinstance(data.get(key), dict):
                    data[key] = {}
            self._data = data
            self.save()

    def save(self) -> None:
        with self._lock:
            atomic_write_json(Paths.state_file(), self._data)

    # -- skiplist -----------------------------------------------------------

    def add_skip(
        self, acc_id: str, chat_key: str, reason: str, until: Optional[float]
    ) -> None:
        with self._lock:
            bucket = self._data["skiplist"].setdefault(acc_id, {})
            bucket[chat_key] = {"reason": reason, "until": until, "at": now_ts()}
            self.save()

    def is_skipped(self, acc_id: str, chat_key: str) -> bool:
        """Expiry is evaluated on read, so recovery needs no background job."""
        with self._lock:
            entry = self._data["skiplist"].get(acc_id, {}).get(chat_key)
            if not entry:
                return False
            until = entry.get("until")
            if until is None:
                return True
            if now_ts() >= float(until):
                del self._data["skiplist"][acc_id][chat_key]
                self.save()
                return False
            return True

    def skips_for(self, acc_id: str) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            bucket = dict(self._data["skiplist"].get(acc_id, {}))
        live: Dict[str, Dict[str, Any]] = {}
        for chat_key, entry in bucket.items():
            until = entry.get("until")
            if until is not None and now_ts() >= float(until):
                continue
            live[chat_key] = entry
        return live

    def all_skips(self) -> Dict[str, Dict[str, Dict[str, Any]]]:
        with self._lock:
            account_ids = list(self._data["skiplist"].keys())
        return {acc_id: self.skips_for(acc_id) for acc_id in account_ids}

    def clear_skips(self, acc_id: Optional[str] = None) -> int:
        with self._lock:
            if acc_id is None:
                count = sum(len(v) for v in self._data["skiplist"].values())
                self._data["skiplist"] = {}
            else:
                count = len(self._data["skiplist"].get(acc_id, {}))
                self._data["skiplist"].pop(acc_id, None)
            self.save()
            return count

    # -- account flags ------------------------------------------------------

    def mark_spam(self, acc_id: str, seconds: float, reason: str) -> None:
        with self._lock:
            self._data["spam"][acc_id] = {
                "until": now_ts() + max(60.0, float(seconds)),
                "reason": reason,
            }
            self.save()

    def mark_banned(self, acc_id: str, reason: str) -> None:
        with self._lock:
            self._data["banned"][acc_id] = {"at": now_ts(), "reason": reason}
            self._data["spam"].pop(acc_id, None)
            self.save()

    def mark_needs_login(self, acc_id: str, reason: str) -> None:
        with self._lock:
            self._data["needs_login"][acc_id] = {"at": now_ts(), "reason": reason}
            self.save()

    def clear_account_flags(self, acc_id: str) -> None:
        with self._lock:
            self._data["spam"].pop(acc_id, None)
            self._data["banned"].pop(acc_id, None)
            self._data["needs_login"].pop(acc_id, None)
            self.save()

    def spam_remaining(self, acc_id: str, purge: bool = False) -> float:
        """
        Seconds left on a spam cooldown, 0 if none.

        Read-only by default: this is called from the UI render loop once a
        second, and purging there would mean a disk write per frame. Callers
        that are already changing state pass purge=True.
        """
        with self._lock:
            entry = self._data["spam"].get(acc_id)
            if not entry:
                return 0.0
            remaining = float(entry.get("until", 0)) - now_ts()
            if remaining <= 0:
                if purge:
                    del self._data["spam"][acc_id]
                    self.save()
                return 0.0
            return remaining

    def status_of(self, acc_id: str, enabled: bool = True) -> Tuple[str, str]:
        """Returns (state, detail) for the side panel and /status. Never writes."""
        with self._lock:
            banned = self._data["banned"].get(acc_id)
            relogin = self._data["needs_login"].get(acc_id)
        if banned:
            return ACC_BANNED, str(banned.get("reason", ""))
        remaining = self.spam_remaining(acc_id)
        if remaining > 0:
            return ACC_SPAM, f"{human_duration(remaining)} left"
        if relogin:
            return ACC_RELOGIN, str(relogin.get("reason", ""))
        if not enabled:
            return ACC_DISABLED, ""
        return ACC_OK, ""

    def is_usable(self, acc_id: str, enabled: bool = True) -> bool:
        state, _ = self.status_of(acc_id, enabled)
        return state == ACC_OK


# ===========================================================================
#  FileLogger - logs/adbot.log
# ===========================================================================


class FileLogger:
    """
    Every event lands here: successes, errors, waits, everything.
    Deliberately never touches stdout - the terminal shows UI only.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def log(self, level: str, message: str, account: Optional[str] = None) -> None:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        who = f"[{account}] " if account else ""
        line = f"[{stamp}] [{level.upper():<7}] {who}{message}\n"
        try:
            with self._lock:
                with Paths.logs_file().open("a", encoding="utf-8") as fh:
                    fh.write(line)
        except Exception:
            # Logging must never take the bot down.
            pass

    def info(self, msg: str, account: Optional[str] = None) -> None:
        self.log("info", msg, account)

    def success(self, msg: str, account: Optional[str] = None) -> None:
        self.log("success", msg, account)

    def warning(self, msg: str, account: Optional[str] = None) -> None:
        self.log("warning", msg, account)

    def error(self, msg: str, account: Optional[str] = None) -> None:
        self.log("error", msg, account)

    def exception(self, msg: str, exc: BaseException, account: Optional[str] = None) -> None:
        detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self.log("error", f"{msg}\n{detail.rstrip()}", account)

    def tail(self, lines: int = 20) -> List[str]:
        try:
            with Paths.logs_file().open("r", encoding="utf-8", errors="replace") as fh:
                return fh.readlines()[-lines:]
        except Exception:
            return []


# ===========================================================================
#  GroupList - GROUPS.txt
# ===========================================================================


class GroupList:
    """
    Reads the user-maintained forward-target list. One link per line.

    Cached against the file's mtime+size: the status bar asks for this once a
    second, and re-reading the file every frame is wasteful for no benefit.
    Editing GROUPS.txt still takes effect immediately.
    """

    _cache: Optional[List[str]] = None
    _stamp: Optional[Tuple[float, int]] = None
    _lock = threading.RLock()

    @staticmethod
    def load() -> List[str]:
        path = Paths.groups_file()
        if not path.exists():
            return []
        try:
            info = path.stat()
            stamp = (info.st_mtime, info.st_size)
        except OSError:
            stamp = None

        with GroupList._lock:
            if stamp is not None and GroupList._stamp == stamp and GroupList._cache is not None:
                return list(GroupList._cache)

        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            return []
        out: List[str] = []
        seen = set()
        for line in raw.splitlines():
            link = line.strip()
            if not link or link.startswith("#"):
                continue
            if link in seen:
                continue
            seen.add(link)
            out.append(link)

        with GroupList._lock:
            GroupList._cache = list(out)
            GroupList._stamp = stamp
        return out


# ===========================================================================
#  Target - parsing a t.me link into something Telethon can use
# ===========================================================================


@dataclass
class Target:
    """A parsed forward destination."""

    raw: str
    username: Optional[str] = None       # public @name
    invite_hash: Optional[str] = None    # t.me/+xxxx or /joinchat/xxxx
    channel_id: Optional[int] = None     # t.me/c/<id>/...
    topic_id: Optional[int] = None       # forum topic

    @property
    def key(self) -> str:
        """Stable identity used as the skiplist key."""
        if self.username:
            base = self.username.lower()
        elif self.channel_id:
            base = f"c{self.channel_id}"
        elif self.invite_hash:
            base = f"+{self.invite_hash}"
        else:
            base = self.raw.lower()
        return f"{base}/{self.topic_id}" if self.topic_id else base

    @property
    def display(self) -> str:
        if self.username:
            name = self.username
        elif self.channel_id:
            name = f"c/{self.channel_id}"
        else:
            name = self.raw
        return f"{name} (topic {self.topic_id})" if self.topic_id else name


class TargetParser:
    """
    Accepts every shape a group link realistically arrives in:
        https://t.me/name
        https://t.me/name/12          -> forum topic 12
        t.me/c/1234567890/55          -> private channel, topic 55
        https://t.me/+AbCdEf          -> invite hash
        https://t.me/joinchat/AbCdEf
        @name  /  name
    """

    @staticmethod
    def parse(link: str) -> Optional[Target]:
        raw = (link or "").strip()
        if not raw:
            return None

        if raw.startswith("@"):
            return Target(raw=raw, username=raw[1:])

        work = raw
        if "//" not in work:
            work = "https://" + work
        try:
            parsed = urlparse(work)
        except Exception:
            return None

        host = (parsed.netloc or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host not in ("t.me", "telegram.me", "telegram.dog"):
            # Not a URL at all - treat the whole thing as a username.
            if re.fullmatch(r"[A-Za-z0-9_]{4,32}", raw):
                return Target(raw=raw, username=raw)
            return None

        parts = [p for p in (parsed.path or "").strip("/").split("/") if p]
        if not parts:
            return None

        head = parts[0]

        if head.startswith("+"):
            return Target(raw=raw, invite_hash=head[1:])
        if head == "joinchat" and len(parts) >= 2:
            return Target(raw=raw, invite_hash=parts[1])
        if head == "c" and len(parts) >= 2:
            try:
                channel_id = int(parts[1])
            except ValueError:
                return None
            topic = None
            if len(parts) >= 3:
                try:
                    topic = int(parts[2])
                except ValueError:
                    topic = None
            return Target(raw=raw, channel_id=channel_id, topic_id=topic)

        topic = None
        if len(parts) >= 2:
            try:
                topic = int(parts[1])
            except ValueError:
                topic = None
        return Target(raw=raw, username=head, topic_id=topic)


class SourceRef:
    """The /msg link: which channel and which message id to forward."""

    def __init__(self, chat: Any, message_id: int) -> None:
        self.chat = chat
        self.message_id = message_id

    @staticmethod
    def parse(link: str) -> Optional["SourceRef"]:
        target = TargetParser.parse(link)
        if not target:
            return None
        # For a source link the trailing number is the message id, not a topic.
        if target.username and target.topic_id:
            return SourceRef(target.username, target.topic_id)
        if target.channel_id and target.topic_id:
            return SourceRef(int(f"-100{target.channel_id}"), target.topic_id)
        return None


# ===========================================================================
#  MessageLink
# ===========================================================================


class MessageLink:
    """Builds a public t.me link for a message we just posted."""

    @staticmethod
    def username_of(entity: Any) -> Optional[str]:
        username = getattr(entity, "username", None)
        if username:
            return str(username)
        # Telegram supports multiple usernames per chat; take the first active.
        usernames = getattr(entity, "usernames", None)
        if usernames:
            for item in usernames:
                name = getattr(item, "username", None)
                if name:
                    return str(name)
        return None

    @staticmethod
    def build(entity: Any, message_id: int, topic_id: Optional[int] = None) -> str:
        username = MessageLink.username_of(entity)
        if username:
            base = f"https://t.me/{username}"
        else:
            try:
                peer_id = utils.get_peer_id(entity)
            except Exception:
                peer_id = getattr(entity, "id", 0)
            raw = str(peer_id)
            if raw.startswith("-100"):
                raw = raw[4:]
            else:
                raw = raw.lstrip("-")
            base = f"https://t.me/c/{raw}"
        if topic_id:
            return f"{base}/{topic_id}/{message_id}"
        return f"{base}/{message_id}"

    @staticmethod
    def display_name(entity: Any) -> str:
        """'FORWARDED TO {x}' - username without @, else the title."""
        username = MessageLink.username_of(entity)
        if username:
            return username
        title = getattr(entity, "title", None)
        if title:
            return str(title)
        # Bare InputPeer types carry channel_id/chat_id rather than id.
        try:
            return str(utils.get_peer_id(entity))
        except Exception:
            return str(getattr(entity, "id", "unknown"))


# ===========================================================================
#  ErrorPolicy
# ===========================================================================

# Action kinds
ACT_RETRY = "retry"                  # wait `seconds`, then try the same target again
ACT_SKIP_PERMANENT = "skip_perm"     # this group will never work - skip forever
ACT_SKIP_TIMED = "skip_timed"        # temporarily broken - retry after `seconds`
ACT_ACCOUNT_SPAM = "acc_spam"        # account is rate-flagged - cool down
ACT_ACCOUNT_BANNED = "acc_banned"    # account is dead - never use again
ACT_ACCOUNT_RELOGIN = "acc_relogin"  # session invalid - user must /login
ACT_SOURCE_ERROR = "source_error"    # the /msg message is gone - stop the cycle
ACT_ABORT = "abort"                  # stop this operation, keep the account
ACT_SKIP_ONCE = "skip_once"          # skip this target this cycle only


@dataclass
class Action:
    kind: str
    reason: str
    seconds: float = 0.0
    fatal_to_cycle: bool = False


class ErrorPolicy:
    """
    Single place that decides what to do about any exception raised while
    talking to Telegram. Everything else just does what this returns.
    """

    # Groups that can never work again.
    PERMANENT = (
        errors.ChannelPrivateError,
        errors.ChannelInvalidError,
        errors.PeerIdInvalidError,
        errors.ChatIdInvalidError,
        errors.UsernameNotOccupiedError,
        errors.UsernameInvalidError,
        errors.ChatForwardsRestrictedError,
        errors.TopicDeletedError,
        errors.InviteHashExpiredError,
        errors.InviteHashInvalidError,
    )

    # Groups that are blocked for us right now but may recover.
    TIMED = (
        errors.UserBannedInChannelError,
        errors.ChatWriteForbiddenError,
        errors.ChatGuestSendForbiddenError,
        errors.ChatAdminRequiredError,
        errors.ChatRestrictedError,
        errors.ChatSendMediaForbiddenError,
        errors.ChatSendPlainForbiddenError,
        errors.ChatSendPhotosForbiddenError,
        errors.ChatSendGifsForbiddenError,
        errors.ChatSendStickersForbiddenError,
        errors.ChatSendVoicesForbiddenError,
    )

    # The account itself is finished.
    BANNED = (
        errors.UserDeactivatedBanError,
        errors.UserDeactivatedError,
        errors.PhoneNumberBannedError,
    )

    # Session is invalid but the account may be fine.
    RELOGIN = (
        errors.AuthKeyUnregisteredError,
        errors.SessionRevokedError,
        errors.SessionExpiredError,
        errors.AuthKeyDuplicatedError,
    )

    # The /msg source message is unusable.
    SOURCE = (
        errors.MessageIdInvalidError,
        errors.MessageNotModifiedError,
    )

    PAID_RE = re.compile(r"ALLOW_PAYMENT_REQUIRED(?:_(\d+))?", re.IGNORECASE)

    def __init__(self, store: Store) -> None:
        self.store = store

    # -- helpers ------------------------------------------------------------

    def _skip_seconds(self) -> float:
        try:
            return float(self.store.get_global("skip_expiry_hours", 24)) * 3600.0
        except Exception:
            return 24 * 3600.0

    def _spam_seconds(self) -> float:
        try:
            return float(self.store.get_global("spam_cooldown_hours", 24)) * 3600.0
        except Exception:
            return 24 * 3600.0

    def _flood_threshold(self) -> float:
        try:
            return float(self.store.get_global("flood_threshold", 3600))
        except Exception:
            return 3600.0

    @classmethod
    def paid_stars(cls, exc: BaseException) -> Optional[int]:
        """
        Telegram's paid-message error is not in Telethon 1.44's generated error
        list, so it arrives as a plain RPCError and has to be matched on text.
        Format: ALLOW_PAYMENT_REQUIRED_<stars>  (HTTP 403)
        """
        message = getattr(exc, "message", None) or str(exc)
        match = cls.PAID_RE.search(str(message))
        if not match:
            return None
        try:
            return int(match.group(1)) if match.group(1) else 0
        except (TypeError, ValueError):
            return 0

    # -- the classifier -----------------------------------------------------

    def classify(self, exc: BaseException) -> Action:
        # --- paid groups: detect before the generic RPCError branch ---------
        stars = self.paid_stars(exc)
        if stars is not None:
            return Action(
                ACT_SKIP_TIMED,
                f"group charges {stars} stars per message - never paying, skipped",
                self._skip_seconds(),
            )

        # --- flood / slow mode ---------------------------------------------
        if isinstance(exc, errors.SlowModeWaitError):
            seconds = float(getattr(exc, "seconds", 60) or 60)
            if seconds <= 60:
                return Action(ACT_RETRY, f"slow mode {int(seconds)}s", seconds)
            return Action(ACT_SKIP_TIMED, f"slow mode {int(seconds)}s", seconds)

        if isinstance(exc, errors.PeerFloodError):
            return Action(
                ACT_ACCOUNT_SPAM,
                "spam-flagged by Telegram (PeerFlood)",
                self._spam_seconds(),
                fatal_to_cycle=True,
            )

        if isinstance(exc, (errors.FloodWaitError, errors.FloodPremiumWaitError)):
            seconds = float(getattr(exc, "seconds", 0) or 0)
            if seconds > self._flood_threshold():
                return Action(
                    ACT_ACCOUNT_SPAM,
                    f"flood wait {human_duration(seconds)} - cooling down",
                    seconds,
                    fatal_to_cycle=True,
                )
            return Action(ACT_RETRY, f"flood wait {int(seconds)}s", seconds)

        if isinstance(exc, errors.TakeoutInitDelayError):
            seconds = float(getattr(exc, "seconds", 60) or 60)
            return Action(ACT_RETRY, f"takeout delay {int(seconds)}s", seconds)

        # --- account level --------------------------------------------------
        if isinstance(exc, self.BANNED):
            return Action(
                ACT_ACCOUNT_BANNED,
                f"account banned ({type(exc).__name__})",
                fatal_to_cycle=True,
            )

        if isinstance(exc, self.RELOGIN):
            return Action(
                ACT_ACCOUNT_RELOGIN,
                f"session invalid ({type(exc).__name__}) - re-login needed",
                fatal_to_cycle=True,
            )

        # --- capacity -------------------------------------------------------
        if isinstance(exc, (errors.ChannelsTooMuchError, errors.UserChannelsTooMuchError)):
            return Action(
                ACT_ABORT,
                "account is in too many chats (Telegram's ~500 limit)",
                fatal_to_cycle=True,
            )

        # --- source message -------------------------------------------------
        if isinstance(exc, self.SOURCE):
            return Action(
                ACT_SOURCE_ERROR,
                "source message is invalid or deleted - re-set it with /msg",
                fatal_to_cycle=True,
            )

        # --- group level ----------------------------------------------------
        if isinstance(exc, self.PERMANENT):
            return Action(
                ACT_SKIP_PERMANENT, self.describe(exc)
            )

        if isinstance(exc, self.TIMED):
            return Action(ACT_SKIP_TIMED, self.describe(exc), self._skip_seconds())

        if isinstance(exc, errors.InviteRequestSentError):
            return Action(ACT_SKIP_TIMED, "join request sent, awaiting approval", self._skip_seconds())

        if isinstance(exc, errors.UserAlreadyParticipantError):
            return Action(ACT_SKIP_ONCE, "already a participant")

        # --- transient network / server -------------------------------------
        if isinstance(exc, (errors.ServerError, errors.TimedOutError)):
            return Action(ACT_RETRY, f"telegram server issue ({type(exc).__name__})", 5)

        if isinstance(exc, (ConnectionError, asyncio.TimeoutError, OSError)):
            return Action(ACT_RETRY, f"network issue ({type(exc).__name__})", 5)

        if isinstance(exc, ValueError):
            # Telethon raises ValueError for unresolvable usernames/entities.
            return Action(ACT_SKIP_PERMANENT, f"cannot resolve target: {exc}")

        if isinstance(exc, errors.RPCError):
            return Action(ACT_SKIP_TIMED, f"telegram error: {self.describe(exc)}", 3600)

        return Action(ACT_SKIP_ONCE, f"unexpected error: {type(exc).__name__}: {exc}")

    @staticmethod
    def describe(exc: BaseException) -> str:
        """Short human sentence for the log line."""
        table = {
            errors.ChannelPrivateError: "group is private or we were removed",
            errors.ChannelInvalidError: "invalid or broken group link",
            errors.PeerIdInvalidError: "invalid peer id",
            errors.ChatIdInvalidError: "invalid chat id",
            errors.UsernameNotOccupiedError: "username does not exist",
            errors.UsernameInvalidError: "invalid username",
            errors.ChatForwardsRestrictedError: "group blocks forwarding (content protection)",
            errors.TopicDeletedError: "forum topic was deleted",
            errors.InviteHashExpiredError: "invite link expired",
            errors.InviteHashInvalidError: "invite link invalid",
            errors.UserBannedInChannelError: "account is banned in this group",
            errors.ChatWriteForbiddenError: "no permission to post here",
            errors.ChatGuestSendForbiddenError: "must join the group before posting",
            errors.ChatAdminRequiredError: "admin rights required",
            errors.ChatRestrictedError: "group is restricted",
            errors.ChatSendMediaForbiddenError: "media not allowed here",
            errors.ChatSendPlainForbiddenError: "text messages not allowed here",
            errors.ChatSendPhotosForbiddenError: "photos not allowed here",
            errors.ChatSendGifsForbiddenError: "GIFs not allowed here",
            errors.ChatSendStickersForbiddenError: "stickers not allowed here",
            errors.ChatSendVoicesForbiddenError: "voice messages not allowed here",
        }
        for exc_type, text in table.items():
            if isinstance(exc, exc_type):
                return text
        message = getattr(exc, "message", None)
        return str(message or exc)


# ===========================================================================
#  TelegramLogChannel - success-only logs to your bot channel
# ===========================================================================


class TelegramLogChannel:
    """
    Posts ONLY successful forwards, in exactly the requested format:

        FORWARDED TO groupname

        Message link : click here      <- 'click here' is the hyperlink

    Runs on its own worker thread so a slow Bot API call never stalls a cycle.
    """

    def __init__(self, store: Store, logger: FileLogger) -> None:
        self.store = store
        self.logger = logger
        self._queue: "queue.Queue[Optional[Tuple[str, str]]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._queue.put(None)

    def configured(self) -> bool:
        return bool(
            str(self.store.get_global("log_bot_token", "")).strip()
            and str(self.store.get_global("log_channel", "")).strip()
        )

    @staticmethod
    def _escape(text: str) -> str:
        return (
            str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        )

    def format_success(self, chat_display: str, link: str) -> str:
        name = self._escape(str(chat_display).lstrip("@"))
        return (
            f"FORWARDED TO {name}\n\n"
            f'Message link : <a href="{self._escape(link)}">click here</a>'
        )

    def post_success(self, chat_display: str, link: str) -> None:
        if not self.configured():
            return
        self._queue.put(("success", self.format_success(chat_display, link)))

    def post_raw(self, text: str) -> None:
        if not self.configured():
            return
        self._queue.put(("raw", text))

    def send_now(self, text: str) -> Tuple[bool, str]:
        """Synchronous send, used by the /logs test step."""
        token = str(self.store.get_global("log_bot_token", "")).strip()
        channel = str(self.store.get_global("log_channel", "")).strip()
        if not token or not channel:
            return False, "bot token or channel not set"
        if requests is None:
            return False, "the 'requests' package is not installed"
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={
                    "chat_id": channel,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
                timeout=15,
            )
            payload = {}
            try:
                payload = response.json()
            except Exception:
                pass
            if response.status_code == 200 and payload.get("ok"):
                return True, "sent"
            return False, str(payload.get("description") or f"HTTP {response.status_code}")
        except Exception as exc:
            return False, str(exc)

    def _worker(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            if item is None:
                break
            _, text = item
            ok, detail = self.send_now(text)
            if not ok:
                self.logger.warning(f"Log channel post failed: {detail}")


# ===========================================================================
#  ProfileManager
# ===========================================================================


@dataclass
class ProfileResult:
    ok: bool
    detail: str


class ProfileManager:
    """Name / bio / username / profile photo, with all the fiddly bits handled."""

    def __init__(self, logger: FileLogger) -> None:
        self.logger = logger

    # -- photo --------------------------------------------------------------

    @staticmethod
    def convert_photo(src_path: str) -> io.BytesIO:
        """
        Telegram is picky about profile photos: it wants a square-ish JPEG and
        rejects anything under 160px. We normalise whatever the user gives us:
        fix EXIF rotation, flatten transparency onto white, centre-crop to a
        square, then resize to a known-good side length.
        """
        if Image is None:
            raise RuntimeError("Pillow is not installed - run: pip install Pillow")

        path = Path(src_path).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"file not found: {path}")

        with Image.open(path) as opened:
            img = ImageOps.exif_transpose(opened)

            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                canvas = Image.new("RGB", img.size, (255, 255, 255))
                canvas.paste(img, mask=img.split()[-1])
                img = canvas
            elif img.mode != "RGB":
                img = img.convert("RGB")

            width, height = img.size
            side = min(width, height)
            left = (width - side) // 2
            top = (height - side) // 2
            img = img.crop((left, top, left + side, top + side))

            # One target size handles both directions: tiny images get upscaled
            # past Telegram's 160px floor, huge ones get brought down.
            img = img.resize((PFP_TARGET_SIDE, PFP_TARGET_SIDE), LANCZOS)

            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=92, optimize=True)

        buffer.seek(0)
        buffer.name = "profile.jpg"
        return buffer

    async def set_photo(
        self, client: TelegramClient, src_path: str, replace_old: bool = True
    ) -> ProfileResult:
        try:
            buffer = self.convert_photo(src_path)
        except Exception as exc:
            return ProfileResult(False, f"image conversion failed: {exc}")

        try:
            # Snapshot the old photos, but do not delete anything until the
            # new one is safely uploaded - a failed upload must never leave
            # the account with no picture at all.
            previous = []
            if replace_old:
                try:
                    previous = [
                        p
                        for p in await client.get_profile_photos("me")
                        if hasattr(p, "access_hash")
                    ]
                except Exception as exc:
                    self.logger.warning(f"Could not list old profile photos: {exc}")

            uploaded = await client.upload_file(buffer)
            await client(functions.photos.UploadProfilePhotoRequest(file=uploaded))

            if previous:
                try:
                    await client(
                        functions.photos.DeletePhotosRequest(
                            id=[
                                types.InputPhoto(
                                    id=p.id,
                                    access_hash=p.access_hash,
                                    file_reference=p.file_reference,
                                )
                                for p in previous
                            ]
                        )
                    )
                except Exception as exc:
                    self.logger.warning(f"Could not remove old profile photos: {exc}")
            return ProfileResult(True, "profile photo updated")
        except errors.PhotoCropSizeSmallError:
            return ProfileResult(False, "image too small even after conversion")
        except errors.PhotoExtInvalidError:
            return ProfileResult(False, "Telegram rejected the image format")
        except (errors.ImageProcessFailedError, errors.PhotoFileMissingError) as exc:
            return ProfileResult(False, f"Telegram could not process the image: {exc}")
        except errors.FloodWaitError as exc:
            return ProfileResult(False, f"flood wait {human_duration(exc.seconds)}")
        except Exception as exc:
            return ProfileResult(False, f"photo upload failed: {exc}")

    # -- name / bio ---------------------------------------------------------

    async def set_name(
        self, client: TelegramClient, first: str, last: str = ""
    ) -> ProfileResult:
        first = (first or "").strip()[:FIRST_NAME_MAX_LEN]
        last = (last or "").strip()[:LAST_NAME_MAX_LEN]
        if not first:
            return ProfileResult(False, "first name cannot be empty")
        try:
            await client(
                functions.account.UpdateProfileRequest(first_name=first, last_name=last)
            )
            shown = f"{first} {last}".strip()
            return ProfileResult(True, f"name set to '{shown}'")
        except errors.FloodWaitError as exc:
            return ProfileResult(False, f"flood wait {human_duration(exc.seconds)}")
        except Exception as exc:
            return ProfileResult(False, f"name update failed: {exc}")

    async def set_bio(self, client: TelegramClient, bio: str) -> ProfileResult:
        text = (bio or "").strip()
        truncated = len(text) > BIO_MAX_LEN
        text = text[:BIO_MAX_LEN]
        try:
            await client(functions.account.UpdateProfileRequest(about=text))
            note = f" (truncated to {BIO_MAX_LEN} chars)" if truncated else ""
            return ProfileResult(True, f"bio updated{note}")
        except errors.FloodWaitError as exc:
            return ProfileResult(False, f"flood wait {human_duration(exc.seconds)}")
        except Exception as exc:
            return ProfileResult(False, f"bio update failed: {exc}")

    # -- username -----------------------------------------------------------

    @staticmethod
    def sanitize_username(raw: str) -> str:
        """Strip @/URL wrapping and drop characters Telegram won't accept."""
        text = (raw or "").strip()
        text = re.sub(r"^https?://", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^(?:www\.)?t(?:elegram)?\.me/", "", text, flags=re.IGNORECASE)
        text = text.lstrip("@").strip()
        return re.sub(r"[^A-Za-z0-9_]", "", text)

    @staticmethod
    def candidates(base: str, limit: int = 20) -> List[str]:
        """
        The requested behaviour: if the name is taken, add a suffix. We try
        readable numeric suffixes first, then fall back to short random ones.
        Every candidate is trimmed so base+suffix stays within 32 chars.
        """
        out: List[str] = []
        if len(base) >= USERNAME_MIN_LEN:
            out.append(base[:USERNAME_MAX_LEN])

        def with_suffix(suffix: str) -> str:
            room = USERNAME_MAX_LEN - len(suffix)
            stem = base[:room] if room > 0 else base[:1]
            return f"{stem}{suffix}"

        for number in range(1, 10):
            out.append(with_suffix(str(number)))
        for number in (7, 11, 21, 99, 123, 777):
            out.append(with_suffix(str(number)))

        alphabet = string.ascii_lowercase + string.digits
        while len(out) < limit + 5:
            out.append(with_suffix("".join(random.choice(alphabet) for _ in range(3))))

        seen = set()
        unique: List[str] = []
        for candidate in out:
            if len(candidate) < USERNAME_MIN_LEN or len(candidate) > USERNAME_MAX_LEN:
                continue
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", candidate):
                continue
            key = candidate.lower()
            if key in seen:
                continue
            seen.add(key)
            unique.append(candidate)
        return unique[:limit]

    async def set_username(self, client: TelegramClient, desired: str) -> ProfileResult:
        """
        Flow requested: clear the existing username first, then claim the new
        one; if it's taken, walk through suffixed candidates. If nothing lands,
        the original username is restored so the account isn't left bare.
        """
        base = self.sanitize_username(desired)
        if len(base) < USERNAME_MIN_LEN:
            return ProfileResult(
                False, f"username must be at least {USERNAME_MIN_LEN} characters"
            )
        if not re.match(r"^[A-Za-z]", base):
            return ProfileResult(False, "username must start with a letter")

        try:
            me = await client.get_me()
            previous = (getattr(me, "username", "") or "").strip()
        except Exception:
            previous = ""

        # Release the old handle so the new one can be taken cleanly.
        if previous:
            try:
                await client(functions.account.UpdateUsernameRequest(username=""))
            except errors.UsernameNotModifiedError:
                pass
            except errors.FloodWaitError as exc:
                return ProfileResult(
                    False, f"flood wait {human_duration(exc.seconds)} while clearing username"
                )
            except Exception as exc:
                self.logger.warning(f"Could not clear old username: {exc}")

        tried: List[str] = []
        for candidate in self.candidates(base):
            tried.append(candidate)
            try:
                available = await client(
                    functions.account.CheckUsernameRequest(username=candidate)
                )
                if not available:
                    continue
                await client(
                    functions.account.UpdateUsernameRequest(username=candidate)
                )
                if candidate.lower() == base.lower():
                    return ProfileResult(True, f"username set to @{candidate}")
                return ProfileResult(
                    True, f"@{base} was taken - username set to @{candidate}"
                )
            except (
                errors.UsernameOccupiedError,
                errors.UsernamePurchaseAvailableError,
                errors.UsernameInvalidError,
            ):
                continue
            except errors.UsernameNotModifiedError:
                return ProfileResult(True, f"username already @{candidate}")
            except errors.FloodWaitError as exc:
                return ProfileResult(
                    False, f"flood wait {human_duration(exc.seconds)} after trying {len(tried)}"
                )
            except Exception as exc:
                self.logger.warning(f"Username attempt @{candidate} failed: {exc}")
                continue

        # Nothing worked - put the old handle back.
        if previous:
            try:
                await client(
                    functions.account.UpdateUsernameRequest(username=previous)
                )
                return ProfileResult(
                    False,
                    f"no free username found after {len(tried)} tries - restored @{previous}",
                )
            except Exception:
                pass
        return ProfileResult(False, f"no free username found after {len(tried)} tries")


# ===========================================================================
#  AddListJoiner - shareable chat folders (t.me/addlist/...)
# ===========================================================================


@dataclass
class JoinReport:
    ok: bool
    title: str = ""
    joined: int = 0
    already: int = 0
    available: int = 0
    failed: int = 0
    detail: str = ""
    errors_seen: List[str] = field(default_factory=list)


class AddListJoiner:
    """
    A t.me/addlist/ link is a *shareable chat folder*, not a group invite, so
    JoinChannelRequest cannot touch it. The real flow is:

        chatlists.checkChatlistInvite(slug)
            -> ChatlistInvite         (folder is new to us; use .peers)
            -> ChatlistInviteAlready  (folder known; use .missing_peers)
        chatlists.joinChatlistInvite(slug, peers)

    The peers coming back are Peer objects with no access_hash, so they must be
    matched against the .chats/.users returned alongside them before they can
    be sent back as InputPeers.
    """

    SLUG_RE = re.compile(
        r"(?:https?://)?(?:www\.)?t(?:elegram)?\.me/addlist/([A-Za-z0-9_\-]+)",
        re.IGNORECASE,
    )

    def __init__(self, logger: FileLogger, policy: ErrorPolicy) -> None:
        self.logger = logger
        self.policy = policy

    @classmethod
    def parse_slug(cls, url: str) -> Optional[str]:
        text = (url or "").strip()
        if not text:
            return None
        match = cls.SLUG_RE.search(text)
        if match:
            return match.group(1)
        # Allow a bare slug to be pasted.
        if re.fullmatch(r"[A-Za-z0-9_\-]{6,}", text):
            return text
        return None

    @staticmethod
    def _resolve_input_peers(result: Any, peers: List[Any]) -> List[Any]:
        """Match Peer -> full entity (which carries access_hash) -> InputPeer."""
        lookup: Dict[int, Any] = {}
        for entity in list(getattr(result, "chats", []) or []) + list(
            getattr(result, "users", []) or []
        ):
            try:
                lookup[utils.get_peer_id(entity)] = entity
            except Exception:
                continue

        resolved: List[Any] = []
        for peer in peers or []:
            try:
                peer_id = utils.get_peer_id(peer)
            except Exception:
                continue
            entity = lookup.get(peer_id)
            if entity is None:
                continue
            try:
                resolved.append(utils.get_input_peer(entity))
            except Exception:
                continue
        return resolved

    async def join(
        self,
        client: TelegramClient,
        slug: str,
        account_id: str,
        join_delay: float = 20.0,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> JoinReport:
        try:
            result = await client(
                functions.chatlists.CheckChatlistInviteRequest(slug=slug)
            )
        except Exception as exc:
            action = self.policy.classify(exc)
            self.logger.error(f"Addlist check failed: {action.reason}", account_id)
            return JoinReport(False, detail=action.reason)

        already = 0
        if isinstance(result, types.chatlists.ChatlistInviteAlready):
            # We already imported this folder before - only join what's missing.
            targets = list(getattr(result, "missing_peers", []) or [])
            already = len(list(getattr(result, "already_peers", []) or []))
            title = "(existing folder)"
        else:
            targets = list(getattr(result, "peers", []) or [])
            raw_title = getattr(result, "title", None)
            title = str(getattr(raw_title, "text", raw_title) or "")

        input_peers = self._resolve_input_peers(result, targets)
        available = len(input_peers)

        if not input_peers:
            detail = (
                f"already a member of all {already} chats in this folder"
                if already
                else "no joinable chats found in this folder"
            )
            self.logger.info(f"Addlist: {detail}", account_id)
            return JoinReport(
                True, title=title, already=already, available=0, detail=detail
            )

        joined = 0
        failed = 0
        errors_seen: List[str] = []

        for start in range(0, len(input_peers), ADDLIST_CHUNK):
            if should_stop and should_stop():
                break
            chunk = input_peers[start : start + ADDLIST_CHUNK]
            try:
                await client(
                    functions.chatlists.JoinChatlistInviteRequest(
                        slug=slug, peers=chunk
                    )
                )
                joined += len(chunk)
                self.logger.success(
                    f"Addlist: joined {len(chunk)} chats "
                    f"({joined}/{available})",
                    account_id,
                )
            except Exception as exc:
                action = self.policy.classify(exc)
                failed += len(chunk)
                errors_seen.append(action.reason)
                self.logger.error(f"Addlist chunk failed: {action.reason}", account_id)

                if action.kind == ACT_RETRY and action.seconds > 0:
                    await asyncio.sleep(min(action.seconds, 300))
                    try:
                        await client(
                            functions.chatlists.JoinChatlistInviteRequest(
                                slug=slug, peers=chunk
                            )
                        )
                        joined += len(chunk)
                        failed -= len(chunk)
                        errors_seen.pop()
                    except Exception as retry_exc:
                        self.logger.error(
                            f"Addlist retry failed: {self.policy.describe(retry_exc)}",
                            account_id,
                        )
                elif action.kind in (
                    ACT_ABORT,
                    ACT_ACCOUNT_BANNED,
                    ACT_ACCOUNT_SPAM,
                    ACT_ACCOUNT_RELOGIN,
                ):
                    return JoinReport(
                        False,
                        title=title,
                        joined=joined,
                        already=already,
                        available=available,
                        failed=failed,
                        detail=action.reason,
                        errors_seen=errors_seen,
                    )

            if start + ADDLIST_CHUNK < len(input_peers):
                await asyncio.sleep(max(1.0, join_delay))

        return JoinReport(
            ok=failed == 0,
            title=title,
            joined=joined,
            already=already,
            available=available,
            failed=failed,
            detail="done",
            errors_seen=errors_seen,
        )


# ===========================================================================
#  AdAccount
# ===========================================================================


@dataclass
class AccountStats:
    sent: int = 0
    failed: int = 0
    skipped: int = 0
    cycles: int = 0
    last_cycle_at: float = 0.0
    next_cycle_at: float = 0.0
    current: str = ""


class AdAccount:
    """One Telegram account: owns its client, its cycle and its statistics."""

    MAX_LOGIN_TRIES = 3       # re-asks for a wrong code / password

    def __init__(
        self,
        acc_id: str,
        store: Store,
        state: StateStore,
        logger: FileLogger,
        log_channel: TelegramLogChannel,
        policy: ErrorPolicy,
    ) -> None:
        self.acc_id = acc_id
        self.store = store
        self.state = state
        self.logger = logger
        self.log_channel = log_channel
        self.policy = policy
        self.client: Optional[TelegramClient] = None
        self.me: Any = None
        self.stats = AccountStats()
        self._stop = False
        self._source_entity: Any = None
        self._source_msg_id: int = 0
        self._source_link: str = ""
        # Resolving a username costs an API call and those are rate-limited
        # hard. Cache per target so a long GROUPS.txt does not re-resolve
        # everything on every cycle.
        self._peer_cache: Dict[str, Any] = {}
        self._entity_cache: Dict[str, Any] = {}

    # -- session ------------------------------------------------------------

    @property
    def label(self) -> str:
        return self.store.label(self.acc_id)

    def _load_session(self) -> str:
        path = Paths.session_file(self.acc_id)
        if path.exists():
            try:
                return path.read_text(encoding="utf-8").strip()
            except Exception:
                return ""
        return ""

    def _save_session(self) -> None:
        if not self.client:
            return
        try:
            path = Paths.session_file(self.acc_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.client.session.save(), encoding="utf-8")
        except Exception as exc:
            self.logger.error(f"Could not save session: {exc}", self.acc_id)

    def build_client(self) -> TelegramClient:
        api_id, api_hash = self.store.api_pair()
        self.client = TelegramClient(
            StringSession(self._load_session()),
            api_id,
            api_hash,
            device_model="Desktop",
            system_version="Windows 10",
            app_version="1.0",
        )
        return self.client

    async def connect(self) -> Tuple[bool, str]:
        if not self.store.has_api():
            return False, "API credentials not set - run /api first"
        try:
            if self.client is None:
                self.build_client()
            if not self.client.is_connected():
                await self.client.connect()
            if not await self.client.is_user_authorized():
                self.state.mark_needs_login(self.acc_id, "session not authorized")
                return False, "session is not authorized - run /login again"
            self.me = await self.client.get_me()
            self.store.upsert_account(
                self.acc_id,
                {
                    "username": (getattr(self.me, "username", "") or ""),
                    "user_id": int(getattr(self.me, "id", 0) or 0),
                    "display_name": " ".join(
                        p
                        for p in [
                            getattr(self.me, "first_name", "") or "",
                            getattr(self.me, "last_name", "") or "",
                        ]
                        if p
                    ).strip(),
                },
            )
            self._save_session()
            return True, "connected"
        except Exception as exc:
            action = self.policy.classify(exc)
            self._apply_account_action(action)
            self.logger.error(f"Connect failed: {action.reason}", self.acc_id)
            return False, action.reason

    async def disconnect(self) -> None:
        try:
            if self.client and self.client.is_connected():
                await asyncio.wait_for(self.client.disconnect(), timeout=5)
        except Exception:
            pass

    # -- login --------------------------------------------------------------

    async def login(
        self,
        phone: str,
        code_cb: Callable[..., Any],
        password_cb: Callable[..., Any],
        retry_cb: Callable[[str], Any],
    ) -> Tuple[bool, str]:
        """
        Interactive login. code_cb(attempt), password_cb(attempt) and
        retry_cb(message) are awaitables supplied by the UI so the prompts
        appear inside the terminal interface. A wrong code or password
        re-prompts in place instead of restarting the whole flow.
        """
        if not self.store.has_api():
            return False, "API credentials not set - run /api first"
        # build_client() replaces self.client, so close any existing connection
        # first rather than leaking a live socket for this account.
        await self.disconnect()
        try:
            self.build_client()
            await self.client.connect()

            if await self.client.is_user_authorized():
                self.me = await self.client.get_me()
                self._save_session()
                return True, "already logged in"

            sent_code = await self.client.send_code_request(phone)
        except errors.PhoneNumberBannedError:
            return False, "this phone number is banned by Telegram"
        except errors.PhoneNumberInvalidError:
            return False, "invalid phone number"
        except errors.FloodWaitError as exc:
            return False, f"flood wait {human_duration(exc.seconds)} - try later"
        except Exception as exc:
            return False, f"could not send code: {exc}"

        # --- code ----------------------------------------------------------
        # A mistyped code or password re-prompts in place. Restarting /login
        # would burn another code request, and those are rate-limited too.
        code_hash = getattr(sent_code, "phone_code_hash", None)
        needs_password = False

        for attempt in range(1, self.MAX_LOGIN_TRIES + 1):
            try:
                code = await code_cb(attempt)
                if not code:
                    return False, "cancelled"
                await self.client.sign_in(
                    phone=phone, code=str(code).strip(), phone_code_hash=code_hash
                )
                break
            except errors.SessionPasswordNeededError:
                needs_password = True
                break
            except (errors.PhoneCodeInvalidError, errors.PhoneCodeEmptyError):
                if attempt >= self.MAX_LOGIN_TRIES:
                    return False, f"invalid code after {attempt} attempts - run /login again"
                await retry_cb(f"That code was not correct ({attempt}/{self.MAX_LOGIN_TRIES})")
                continue
            except errors.PhoneCodeExpiredError:
                return False, "code expired - run /login again to get a new one"
            except errors.FloodWaitError as exc:
                return False, f"flood wait {human_duration(exc.seconds)} - try later"
            except errors.PhoneNumberUnoccupiedError:
                return False, "no Telegram account for this number"
            except Exception as exc:
                return False, f"sign-in failed: {exc}"

        # --- 2FA -------------------------------------------------------------
        # The password is deliberately never stored: the session file is what
        # keeps the account logged in, so saving it would be risk for nothing.
        if needs_password:
            for attempt in range(1, self.MAX_LOGIN_TRIES + 1):
                try:
                    password = await password_cb(attempt)
                    if not password:
                        return False, "cancelled - 2FA password required"
                    await self.client.sign_in(password=str(password))
                    break
                except errors.PasswordHashInvalidError:
                    if attempt >= self.MAX_LOGIN_TRIES:
                        return False, f"incorrect 2FA password after {attempt} attempts"
                    await retry_cb(
                        f"That password was not correct ({attempt}/{self.MAX_LOGIN_TRIES})"
                    )
                    continue
                except errors.FloodWaitError as exc:
                    return False, f"flood wait {human_duration(exc.seconds)} - try later"
                except Exception as exc:
                    return False, f"2FA failed: {exc}"

        try:
            self.me = await self.client.get_me()
            self._save_session()
            self.state.clear_account_flags(self.acc_id)
            username = getattr(self.me, "username", "") or ""
            self.store.upsert_account(
                self.acc_id,
                {
                    "phone": phone,
                    "username": username,
                    "user_id": int(getattr(self.me, "id", 0) or 0),
                    "display_name": " ".join(
                        p
                        for p in [
                            getattr(self.me, "first_name", "") or "",
                            getattr(self.me, "last_name", "") or "",
                        ]
                        if p
                    ).strip(),
                    "enabled": True,
                },
            )
            shown = f"@{username}" if username else phone
            self.logger.success(f"Logged in as {shown}", self.acc_id)
            return True, f"logged in as {shown}"
        except Exception as exc:
            return False, f"login finished but profile fetch failed: {exc}"

    # -- source message -----------------------------------------------------

    async def resolve_source(self) -> Tuple[bool, str]:
        link = str(self.store.resolve(self.acc_id, "forward_url") or "").strip()
        if not link:
            return False, "no forward message set - run /msg"
        if link == self._source_link and self._source_entity is not None:
            return True, "cached"

        ref = SourceRef.parse(link)
        if not ref:
            return False, f"could not parse message link: {link}"
        try:
            entity = await self.client.get_entity(ref.chat)
            message = await self.client.get_messages(entity, ids=ref.message_id)
            if not message:
                return False, "source message not found (deleted?)"
            self._source_entity = entity
            self._source_msg_id = ref.message_id
            self._source_link = link
            return True, "resolved"
        except Exception as exc:
            action = self.policy.classify(exc)
            return False, f"source unavailable: {action.reason}"

    # -- forwarding ---------------------------------------------------------

    @staticmethod
    def _extract_message_id(result: Any) -> int:
        """
        ForwardMessagesRequest returns Updates; the new message id lives in one
        of a few update types depending on the chat kind.
        """
        for update in getattr(result, "updates", []) or []:
            if isinstance(update, types.UpdateMessageID):
                return int(update.id)
        for update in getattr(result, "updates", []) or []:
            if isinstance(
                update,
                (
                    types.UpdateNewChannelMessage,
                    types.UpdateNewMessage,
                    types.UpdateNewScheduledMessage,
                ),
            ):
                message = getattr(update, "message", None)
                if message is not None and getattr(message, "id", None):
                    return int(message.id)
        single_id = getattr(result, "id", None)
        return int(single_id) if single_id else 0

    async def _resolve_target(self, target: Target) -> Any:
        cached = self._peer_cache.get(target.key)
        if cached is not None:
            return cached

        if target.username:
            peer = await self.client.get_input_entity(target.username)
        elif target.channel_id:
            peer = await self.client.get_input_entity(
                types.PeerChannel(channel_id=target.channel_id)
            )
        elif target.invite_hash:
            # Private invite links can only be posted to once already joined.
            invite = await self.client(
                functions.messages.CheckChatInviteRequest(hash=target.invite_hash)
            )
            chat = getattr(invite, "chat", None)
            if chat is None:
                raise ValueError("not a member of this private group")
            peer = utils.get_input_peer(chat)
        else:
            raise ValueError("unrecognised group link")

        self._peer_cache[target.key] = peer
        return peer

    def _forget_target(self, target: Target) -> None:
        """Drop cached lookups for a target we are giving up on."""
        self._peer_cache.pop(target.key, None)
        self._entity_cache.pop(target.key, None)

    async def forward_to(self, target: Target) -> Tuple[bool, Optional[Action]]:
        """Forward the source message to one target. Returns (ok, action_on_failure)."""
        try:
            peer = await self._resolve_target(target)
            result = await self.client(
                functions.messages.ForwardMessagesRequest(
                    from_peer=self._source_entity,
                    id=[self._source_msg_id],
                    to_peer=peer,
                    top_msg_id=target.topic_id,
                    random_id=[random.randrange(-(2**62), 2**62)],
                    drop_author=False,
                    drop_media_captions=False,
                )
            )
        except Exception as exc:
            return False, self.policy.classify(exc)

        # Build the clickable link for the log channel. Cached, because
        # get_entity can hit the network and this runs for every forward.
        entity = self._entity_cache.get(target.key)
        if entity is None:
            try:
                entity = await self.client.get_entity(peer)
            except Exception:
                entity = peer
            self._entity_cache[target.key] = entity
        message_id = self._extract_message_id(result)
        display = MessageLink.display_name(entity)
        if message_id:
            link = MessageLink.build(entity, message_id, target.topic_id)
            self.logger.success(f"Forwarded to {display} -> {link}", self.acc_id)
            self.log_channel.post_success(display, link)
        else:
            self.logger.success(f"Forwarded to {display} (no message id returned)", self.acc_id)
        return True, None

    def _apply_account_action(self, action: Action) -> None:
        if action.kind == ACT_ACCOUNT_SPAM:
            self.state.mark_spam(self.acc_id, action.seconds, action.reason)
        elif action.kind == ACT_ACCOUNT_BANNED:
            self.state.mark_banned(self.acc_id, action.reason)
        elif action.kind == ACT_ACCOUNT_RELOGIN:
            self.state.mark_needs_login(self.acc_id, action.reason)

    def _apply_target_action(self, target: Target, action: Action) -> None:
        if action.kind == ACT_SKIP_PERMANENT:
            self.state.add_skip(self.acc_id, target.key, action.reason, None)
            self._forget_target(target)
            self.logger.warning(
                f"Skiplisted permanently: {target.display} - {action.reason}", self.acc_id
            )
        elif action.kind == ACT_SKIP_TIMED:
            until = now_ts() + max(60.0, action.seconds)
            self.state.add_skip(self.acc_id, target.key, action.reason, until)
            self._forget_target(target)
            self.logger.warning(
                f"Skiplisted for {human_duration(action.seconds)}: "
                f"{target.display} - {action.reason}",
                self.acc_id,
            )

    async def _sleep_interruptible(self, seconds: float) -> None:
        """Sleep in 1s slices so /stop feels instant."""
        remaining = float(max(0.0, seconds))
        while remaining > 0 and not self._stop:
            step = min(1.0, remaining)
            await asyncio.sleep(step)
            remaining -= step

    # run_cycle outcomes
    CYCLE_OK = "ok"          # finished normally
    CYCLE_RETRY = "retry"    # nothing usable this time, try again next cycle
    CYCLE_STOP = "stop"      # the account must not keep going

    async def run_cycle(self) -> str:
        """One pass over GROUPS.txt. See CYCLE_* for the return values."""
        ok, detail = await self.resolve_source()
        if not ok:
            # A missing or unreadable source is fixable while we run (/msg),
            # so wait for the next cycle rather than killing the account.
            self.logger.warning(f"Cycle skipped: {detail}", self.acc_id)
            self.stats.current = detail
            return self.CYCLE_RETRY

        targets: List[Target] = []
        for raw in GroupList.load():
            parsed = TargetParser.parse(raw)
            if parsed is None:
                self.logger.warning(f"Unparseable group link ignored: {raw}", self.acc_id)
                continue
            targets.append(parsed)

        if not targets:
            # You may still be filling GROUPS.txt in - check again next cycle.
            self.stats.current = "GROUPS.txt is empty"
            self.logger.warning("GROUPS.txt has no usable links", self.acc_id)
            return self.CYCLE_RETRY

        msg_delay = float(self.store.resolve(self.acc_id, "msg_delay") or 20)

        for index, target in enumerate(targets, start=1):
            if self._stop:
                return self.CYCLE_OK

            if self.state.is_skipped(self.acc_id, target.key):
                self.stats.skipped += 1
                continue

            self.stats.current = f"{index}/{len(targets)} {target.display}"

            ok, action = await self.forward_to(target)

            # One in-place retry for transient conditions (flood/slow mode).
            if not ok and action and action.kind == ACT_RETRY:
                wait = min(action.seconds, 300)
                self.logger.info(
                    f"{target.display}: {action.reason} - waiting {human_duration(wait)}",
                    self.acc_id,
                )
                await self._sleep_interruptible(wait)
                if self._stop:
                    return self.CYCLE_OK
                ok, action = await self.forward_to(target)

            if ok:
                self.stats.sent += 1
            else:
                self.stats.failed += 1
                if action:
                    if action.kind in (
                        ACT_ACCOUNT_SPAM,
                        ACT_ACCOUNT_BANNED,
                        ACT_ACCOUNT_RELOGIN,
                    ):
                        self._apply_account_action(action)
                        self.logger.error(
                            f"Account halted: {action.reason}", self.acc_id
                        )
                        self.stats.current = action.reason
                        return self.CYCLE_STOP
                    if action.kind == ACT_SOURCE_ERROR:
                        # Force a fresh lookup next cycle in case it comes back.
                        self._source_link = ""
                        self._source_entity = None
                        self.logger.error(f"Source problem: {action.reason}", self.acc_id)
                        self.stats.current = action.reason
                        return self.CYCLE_RETRY
                    if action.kind == ACT_ABORT:
                        self.logger.error(f"Aborting: {action.reason}", self.acc_id)
                        self.stats.current = action.reason
                        return self.CYCLE_STOP
                    if action.kind == ACT_RETRY:
                        # Still rate-limited after the retry. Sit out the wait
                        # instead of hammering straight into the next group.
                        wait = min(max(action.seconds, 5.0), 300.0)
                        self.logger.warning(
                            f"{target.display}: still limited "
                            f"({action.reason}) - pausing {human_duration(wait)}",
                            self.acc_id,
                        )
                        await self._sleep_interruptible(wait)
                        continue
                    self._apply_target_action(target, action)
                    if action.kind == ACT_SKIP_ONCE:
                        self.logger.warning(
                            f"{target.display}: {action.reason}", self.acc_id
                        )

            if index < len(targets):
                await self._sleep_interruptible(msg_delay)

        self.stats.cycles += 1
        self.stats.last_cycle_at = now_ts()
        return self.CYCLE_OK

    async def run_forever(self, initial_delay: float = 0.0) -> None:
        """The per-account loop: connect, cycle, sleep, repeat."""
        self._stop = False
        try:
            if initial_delay > 0:
                self.stats.current = f"starting in {human_duration(initial_delay)}"
                await self._sleep_interruptible(initial_delay)
            if self._stop:
                return

            ok, detail = await self.connect()
            if not ok:
                self.stats.current = detail
                return

            while not self._stop:
                # Re-check quarantine at the top of every cycle so a flagged
                # account genuinely sits out until it recovers.
                account = self.store.account(self.acc_id)
                enabled = bool(account.get("enabled", True))
                state, note = self.state.status_of(self.acc_id, enabled)

                if state == ACC_SPAM:
                    # Spam flags expire. Sit out the cooldown, then carry on -
                    # this is the whole point of separating spam from banned.
                    remaining = self.state.spam_remaining(self.acc_id, purge=True)
                    if remaining > 0:
                        self.stats.current = f"spam cooldown {human_duration(remaining)}"
                        self.logger.warning(
                            f"Spam cooldown - resting {human_duration(remaining)}",
                            self.acc_id,
                        )
                        await self._sleep_interruptible(remaining + 1)
                        continue
                    self.logger.info("Spam cooldown expired - resuming", self.acc_id)
                    continue

                if state in (ACC_BANNED, ACC_RELOGIN, ACC_DISABLED):
                    # None of these recover on their own.
                    self.stats.current = f"{state} {note}".strip()
                    self.logger.warning(
                        f"Stopping - account is {state} {note}".strip(), self.acc_id
                    )
                    return

                self.stats.current = "running cycle"
                outcome = await self.run_cycle()
                if outcome == self.CYCLE_STOP or self._stop:
                    return

                cycle_delay = float(self.store.resolve(self.acc_id, "cycle_delay") or 1800)
                self.stats.next_cycle_at = now_ts() + cycle_delay
                self.stats.current = f"idle - next cycle in {human_duration(cycle_delay)}"
                if outcome == self.CYCLE_OK:
                    self.logger.info(
                        f"Cycle {self.stats.cycles} done "
                        f"(sent {self.stats.sent}, failed {self.stats.failed}). "
                        f"Sleeping {human_duration(cycle_delay)}",
                        self.acc_id,
                    )
                await self._sleep_interruptible(cycle_delay)
        except asyncio.CancelledError:
            # Still disconnect cleanly, then let the cancellation through.
            await self._safe_disconnect()
            raise
        except Exception as exc:
            self.logger.exception("Account loop crashed", exc, self.acc_id)
            self.stats.current = f"crashed: {exc}"
        finally:
            if self._stop:
                self.stats.current = "stopped"
            await self._safe_disconnect()

    async def _safe_disconnect(self) -> None:
        """Disconnect without letting a teardown error mask the real one."""
        try:
            await asyncio.shield(self.disconnect())
        except (asyncio.CancelledError, Exception):
            pass

    def stop(self) -> None:
        self._stop = True


# ===========================================================================
#  Engine
# ===========================================================================


class Engine:
    """
    Owns a background asyncio loop and one task per account. Everything the UI
    asks for is marshalled onto that loop so Telethon only ever sees one thread.
    """

    def __init__(
        self,
        store: Store,
        state: StateStore,
        logger: FileLogger,
        log_channel: TelegramLogChannel,
        policy: ErrorPolicy,
    ) -> None:
        self.store = store
        self.state = state
        self.logger = logger
        self.log_channel = log_channel
        self.policy = policy
        self.profile = ProfileManager(logger)
        self.joiner = AddListJoiner(logger, policy)

        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self.accounts: Dict[str, AdAccount] = {}
        self._tasks: Dict[str, asyncio.Task] = {}
        # _tasks is touched from both the UI thread and the engine loop.
        self._task_lock = threading.RLock()
        self.running = False
        self.started_at = 0.0

    # -- loop plumbing ------------------------------------------------------

    def start_loop(self) -> None:
        if self._thread and self._thread.is_alive():
            return

        def runner() -> None:
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self._ready.set()
            self.loop.run_forever()

        self._thread = threading.Thread(target=runner, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=10)

    def submit(self, coro) -> "asyncio.Future":
        """Schedule a coroutine on the engine loop from the UI thread."""
        if self.loop is None:
            self.start_loop()
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def shutdown(self) -> None:
        self.stop_all()
        # Close every client, including ones only touched by /profile or /join
        # that never had a running cycle attached to them.
        if self.loop and self.loop.is_running():
            try:
                future = asyncio.run_coroutine_threadsafe(
                    self._disconnect_all(), self.loop
                )
                future.result(timeout=10)
            except Exception:
                pass
            self.loop.call_soon_threadsafe(self.loop.stop)

    async def _disconnect_all(self) -> None:
        for account in list(self.accounts.values()):
            try:
                await account.disconnect()
            except Exception:
                pass

    # -- account objects ----------------------------------------------------

    def account(self, acc_id: str) -> AdAccount:
        acc = self.accounts.get(acc_id)
        if acc is None:
            acc = AdAccount(
                acc_id, self.store, self.state, self.logger, self.log_channel, self.policy
            )
            self.accounts[acc_id] = acc
        return acc

    def drop_account(self, acc_id: str) -> None:
        acc = self.accounts.pop(acc_id, None)
        if acc:
            acc.stop()
        with self._task_lock:
            task = self._tasks.pop(acc_id, None)
        if task and self.loop and not task.done():
            self.loop.call_soon_threadsafe(task.cancel)

    # -- run / stop ---------------------------------------------------------

    def eligible_accounts(self) -> List[str]:
        out: List[str] = []
        for acc_id, data in self.store.accounts().items():
            if not data.get("enabled", True):
                continue
            if not self.state.is_usable(acc_id, True):
                continue
            out.append(acc_id)
        return out

    async def _run_all(self) -> None:
        stagger = float(self.store.get_global("stagger", 60) or 0)
        eligible = self.eligible_accounts()
        self.started_at = now_ts()
        tasks = []
        for index, acc_id in enumerate(eligible):
            account = self.account(acc_id)
            account.stats.current = "queued"
            task = asyncio.ensure_future(
                account.run_forever(initial_delay=stagger * index)
            )
            with self._task_lock:
                self._tasks[acc_id] = task
            tasks.append(task)
        try:
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            self.running = False
            with self._task_lock:
                self._tasks.clear()

    def start_all(self) -> Tuple[bool, str]:
        if self.running:
            return False, "already running"
        if not self.store.has_api():
            return False, "API credentials not set - run /api first"
        if not self.store.account_ids():
            return False, "no accounts - run /login first"

        groups = GroupList.load()
        if not groups:
            return False, "GROUPS.txt is empty - add group links first"

        eligible = self.eligible_accounts()
        if not eligible:
            return False, "no usable accounts (all disabled, spam-flagged or banned)"

        missing_msg = [
            acc_id
            for acc_id in eligible
            if not str(self.store.resolve(acc_id, "forward_url") or "").strip()
        ]
        if len(missing_msg) == len(eligible):
            return False, "no forward message set - run /msg first"

        # Flip the flag here, on the calling thread, so a fast double /start
        # cannot slip through before _run_all is scheduled.
        self.running = True
        self.started_at = now_ts()
        self.start_loop()
        self.submit(self._run_all())
        stagger = int(float(self.store.get_global("stagger", 60) or 0))
        skipped = len(self.store.account_ids()) - len(eligible)
        note = f", {skipped} unavailable" if skipped > 0 else ""
        return True, (
            f"started {len(eligible)} account(s) across {len(groups)} group(s), "
            f"staggered {stagger}s apart{note}"
        )

    def stop_all(self) -> Tuple[bool, str]:
        with self._task_lock:
            pending = list(self._tasks.values())
            self._tasks.clear()
        if not self.running and not pending:
            return False, "not running"
        # Ask politely first: the stop flag lets a cycle finish its current
        # step and disconnect cleanly instead of being torn down mid-request.
        for account in self.accounts.values():
            account.stop()
        for task in pending:
            if self.loop and not task.done():
                self.loop.call_soon_threadsafe(task.cancel)
        self.running = False
        return True, "stop signal sent to all accounts"

    # -- aggregate stats ----------------------------------------------------

    def totals(self) -> Dict[str, int]:
        sent = sum(a.stats.sent for a in self.accounts.values())
        failed = sum(a.stats.failed for a in self.accounts.values())
        skipped = sum(a.stats.skipped for a in self.accounts.values())
        cycles = sum(a.stats.cycles for a in self.accounts.values())
        return {"sent": sent, "failed": failed, "skipped": skipped, "cycles": cycles}


# ===========================================================================
#  Banner
# ===========================================================================

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class Banner:
    """Big orange TELEGRAM / ADBOT wordmark via cfonts (block font)."""

    @staticmethod
    def _strip_ansi(text: str) -> str:
        return ANSI_RE.sub("", text)

    @classmethod
    def _render_word(cls, word: str) -> List[str]:
        try:
            from cfonts import render as cfonts_render

            raw = cfonts_render(
                word,
                font="block",
                colors=["system"],
                align="left",
                space=False,
            )
            lines = [cls._strip_ansi(line).rstrip() for line in raw.splitlines()]
            return [line for line in lines if line.strip()]
        except Exception:
            return [word]

    @classmethod
    def lines(cls, max_width: int = 120) -> List[str]:
        out = cls._render_word("TELEGRAM") + cls._render_word("ADBOT")
        widest = max((len(line) for line in out), default=0)
        if widest > max_width:
            # Terminal too narrow for the block font - fall back to plain text.
            return ["TELEGRAM ADBOT"]
        return out


# ===========================================================================
#  UI
# ===========================================================================

from prompt_toolkit.application import Application
from prompt_toolkit.completion import Completer, Completion
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import (
    ConditionalContainer,
    Float,
    FloatContainer,
    HSplit,
    Layout,
    VSplit,
    Window,
    WindowAlign,
)
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension as D
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.layout.processors import ConditionalProcessor, PasswordProcessor
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import Frame, TextArea


class Cancelled(Exception):
    """Raised inside a command when the user presses Esc."""


COMMANDS: List[Tuple[str, str]] = [
    ("/help", "Show This List"),
    ("/api", "Set The Global Telegram Api Id And Api Hash"),
    ("/login", "Add Accounts, One After Another"),
    ("/accounts", "List Accounts And Their State"),
    ("/msg", "Set The Message Link To Forward"),
    ("/profile", "Edit Name, Bio, Username And Profile Photo"),
    ("/delay", "Set Message, Cycle, Stagger And Join Delays"),
    ("/join", "Join A t.me/addlist Chat Folder"),
    ("/logs", "Set The Log Bot Token And Channel"),
    ("/groups", "Show The Forward Target List"),
    ("/skiplist", "View Or Clear Skipped Groups"),
    ("/status", "Engine And Per-Account Statistics"),
    ("/logtail", "Show The End Of The Log File"),
    ("/license", "Show Your Licence Id And Trial Status"),
    ("/enable", "Re-Enable An Account"),
    ("/disable", "Pause An Account Without Deleting It"),
    ("/remove", "Delete An Account And Its Session"),
    ("/start", "Start Forwarding On All Accounts"),
    ("/stop", "Stop All Accounts"),
    ("/exit", "Quit"),
]


class SlashCompleter(Completer):
    """
    Drops down the command list the moment you type '/', with descriptions on
    the right. Arrow keys move through it, Enter or Tab accepts.

    Stays quiet while a command is asking a question - you shouldn't get a
    command menu when you're typing a phone number.
    """

    def __init__(self, is_active: Callable[[], bool]) -> None:
        self.is_active = is_active

    def get_completions(self, document, complete_event):
        if not self.is_active():
            return
        text = document.text_before_cursor.lstrip()
        if not text.startswith("/"):
            return
        # Only complete the command word itself, not anything typed after it.
        if " " in text:
            return
        word = text.lower()
        for name, description in COMMANDS:
            if name.startswith(word):
                yield Completion(
                    name,
                    start_position=-len(text),
                    display=name,
                    display_meta=description,
                )


class UI:
    """
    Claude Code style terminal interface.

    Commands take no arguments - each one walks you through its questions,
    which keeps the surface tiny and makes conditional steps (like 2FA only
    when Telegram asks for it) natural.
    """

    MAX_LINES = 2000

    def __init__(
        self,
        store: Store,
        state: StateStore,
        logger: FileLogger,
        log_channel: TelegramLogChannel,
        engine: Engine,
    ) -> None:
        self.store = store
        self.state = state
        self.logger = logger
        self.log_channel = log_channel
        self.engine = engine

        self.lines: List[Any] = []
        self.scroll = 0
        self.busy = False
        self.busy_label = ""
        self._pending: Optional[asyncio.Future] = None
        self._mask = False
        self.prompt_label = "> "
        self.should_exit = False
        self.banner_lines = Banner.lines()
        self.show_banner = True

        self.input_area = TextArea(
            height=1,
            multiline=False,
            wrap_lines=False,
            accept_handler=self._on_accept,
            style="class:input",
            # The command menu only makes sense at the top-level prompt.
            completer=SlashCompleter(lambda: self._pending is None),
            complete_while_typing=True,
            input_processors=[
                ConditionalProcessor(
                    PasswordProcessor("*"), Condition(lambda: self._mask)
                )
            ],
        )
        self.app: Optional[Application] = None

    # ------------------------------------------------------------------
    #  Output
    # ------------------------------------------------------------------

    def write(self, text: str = "", style: str = "") -> None:
        for raw in str(text).split("\n"):
            self.lines.append((style, raw))
        if len(self.lines) > self.MAX_LINES:
            self.lines = self.lines[-self.MAX_LINES :]
        self.scroll = 0
        self._refresh()

    # All four go through word_case so the interface reads consistently.
    def ok(self, text: str) -> None:
        self.write(f"  {word_case(text)}", "class:ok")

    def err(self, text: str) -> None:
        self.write(f"  {word_case(text)}", "class:err")

    def warn(self, text: str) -> None:
        self.write(f"  {word_case(text)}", "class:warn")

    def dim(self, text: str) -> None:
        self.write(f"  {word_case(text)}", "class:dim")

    def head(self, text: str) -> None:
        self.write("")
        self.write(word_case(text), "class:head")

    def _refresh(self) -> None:
        if self.app:
            try:
                self.app.invalidate()
            except Exception:
                pass

    # ------------------------------------------------------------------
    #  Interactive prompts
    # ------------------------------------------------------------------

    async def ask(
        self,
        label: str,
        mask: bool = False,
        optional: bool = False,
        default: str = "",
    ) -> str:
        """
        Show `label` in the input box and wait for the user. Esc cancels the
        whole command. An empty answer is allowed when `optional`.
        """
        suffix = ""
        if default:
            suffix = f" [{default}]"
        elif optional:
            suffix = " [enter to skip]"

        label = word_case(label)
        while True:
            self.prompt_label = f"{label}{suffix} : "
            self._mask = mask
            # A plain asyncio future would be bound to whichever loop created
            # it. Commands can run on the engine loop while the keystroke that
            # answers them arrives on the UI loop, and setting a future from
            # the wrong loop silently does nothing - which looks exactly like
            # "I typed the code and the app froze". A concurrent future is
            # thread-safe, and wrap_future makes it awaitable from either side.
            import concurrent.futures

            self._pending = concurrent.futures.Future()
            self._refresh()
            try:
                answer = await asyncio.wrap_future(self._pending)
            finally:
                self._pending = None
                self._mask = False
                self.prompt_label = "> "

            if answer is None:
                raise Cancelled()

            answer = answer.strip()
            if not answer and default:
                return default
            if not answer and not optional:
                self.err("a value is required (Esc to cancel)")
                continue
            return answer

    async def confirm(self, label: str, default_yes: bool = False) -> bool:
        hint = "Y/n" if default_yes else "y/N"
        answer = await self.ask(f"{label} ({hint})", optional=True)
        if not answer:
            return default_yes
        return answer.strip().lower() in ("y", "yes")

    async def pick_account(
        self, allow_all: bool = True, prompt: str = "Select account"
    ) -> List[str]:
        """Numbered chooser. Returns a list so 'all' and 'one' look the same."""
        accounts = self.store.accounts()
        if not accounts:
            self.err("no accounts yet - run /login first")
            raise Cancelled()

        ids = list(accounts.keys())
        if len(ids) == 1 and not allow_all:
            return [ids[0]]

        self.write("")
        for index, acc_id in enumerate(ids, start=1):
            state, note = self.state.status_of(
                acc_id, bool(accounts[acc_id].get("enabled", True))
            )
            tag = "" if state == ACC_OK else f"  [{state}{' ' + note if note else ''}]"
            self.dim(f"{index}. {self.store.label(acc_id)}  ({acc_id}){tag}")
        if allow_all:
            self.dim("a. all accounts")

        options = f"1-{len(ids)}" + (" or a" if allow_all else "")
        while True:
            answer = await self.ask(f"{prompt} [{options}]")
            choice = answer.strip().lower()
            if allow_all and choice in ("a", "all"):
                return ids
            if choice.isdigit() and 1 <= int(choice) <= len(ids):
                return [ids[int(choice) - 1]]
            # Also accept the id or @username directly.
            for acc_id in ids:
                if choice in (acc_id.lower(), self.store.label(acc_id).lower().lstrip("@")):
                    return [acc_id]
            self.err(f"enter a number between 1 and {len(ids)}" + (" or 'a'" if allow_all else ""))

    def _on_accept(self, buffer) -> bool:
        text = buffer.text
        buffer.text = ""
        pending = self._pending
        if pending is not None and not pending.done():
            # concurrent.futures.Future.set_result is safe from any thread.
            try:
                pending.set_result(text)
            except Exception:
                pass
        else:
            self._dispatch(text)
        return False

    def _cancel_pending(self) -> None:
        pending = self._pending
        if pending is not None and not pending.done():
            try:
                pending.set_result(None)
            except Exception:
                pass

    # ------------------------------------------------------------------
    #  Command dispatch
    # ------------------------------------------------------------------

    def _dispatch(self, text: str) -> None:
        command = (text or "").strip()
        if not command:
            return

        name_only = command.split()[0].lower() if command.startswith("/") else ""
        # /stop and /exit must always get through - if a command is stuck
        # waiting on Telegram, halting is exactly what you need to do.
        if self.busy and name_only not in ("/stop", "/exit", "/quit"):
            self.warn(f"still working on {self.busy_label} - press Esc to cancel it")
            return

        self.write("")
        self.write(f"> {command}", "class:echo")

        if not command.startswith("/"):
            self.err("commands start with '/' - type /help to see them")
            return

        name = command.split()[0].lower()
        handler = {
            "/help": self.cmd_help,
            "/api": self.cmd_api,
            "/login": self.cmd_login,
            "/accounts": self.cmd_accounts,
            "/msg": self.cmd_msg,
            "/profile": self.cmd_profile,
            "/delay": self.cmd_delay,
            "/join": self.cmd_join,
            "/logs": self.cmd_logs,
            "/groups": self.cmd_groups,
            "/skiplist": self.cmd_skiplist,
            "/status": self.cmd_status,
            "/logtail": self.cmd_logtail,
            "/license": self.cmd_license,
            "/enable": self.cmd_enable,
            "/disable": self.cmd_disable,
            "/remove": self.cmd_remove,
            "/start": self.cmd_start,
            "/stop": self.cmd_stop,
            "/exit": self.cmd_exit,
            "/quit": self.cmd_exit,
        }.get(name)

        if handler is None:
            self.err(f"unknown command {name} - type /help")
            return

        # /stop and /exit run alongside a busy command instead of replacing it.
        interrupt = self.busy and name in ("/stop", "/exit", "/quit")
        asyncio.ensure_future(self._run_command(name, handler, interrupt=interrupt))

    async def _run_command(
        self, name: str, handler: Callable, interrupt: bool = False
    ) -> None:
        if not interrupt:
            self.busy = True
            self.busy_label = name
        try:
            await handler()
        except Cancelled:
            self.warn("cancelled")
        except Exception as exc:
            self.err(f"command failed: {exc}")
            self.logger.exception(f"Command {name} failed", exc)
        finally:
            # An interrupt command must not clear the busy flag belonging to
            # the command it ran alongside.
            if not interrupt:
                self.busy = False
                self.busy_label = ""
                self.prompt_label = "> "
            self._refresh()

    async def engine_call(self, coro):
        """Await work that must happen on the engine's loop."""
        return await asyncio.wrap_future(self.engine.submit(coro))

    # ------------------------------------------------------------------
    #  Commands
    # ------------------------------------------------------------------

    async def _ok_while_running(self, what: str) -> bool:
        """
        Extra API calls on top of an active forwarding cycle are exactly how
        accounts pick up spam flags, so make it a deliberate choice.
        """
        if not self.engine.running:
            return True
        self.warn(f"{what} while forwarding is running raises the spam-flag risk")
        self.dim("Consider /stop first, then re-run /start afterwards.")
        if await self.confirm("Continue anyway?"):
            return True
        self.warn("cancelled")
        return False

    async def cmd_help(self) -> None:
        self.head("Commands")
        for name, description in COMMANDS:
            self.write(f"  {name:<12} {description}", "class:dim")
        self.write("")
        self.dim("Commands ask for what they need - no arguments to remember.")
        self.dim("Esc cancels a command. PageUp / PageDown scroll. Ctrl+C quits.")

    async def cmd_api(self) -> None:
        self.head("Telegram Api Credentials")
        self.dim("Get these from https://my.telegram.org > API development tools")
        current_id = str(self.store.get_global("api_id", ""))
        api_id = await self.ask("api_id", default=current_id)
        if not str(api_id).strip().isdigit():
            self.err("api_id must be a number")
            return
        api_hash = await self.ask(
            "api_hash", default=str(self.store.get_global("api_hash", ""))
        )
        self.store.set_global("api_id", str(api_id).strip())
        self.store.set_global("api_hash", str(api_hash).strip())
        self.ok("API credentials saved")

    async def _login_one(self) -> Optional[bool]:
        """
        Logs in a single account.

        Returns True on success, False on failure, or None if the user chose to
        stop (empty phone number), which ends the batch.
        """
        phone = await self.ask(
            "Phone number (with country code), or blank to finish", optional=True
        )
        phone = re.sub(r"[\s\-()]", "", (phone or "").strip())
        if not phone:
            return None
        if not re.fullmatch(r"\+?\d{6,20}", phone):
            self.err("that does not look like a phone number")
            return False

        existing = self.store.find_by_phone(phone)
        acc_id = existing or self.store.allocate_id(phone)
        if existing:
            self.dim(f"re-using existing account {acc_id}")
        self.store.upsert_account(acc_id, {"phone": phone})

        account = self.engine.account(acc_id)

        async def code_cb(attempt: int = 1) -> str:
            if attempt == 1:
                self.dim("Telegram sent a login code to that number")
                self.dim("It arrives in the Telegram app, or by SMS")
            label = "Login code" if attempt == 1 else f"Login code (try {attempt})"
            return await self.ask(label, optional=False)

        async def password_cb(attempt: int = 1) -> str:
            if attempt == 1:
                self.dim("This account has two-step verification enabled")
            label = "2FA password" if attempt == 1 else f"2FA password (try {attempt})"
            return await self.ask(label, mask=True)

        async def retry_cb(message: str) -> None:
            self.err(message + " - try again")
            self._refresh()

        self.dim("requesting login code...")
        self._refresh()
        ok, detail = await self.engine_call(
            account.login(phone, code_cb, password_cb, retry_cb)
        )
        if ok:
            self.ok(f"{acc_id}: {detail}")
            self.dim(f"session saved to sessions/{acc_id}.session")
        else:
            self.err(f"{acc_id}: {detail}")
            if not existing and not Paths.session_file(acc_id).exists():
                self.store.delete_account(acc_id)
                self.engine.drop_account(acc_id)
        self._refresh()
        return ok

    async def cmd_login(self) -> None:
        """
        Logs in as many accounts as you like in one go: after each one it asks
        for the next phone number, and a blank answer finishes the batch. Esc
        also stops, keeping every account already logged in.
        """
        self.head("Add Accounts")
        if not self.store.has_api():
            self.err("set your API credentials first with /api")
            return

        self.dim("Log in one account after another. Leave the phone number")
        self.dim("blank (just press Enter) when you are done.")

        added: List[str] = []
        failed = 0
        while True:
            existing_before = set(self.store.account_ids())
            self.write("")
            self.write(f"  Account {len(added) + 1}", "class:head")
            try:
                result = await self._login_one()
            except Cancelled:
                # Esc mid-batch: keep what already worked, stop asking.
                self.warn("stopped adding accounts")
                break
            if result is None:
                break
            if result:
                new_ids = set(self.store.account_ids()) - existing_before
                added.extend(new_ids or ["(existing)"])
            else:
                failed += 1
                if not await self.confirm("Try another account?", default_yes=True):
                    break

        self.write("")
        total = len(self.store.account_ids())
        if added:
            self.ok(f"added {len(added)} account(s) this session - {total} in total")
        elif not failed:
            self.dim(f"no accounts added - {total} in total")
        if failed:
            self.warn(f"{failed} attempt(s) failed")
        if total:
            self.dim("Run /accounts to see them, or /start when you are ready.")
        self._refresh()

    async def cmd_accounts(self) -> None:
        accounts = self.store.accounts()
        self.head(f"Accounts ({len(accounts)})")
        if not accounts:
            self.dim("none yet - run /login")
            return
        for acc_id, data in accounts.items():
            state, note = self.state.status_of(acc_id, bool(data.get("enabled", True)))
            live = self.engine.accounts.get(acc_id)
            style = {
                ACC_OK: "class:ok",
                ACC_SPAM: "class:warn",
                ACC_BANNED: "class:err",
                ACC_RELOGIN: "class:warn",
                ACC_DISABLED: "class:dim",
            }.get(state, "class:dim")
            label = self.store.label(acc_id)
            phone = str(data.get("phone", "")) or "?"
            masked = ("*" * max(0, len(phone) - 4)) + phone[-4:] if phone != "?" else "?"
            self.write(f"  {label:<20} {acc_id:<8} {masked:<16} {state}{' ' + note if note else ''}", style)
            forward = str(self.store.resolve(acc_id, "forward_url") or "")
            detail = []
            if forward:
                detail.append(f"msg {forward}")
            detail.append(f"delay {int(self.store.resolve(acc_id, 'msg_delay') or 0)}s")
            detail.append(f"cycle {human_duration(float(self.store.resolve(acc_id, 'cycle_delay') or 0))}")
            if live:
                detail.append(
                    f"sent {live.stats.sent} failed {live.stats.failed} cycles {live.stats.cycles}"
                )
            self.dim("    " + "  |  ".join(detail))

    async def cmd_msg(self) -> None:
        self.head("Forward Message")
        self.dim("Paste the link of the message to forward, e.g. https://t.me/mychannel/42")
        targets = await self.pick_account(allow_all=True, prompt="Set message for")
        current = ""
        if len(targets) == 1:
            current = str(self.store.resolve(targets[0], "forward_url") or "")
        else:
            current = str(self.store.get_global("forward_url", "") or "")
        link = await self.ask("Message link", default=current)

        if not SourceRef.parse(link):
            self.err("that link does not point at a specific message")
            self.dim("expected something like https://t.me/channel/123")
            return

        if len(targets) == len(self.store.account_ids()):
            # Applying to everyone: store globally and clear per-account overrides.
            self.store.set_global("forward_url", link)
            for acc_id in targets:
                self.store.upsert_account(acc_id, {"forward_url": ""})
            self.ok(f"forward message set for all accounts: {link}")
        else:
            for acc_id in targets:
                self.store.upsert_account(acc_id, {"forward_url": link})
            self.ok(f"forward message set for {', '.join(self.store.label(a) for a in targets)}")

    async def cmd_profile(self) -> None:
        self.head("Edit Profile")
        if not await self._ok_while_running("Profile edits"):
            return
        self.dim("Leave a field empty to keep it unchanged.")
        targets = await self.pick_account(allow_all=True, prompt="Edit profile for")

        first = await self.ask("First name", optional=True)
        last = await self.ask("Last name", optional=True)
        bio = await self.ask(f"Bio (max {BIO_MAX_LEN} chars)", optional=True)
        username = await self.ask("Username (without @)", optional=True)
        photo = await self.ask("Profile photo path", optional=True)

        if not any([first, last, bio, username, photo]):
            self.warn("nothing to change")
            return

        if photo and not Path(photo.strip().strip('"')).expanduser().exists():
            self.err(f"photo not found: {photo}")
            return
        photo = photo.strip().strip('"') if photo else ""

        if username and len(targets) > 1:
            self.dim(
                "usernames are unique, so each account gets a numbered variant"
            )

        for acc_id in targets:
            label = self.store.label(acc_id)
            self.write("")
            self.write(f"  {label}", "class:head")
            account = self.engine.account(acc_id)
            ok, detail = await self.engine_call(account.connect())
            if not ok:
                self.err(f"    {detail}")
                continue

            profile = self.engine.profile

            if first or last:
                current = self.store.account(acc_id)
                use_first = first or (current.get("display_name", "").split(" ")[0] if current.get("display_name") else "")
                result = await self.engine_call(
                    profile.set_name(account.client, use_first, last)
                )
                (self.ok if result.ok else self.err)(f"    {result.detail}")

            if bio:
                result = await self.engine_call(profile.set_bio(account.client, bio))
                (self.ok if result.ok else self.err)(f"    {result.detail}")

            if username:
                result = await self.engine_call(
                    profile.set_username(account.client, username)
                )
                (self.ok if result.ok else self.err)(f"    {result.detail}")

            if photo:
                result = await self.engine_call(profile.set_photo(account.client, photo))
                (self.ok if result.ok else self.err)(f"    {result.detail}")

            # Refresh the cached username so the side panel stays accurate.
            try:
                await self.engine_call(account.connect())
            except Exception:
                pass
        self._refresh()

    async def cmd_delay(self) -> None:
        self.head("Delays")
        self.dim("Leave a field empty to keep the current value.")
        scope = await self.ask(
            "Apply to (g)lobal defaults or one (a)ccount?", default="g"
        )
        per_account = scope.strip().lower().startswith("a")

        acc_ids: List[str] = []
        if per_account:
            acc_ids = await self.pick_account(allow_all=True, prompt="Set delays for")

        def current(key: str) -> str:
            if per_account and len(acc_ids) == 1:
                return str(int(float(self.store.resolve(acc_ids[0], key) or 0)))
            return str(int(float(self.store.get_global(key, 0) or 0)))

        msg_delay = await self.ask(
            "Seconds between messages", optional=True, default=current("msg_delay")
        )
        cycle_delay = await self.ask(
            "Seconds between cycles", optional=True, default=current("cycle_delay")
        )

        stagger = join_delay = ""
        if not per_account:
            stagger = await self.ask(
                "Seconds between account starts",
                optional=True,
                default=str(int(float(self.store.get_global("stagger", 60) or 0))),
            )
            join_delay = await self.ask(
                "Seconds between addlist join batches",
                optional=True,
                default=str(int(float(self.store.get_global("join_delay", 20) or 0))),
            )

        def to_int(value: str) -> Optional[int]:
            try:
                number = int(float(str(value).strip()))
                return number if number >= 0 else None
            except (TypeError, ValueError):
                return None

        applied: List[str] = []
        if per_account:
            for key, value in (("msg_delay", msg_delay), ("cycle_delay", cycle_delay)):
                number = to_int(value)
                if number is None:
                    continue
                for acc_id in acc_ids:
                    self.store.upsert_account(acc_id, {key: number})
                applied.append(f"{key}={number}s")
            scope_text = ", ".join(self.store.label(a) for a in acc_ids)
        else:
            for key, value in (
                ("msg_delay", msg_delay),
                ("cycle_delay", cycle_delay),
                ("stagger", stagger),
                ("join_delay", join_delay),
            ):
                number = to_int(value)
                if number is None:
                    continue
                self.store.set_global(key, number)
                applied.append(f"{key}={number}s")
            scope_text = "global defaults"

        if applied:
            self.ok(f"{scope_text}: {', '.join(applied)}")
            if to_int(msg_delay) is not None and to_int(msg_delay) < 10:
                self.warn("delays under 10s significantly raise the spam-flag risk")
        else:
            self.warn("nothing changed")

    async def cmd_join(self) -> None:
        self.head("Join Chat Folder (Addlist)")
        if not await self._ok_while_running("Joining"):
            return
        self.dim("A t.me/addlist link is a shareable chat folder - all of its")
        self.dim("chats are joined in one go.")
        targets = await self.pick_account(allow_all=True, prompt="Join with")
        url = await self.ask(
            "Addlist link", default=str(self.store.get_global("addlist_url", "") or "")
        )

        slug = AddListJoiner.parse_slug(url)
        if not slug:
            self.err("that is not a valid t.me/addlist link")
            return
        self.store.set_global("addlist_url", url.strip())

        join_delay = float(self.store.get_global("join_delay", 20) or 20)
        for acc_id in targets:
            label = self.store.label(acc_id)
            self.write("")
            self.write(f"  {label}", "class:head")
            account = self.engine.account(acc_id)
            ok, detail = await self.engine_call(account.connect())
            if not ok:
                self.err(f"    {detail}")
                continue

            self.dim("    checking folder...")
            report: JoinReport = await self.engine_call(
                self.engine.joiner.join(
                    account.client, slug, acc_id, join_delay=join_delay
                )
            )
            if report.title:
                self.dim(f"    folder: {report.title}")
            if report.joined:
                self.ok(f"    joined {report.joined} chat(s)")
            if report.already:
                self.dim(f"    already in {report.already} chat(s)")
            if report.failed:
                self.err(f"    failed on {report.failed} chat(s)")
            for message in report.errors_seen[:3]:
                self.err(f"      {message}")
            if not report.joined and not report.failed:
                self.dim(f"    {report.detail}")
        self.dim("")
        self.dim("GROUPS.txt was not modified - joining and forwarding stay separate.")
        self._refresh()

    async def cmd_logs(self) -> None:
        self.head("Success Log Channel")
        self.dim("Successful forwards get posted here by your bot.")
        self.dim("Create a bot with @BotFather and add it to the channel as admin.")
        token = await self.ask(
            "Bot token", default=str(self.store.get_global("log_bot_token", "") or "")
        )
        channel = await self.ask(
            "Channel (@name or -100... id)",
            default=str(self.store.get_global("log_channel", "") or ""),
        )
        self.store.set_global("log_bot_token", token.strip())
        self.store.set_global("log_channel", channel.strip())
        self.ok("log channel saved")

        if await self.confirm("Send a test message now?", default_yes=True):
            sample = self.log_channel.format_success(
                "example_group", "https://t.me/example_group/1"
            )
            ok, detail = await asyncio.get_running_loop().run_in_executor(
                None, self.log_channel.send_now, sample
            )
            if ok:
                self.ok("test message sent - check the channel")
            else:
                self.err(f"test failed: {detail}")

    async def cmd_groups(self) -> None:
        groups = GroupList.load()
        self.head(f"Forward Targets ({len(groups)})")
        self.dim(f"file: {Paths.groups_file()}")
        if not groups:
            self.warn("empty - add one group link per line, then run /start")
            return
        bad = 0
        for link in groups[:25]:
            target = TargetParser.parse(link)
            if target is None:
                bad += 1
                self.err(f"  unparseable: {link}")
            else:
                self.dim(f"  {target.display}")
        if len(groups) > 25:
            self.dim(f"  ... and {len(groups) - 25} more")
        if bad:
            self.warn(f"{bad} link(s) could not be parsed and will be ignored")

    async def cmd_skiplist(self) -> None:
        all_skips = self.state.all_skips()
        total = sum(len(v) for v in all_skips.values())
        self.head(f"Skiplist ({total})")
        if not total:
            self.dim("nothing skipped")
            return
        for acc_id, entries in all_skips.items():
            if not entries:
                continue
            self.write(f"  {self.store.label(acc_id)}", "class:head")
            for chat_key, entry in list(entries.items())[:20]:
                until = entry.get("until")
                when = (
                    "permanent"
                    if until is None
                    else f"{human_duration(float(until) - now_ts())} left"
                )
                self.dim(f"    {chat_key:<32} {when:<14} {entry.get('reason','')}")
            if len(entries) > 20:
                self.dim(f"    ... and {len(entries) - 20} more")
        self.write("")
        if await self.confirm("Clear the skiplist?"):
            scope = await self.ask("Clear for (a)ll or one account?", default="a")
            if scope.strip().lower().startswith("a"):
                count = self.state.clear_skips(None)
                self.ok(f"cleared {count} entries")
            else:
                chosen = await self.pick_account(allow_all=False, prompt="Clear for")
                count = self.state.clear_skips(chosen[0])
                self.ok(f"cleared {count} entries for {self.store.label(chosen[0])}")

    async def cmd_status(self) -> None:
        totals = self.engine.totals()
        self.head("Status")
        self.write(
            f"  engine        {'RUNNING' if self.engine.running else 'stopped'}",
            "class:ok" if self.engine.running else "class:dim",
        )
        if self.engine.running and self.engine.started_at:
            self.dim(f"  uptime        {human_duration(now_ts() - self.engine.started_at)}")
        self.dim(f"  forwarded     {totals['sent']}")
        self.dim(f"  failed        {totals['failed']}")
        self.dim(f"  skipped       {totals['skipped']}")
        self.dim(f"  cycles        {totals['cycles']}")
        self.dim(f"  groups        {len(GroupList.load())}")
        self.dim(f"  log channel   {'configured' if self.log_channel.configured() else 'not set'}")

        accounts = self.store.accounts()
        if accounts:
            self.head("Per Account")
            for acc_id, data in accounts.items():
                state, note = self.state.status_of(acc_id, bool(data.get("enabled", True)))
                live = self.engine.accounts.get(acc_id)
                line = f"  {self.store.label(acc_id):<20} {state}{' ' + note if note else ''}"
                self.write(line, "class:ok" if state == ACC_OK else "class:warn")
                if live:
                    self.dim(
                        f"    sent {live.stats.sent}  failed {live.stats.failed}  "
                        f"skipped {live.stats.skipped}  cycles {live.stats.cycles}"
                    )
                    if live.stats.current:
                        self.dim(f"    {live.stats.current}")

    async def cmd_logtail(self) -> None:
        self.head("Log File (Last 25 Lines)")
        self.dim(f"file: {Paths.logs_file()}")
        tail = self.logger.tail(25)
        if not tail:
            self.dim("empty")
            return
        for line in tail:
            text = line.rstrip()
            style = "class:dim"
            if "[SUCCESS]" in text:
                style = "class:ok"
            elif "[ERROR" in text:
                style = "class:err"
            elif "[WARNING" in text:
                style = "class:warn"
            self.write(f"  {text}", style)

    async def cmd_license(self) -> None:
        self.head("Licence")
        state = LICENSE_STATE
        if state is None:
            self.dim("Running from source without the licence gate.")
            return

        from .licensing import TELEGRAM_CONTACT

        self.write(f"  Licence ID   {state.license_id}", "class:ok")
        self.write(f"  Status       {state.short()}", "class:dim")
        if state.expires_at:
            self.write(
                f"  Expires      {state.expires_at.strftime('%d %b %Y at %H:%M UTC')}",
                "class:dim",
            )
        self.write(
            f"  Last check   {'online' if state.online else 'offline - using local copy'}",
            "class:dim",
        )
        self.write("")
        if state.is_lifetime:
            self.dim("Lifetime licence - nothing expires.")
        else:
            self.dim(f"To buy or extend, send the Licence ID above to {TELEGRAM_CONTACT}")
            self.dim("Changes apply the next time you start AdBot.")

    async def cmd_enable(self) -> None:
        chosen = await self.pick_account(allow_all=True, prompt="Enable")
        for acc_id in chosen:
            self.store.upsert_account(acc_id, {"enabled": True})
            self.state.clear_account_flags(acc_id)
            self.ok(f"{self.store.label(acc_id)} enabled and flags cleared")
        self._refresh()

    async def cmd_disable(self) -> None:
        chosen = await self.pick_account(allow_all=True, prompt="Disable")
        for acc_id in chosen:
            self.store.upsert_account(acc_id, {"enabled": False})
            account = self.engine.accounts.get(acc_id)
            if account:
                account.stop()
            self.ok(f"{self.store.label(acc_id)} disabled")
        self._refresh()

    async def cmd_remove(self) -> None:
        chosen = await self.pick_account(allow_all=False, prompt="Remove")
        acc_id = chosen[0]
        label = self.store.label(acc_id)
        self.warn(f"this deletes {label} and its saved session")
        if not await self.confirm(f"Really remove {label}?"):
            self.warn("cancelled")
            return
        account = self.engine.accounts.get(acc_id)
        if account:
            account.stop()
            try:
                await self.engine_call(account.disconnect())
            except Exception:
                pass
        self.engine.drop_account(acc_id)
        self.state.clear_account_flags(acc_id)
        self.state.clear_skips(acc_id)
        self.store.delete_account(acc_id)
        self.ok(f"{label} removed")
        self._refresh()

    async def cmd_start(self) -> None:
        ok, detail = self.engine.start_all()
        if ok:
            self.ok(detail)
            self.dim("everything runs in the background - the terminal stays clean")
            self.dim("watch progress in the side panel, /status or /logtail")
        else:
            self.err(detail)

    async def cmd_stop(self) -> None:
        ok, detail = self.engine.stop_all()
        (self.ok if ok else self.warn)(detail)

    async def cmd_exit(self) -> None:
        self.warn("shutting down...")
        self.should_exit = True
        if self.app:
            self.app.exit()

    # ------------------------------------------------------------------
    #  Rendering
    # ------------------------------------------------------------------

    def _banner_fragments(self) -> List[Tuple[str, str]]:
        out: List[Tuple[str, str]] = []
        for line in self.banner_lines:
            out.append(("class:banner", line + "\n"))
        return out

    def _output_fragments(self) -> List[Tuple[str, str]]:
        # Chrome above/below the output area: logo frame (banner + 2 border
        # rows), prompt frame (3 rows) and the status bar (1 row).
        height = 20
        if self.app:
            try:
                chrome = (len(self.banner_lines) + 2 if self.show_banner else 0) + 4
                height = max(5, self.app.output.get_size().rows - chrome)
            except Exception:
                height = 20
        visible = self.lines
        if self.scroll:
            end = max(0, len(visible) - self.scroll)
            visible = visible[:end]
        visible = visible[-height:]
        out: List[Tuple[str, str]] = []
        for style, text in visible:
            out.append((style or "", text + "\n"))
        if not out:
            out.append(("class:dim", "\n"))
        return out

    def _panel_fragments(self) -> List[Tuple[str, str]]:
        # The surrounding Frame supplies the "ACCOUNTS" title.
        out: List[Tuple[str, str]] = []
        accounts = self.store.accounts()
        if not accounts:
            out.append(("class:dim", "No Accounts\n"))
            out.append(("class:dim", "Run /login\n"))
            return out

        for acc_id, data in accounts.items():
            state, note = self.state.status_of(acc_id, bool(data.get("enabled", True)))
            live = self.engine.accounts.get(acc_id)
            style, dot = {
                ACC_OK: ("class:ok", "*"),
                ACC_SPAM: ("class:warn", "!"),
                ACC_BANNED: ("class:err", "x"),
                ACC_RELOGIN: ("class:warn", "?"),
                ACC_DISABLED: ("class:dim", "-"),
            }.get(state, ("class:dim", "-"))

            label = self.store.label(acc_id)
            if len(label) > 16:
                label = label[:15] + "~"
            out.append((style, f"{dot} {label}\n"))

            if state != ACC_OK:
                detail = f"{state} {note}".strip()
            elif live and live.stats.current:
                detail = live.stats.current
            else:
                detail = "Idle"
            detail = word_case(detail)
            if len(detail) > 19:
                detail = detail[:18] + "~"
            out.append(("class:dim", f"  {detail}\n"))

            if live and (live.stats.sent or live.stats.failed):
                out.append(
                    (
                        "class:dim",
                        f"  {live.stats.sent} Sent {live.stats.failed} Err\n",
                    )
                )
        return out

    def _status_fragments(self) -> List[Tuple[str, str]]:
        totals = self.engine.totals()
        running = self.engine.running
        state = ("class:running", " RUNNING ") if running else ("class:idle", " IDLE ")
        accounts = self.store.accounts()
        usable = sum(
            1
            for acc_id, data in accounts.items()
            if self.state.is_usable(acc_id, bool(data.get("enabled", True)))
        )
        info = (
            f"  Sent {totals['sent']}  Failed {totals['failed']}  "
            f"Skipped {totals['skipped']}  Cycles {totals['cycles']}  "
            f"Accounts {usable}/{len(accounts)}  Groups {len(GroupList.load())}"
        )
        frags = [state, ("class:status", info)]
        if self.busy:
            frags.append(("class:warn", f"   [{self.busy_label}]"))
        if self.scroll:
            frags.append(("class:warn", f"   scrolled -{self.scroll}"))
        return frags

    def _prompt_fragments(self) -> List[Tuple[str, str]]:
        return [("class:promptlabel", self.prompt_label)]

    def build_application(self) -> Application:
        bindings = KeyBindings()

        def cancel_or_clear(event) -> None:
            if self._pending is not None and not self._pending.done():
                self._cancel_pending()
            else:
                self.input_area.buffer.text = ""

        # A lone Esc is ambiguous to the terminal's escape-sequence parser, so
        # it only registers after a short delay. Ctrl+G cancels instantly.
        bindings.add("escape", eager=True)(cancel_or_clear)
        bindings.add("c-g")(cancel_or_clear)

        @bindings.add("c-c")
        def _(event) -> None:
            self.should_exit = True
            event.app.exit()

        @bindings.add("c-d")
        def _(event) -> None:
            self.should_exit = True
            event.app.exit()

        @bindings.add("pageup")
        def _(event) -> None:
            self.scroll = min(self.scroll + 10, max(0, len(self.lines) - 1))

        @bindings.add("pagedown")
        def _(event) -> None:
            self.scroll = max(0, self.scroll - 10)

        @bindings.add("c-l")
        def _(event) -> None:
            self.lines.clear()
            self.scroll = 0

        # The prompt label grows when a command is asking a question
        # ("Phone number: "), so this column re-sizes itself every render.
        prompt_window = Window(
            FormattedTextControl(self._prompt_fragments),
            width=lambda: D.exact(len(self.prompt_label)),
            height=D.exact(1),
            dont_extend_width=True,
        )

        left = HSplit(
            [
                # Logo in its own orange box.
                ConditionalContainer(
                    Frame(
                        Window(
                            FormattedTextControl(self._banner_fragments),
                            height=D.exact(len(self.banner_lines)),
                            align=WindowAlign.LEFT,
                        ),
                        style="class:frame",
                    ),
                    filter=Condition(lambda: self.show_banner),
                ),
                # Prompt sits directly under the logo, not at the bottom.
                Frame(
                    VSplit([prompt_window, self.input_area]),
                    style="class:frame",
                ),
                # Responses flow below the prompt.
                Window(FormattedTextControl(self._output_fragments), wrap_lines=True),
            ]
        )

        body = VSplit(
            [
                left,
                Frame(
                    Window(
                        FormattedTextControl(self._panel_fragments),
                        style="class:panel",
                    ),
                    title="ACCOUNTS",
                    style="class:frame",
                    width=D.exact(24),
                ),
            ]
        )

        root = FloatContainer(
            content=HSplit(
                [
                    body,
                    Window(
                        FormattedTextControl(self._status_fragments),
                        height=D.exact(1),
                        style="class:status",
                    ),
                ]
            ),
            floats=[
                # The '/' command drop-down, anchored to the cursor.
                Float(
                    xcursor=True,
                    ycursor=True,
                    content=CompletionsMenu(max_height=12, scroll_offset=1),
                )
            ],
        )

        style = Style.from_dict(
            {
                # Bot voice: orange. User voice: white. Bold throughout so the
                # text reads as crisply as the block-font logo.
                "banner": ORANGE + " bold",
                "head": ORANGE + " bold",
                "dim": "#d99a63 bold",       # ordinary response text
                "echo": "#ffffff bold",      # the command you typed
                "input": "#ffffff bold",     # what you're typing now
                "rule": ORANGE,
                "promptlabel": ORANGE + " bold",
                # Orange boxes around the logo, prompt and account panel.
                "frame": ORANGE,
                "frame.border": ORANGE,
                "frame.label": ORANGE + " bold",
                # Outcome colours still carry meaning.
                "ok": "#4ade80 bold",
                "err": "#f87171 bold",
                "warn": "#fbbf24 bold",
                "panel": "#d99a63 bold",
                "panelhead": ORANGE + " bold",
                "status": "bg:#1f2937 #d99a63 bold",
                "running": "bg:#166534 #ffffff bold",
                "idle": "bg:#374151 #d1d5db bold",
                # '/' drop-down
                "completion-menu": "bg:#2b2118 #d99a63",
                "completion-menu.completion": "bg:#2b2118 #d99a63",
                "completion-menu.completion.current": f"bg:{ORANGE} #1a1a1a bold",
                "completion-menu.meta.completion": "bg:#2b2118 #9a7a5c",
                "completion-menu.meta.completion.current": f"bg:{ORANGE} #1a1a1a",
                "scrollbar.background": "bg:#2b2118",
                "scrollbar.button": f"bg:{ORANGE}",
            }
        )

        return Application(
            layout=Layout(root, focused_element=self.input_area),
            key_bindings=bindings,
            style=style,
            full_screen=True,
            mouse_support=False,
            refresh_interval=1.0,
        )

    async def run(self) -> None:
        self.app = self.build_application()
        self.greet()
        await self.app.run_async()

    def greet(self) -> None:
        self.write("")
        self.dim("Terminal advertisement bot for Telegram.  Type /help for commands.")
        self.write("")
        if LICENSE_STATE is not None:
            style = "class:warn" if LICENSE_STATE.is_trial else "class:ok"
            self.write(f"  {LICENSE_STATE.short()}  -  /license", style)
            self.write("")
        if not self.store.has_api():
            self.warn("no API credentials yet - start with /api")
        elif not self.store.account_ids():
            self.warn("no accounts yet - run /login")
        else:
            accounts = self.store.accounts()
            self.dim(
                f"{len(accounts)} account(s) loaded, "
                f"{len(GroupList.load())} group(s) in GROUPS.txt"
            )
            if not str(self.store.get_global("forward_url", "") or "").strip():
                self.warn("no forward message set - run /msg")


# ===========================================================================
#  Entry point
# ===========================================================================


async def main_async() -> None:
    Paths.ensure()
    store = Store()
    state = StateStore()
    logger = FileLogger()
    policy = ErrorPolicy(store)
    log_channel = TelegramLogChannel(store, logger)
    log_channel.start()
    engine = Engine(store, state, logger, log_channel, policy)
    engine.start_loop()

    logger.info("=" * 60)
    logger.info("Telegram AdBot terminal started")

    ui = UI(store, state, logger, log_channel, engine)
    try:
        await ui.run()
    finally:
        logger.info("Shutting down")
        engine.shutdown()
        log_channel.stop()


def main() -> None:
    if sys.platform == "win32":
        # Selector loop keeps Telethon's socket handling predictable on Windows.
        try:
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        except AttributeError:
            pass
    try:
        asyncio.run(main_async())
    except (KeyboardInterrupt, EOFError):
        pass
    print("\nTelegram AdBot stopped.")


if __name__ == "__main__":
    main()
