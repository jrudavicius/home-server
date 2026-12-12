"""Reconcile accepted exits with completed announces from the pinned daemon."""

from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import urlsplit

from daemon import DaemonConnection, NotSent, RPC_DIR, UNCERTAIN_WRITER


FIELDS = ["hash_string", "status", "metadata_percent_complete", "trackers", "tracker_stats"]
HASH = re.compile(r"[0-9a-f]{40}")
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
HOOKS = ["script_torrent_added_enabled", "script_torrent_done_enabled", "script_torrent_done_seeding_enabled"]
NATIVE = "native"
AMBIGUOUS = "ambiguous"
PENDING = "pending"
ISSUED = "issued"
SUCCEEDED = "succeeded"
FAILED = "failed"

# Frozen pre-migration SQLite values. Keep these independent of display copy.
LEGACY_PHASES = (
    (NATIVE, "Waiting for Transmission"),
    (AMBIGUOUS, "Waiting for a newer tracker result"),
    (PENDING, "Waiting for permitted reannounce"),
    (ISSUED, "Awaiting tracker result"),
    (SUCCEEDED, "Subsequent tracker announce succeeded"),
    (FAILED, "Subsequent tracker announce failed"),
)
# Native failure backoff tops out around two hours. Bound the life of each item.
WORK_LIFETIME = 2 * 3600


def tracker_policy(path):
    policy = json.loads(Path(path).read_text())
    hosts = policy["tracker_hosts"]
    if not isinstance(hosts, list) or not hosts:
        raise ValueError("Provide exact tracker hostnames from the owner's torrent metadata")
    for host in hosts:
        if (not isinstance(host, str) or len(host) > 253 or "." not in host
                or not all(LABEL.fullmatch(label) for label in host.split("."))):
            raise ValueError("Invalid tracker hostname")
    return set(hosts), policy.get("exclusive_rpc") is True


class RPC:
    def __init__(self, authorization):
        self.authorization = authorization
        self.headers = {"Content-Type": "application/json"}
        self.connection = None

    @property
    def generation(self):
        value = (RPC_DIR / "daemon-id").read_text().strip()
        if not re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value):
            raise ValueError("Invalid daemon launch identifier")
        return value

    @contextmanager
    def guarded(self):
        with closing(DaemonConnection()) as conn:
            conn.connect()
            conn.auto_open = False  # Reconnecting would lose the gateway's lock.
            self.connection = conn
            try:
                yield
            finally:
                self.connection = None

    def call(self, method, params):
        if method == "torrent_reannounce":
            ids = params.get("ids")
            if not isinstance(ids, list) or len(ids) != 1 or not isinstance(ids[0], str) or not HASH.fullmatch(ids[0]):
                raise ValueError("A single stable torrent hash is required")
        message = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        for attempt in range(2):
            with nullcontext(self.connection) if self.connection else closing(DaemonConnection()) as conn:
                headers = {**self.headers, "Authorization": self.authorization()}
                conn.request("POST", "/transmission/rpc", message, headers)
                response = conn.getresponse()
                body = response.read()
                if response.status == 409 and attempt == 0 and method != "torrent_reannounce":
                    token = response.getheader("X-Transmission-Session-Id")
                    if not token:
                        raise ValueError("Missing daemon session")
                    self.headers["X-Transmission-Session-Id"] = token
                    continue
                if (response.status in (401, 403, 409) or
                        (response.status == 503 and response.getheader("X-Seedbox-Dispatch") == "not-sent")):
                    raise NotSent("Daemon unavailable before dispatch")
                if response.status != 200:
                    raise OSError("Private RPC unavailable")
                reply = json.loads(body)
                if reply.get("id") != 1 or not isinstance(reply.get("result"), dict):
                    raise ValueError("Unexpected RPC result")
                return reply["result"]

    def torrents(self, torrent_hash=None):
        params = {"fields": FIELDS}
        if torrent_hash is not None:
            params["ids"] = [torrent_hash]
        return self.call("torrent_get", params)["torrents"]

    def exclusive(self):
        session = self.call("session_get", {"fields": HOOKS})
        return all(session.get(hook) is False for hook in HOOKS)


@dataclass(frozen=True)
class Observation:
    key: str
    layout: str
    at: int
    ok: bool
    result: str
    timeout: bool
    started: int
    state: int
    due: int

    def succeeded_after(self, event):
        # During an in-flight announce the daemon can expose its start alongside
        # the previous completion. Only pair an ordered, finished start and result.
        return self.ok and self.state != 3 and event <= self.started <= self.at

    def can_advance(self, now):
        # Only the daemon's transport timeout bit establishes a client-only wait.
        # A tracker can return arbitrary failure text and a longer retry interval.
        return not self.ok and self.timeout and self.state == 1 and self.due > now


def observe(torrent, hosts):
    try:
        key = torrent["hash_string"]
        if (not HASH.fullmatch(key) or torrent["status"] not in (4, 6)
                or torrent["metadata_percent_complete"] != 1):
            return None
        trackers, stats = torrent["trackers"], torrent["tracker_stats"]
        # Stats also reflect session default trackers. Require a complete matching layout.
        def layout(rows):
            return sorted((r["tier"], r["id"], r["announce"]) for r in rows)
        entries = layout(trackers)
        if not entries or entries != layout(stats) or len({t for t, _, _ in entries}) != 1:
            return None
        for tier, _, url in entries:
            parsed = urlsplit(url)
            if (type(tier) is not int or tier < 0 or parsed.scheme not in ("http", "https", "udp")
                    or parsed.hostname not in hosts or parsed.username is not None or parsed.fragment
                    or parsed.port == 0 or "\\" in url or any(c.isspace() or ord(c) < 32 for c in url)):
                return None
        active, = [r for r in stats if r["is_backup"] is False]
        signature = hashlib.sha256(json.dumps(entries).encode()).hexdigest()
        if active["has_announced"] is False:
            # This eligible torrent has no completion yet. Never dispatch on it.
            return Observation(key, signature, 0, False, "", False, 0, 0, 0)
        if active["has_announced"] is not True:
            return None
        at, started, state, due = (active[k] for k in (
            "last_announce_time", "last_announce_start_time", "announce_state", "next_announce_time"))
        ok, timeout = active["last_announce_succeeded"], active["last_announce_timed_out"]
        if (not all(type(v) is int and v >= 0 for v in (at, started, state, due))
                or not at or type(ok) is not bool or type(timeout) is not bool or (ok and timeout)):
            return None
        message = active["last_announce_result"]
        if not isinstance(message, str):
            return None
        result = hashlib.sha256(json.dumps([ok, timeout, message]).encode()).hexdigest()
        # Detect tracker edits and contradictory same-second results without storing private text.
        return Observation(key, signature, at, ok, result, timeout, started, state, due)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


class Recovery:
    def __init__(self, database, rpc, read_contact, policy, clock=time.time):
        self.db = sqlite3.connect(database)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS authorization (
                id INTEGER PRIMARY KEY CHECK(id=1), accepted INTEGER, ip TEXT,
                event REAL, scan INTEGER, contact REAL, daemon TEXT);
            INSERT OR IGNORE INTO authorization VALUES (1, 0, '', 0, 0, 0, '');
            CREATE TABLE IF NOT EXISTS torrent (
                hash TEXT PRIMARY KEY, layout TEXT, at INTEGER, result TEXT,
                phase TEXT, attempted INTEGER, retry REAL, tries INTEGER);
        """)
        if self.db.execute("PRAGMA user_version").fetchone()[0] == 0:
            with self.db:
                self.db.executemany("UPDATE torrent SET phase=? WHERE phase=?", LEGACY_PHASES)
                self.db.execute("PRAGMA user_version=1")
        self.rpc, self.read_contact, self.policy, self.clock = rpc, read_contact, policy, clock
        self.started = clock()
        self.reconcile_gap = True

    def auth(self):
        return self.db.execute("SELECT * FROM authorization").fetchone()

    def reject(self, contact):
        with self.db:
            self.db.execute("UPDATE authorization SET accepted=0, contact=MAX(contact,?) "
                            "WHERE accepted=1 OR contact<?", (contact.at, contact.at))
            self.db.execute("UPDATE torrent SET phase=? WHERE phase=?", (NATIVE, PENDING))

    def poll(self):
        v = self.read_contact()
        previous = self.auth()
        if v.at <= self.started and self.reconcile_gap:
            return "Waiting for a contact made after coordinator startup."
        if not v.accepted or v.at < previous["contact"]:
            self.reject(v)
            return "Recovery waits for accepted authorization."
        if not previous["accepted"] or previous["ip"] != v.ip:
            with self.db:
                self.db.execute("UPDATE authorization SET accepted=1, ip=?, event=?, scan=1", (v.ip, v.at))
        with self.db:
            self.db.execute("UPDATE authorization SET contact=? WHERE contact!=?", (v.at, v.at))
        hosts, exclusive = tracker_policy(self.policy)
        generation = self.rpc.generation
        rows = self.rpc.torrents()
        if self.rpc.generation != generation:
            raise OSError("Daemon changed during inventory")
        if not isinstance(rows, list):
            raise ValueError("Invalid torrent list")
        event = self.auth()
        new_daemon = bool(event["daemon"] and event["daemon"] != generation)
        seen = set()
        with self.db:
            for row in rows:
                obs = observe(row, hosts)
                if obs:
                    seen.add(obs.key)
                    self.record(obs, event, new_daemon)
            for key, in self.db.execute("SELECT hash FROM torrent").fetchall():
                if key not in seen:
                    self.db.execute("DELETE FROM torrent WHERE hash=?", (key,))
            if event["scan"] or event["daemon"] != generation:
                self.db.execute("UPDATE authorization SET scan=0, daemon=?", (generation,))
        self.reconcile_gap = False
        if not exclusive or UNCERTAIN_WRITER.exists() or not self.rpc.exclusive():
            return "Native retries only. Verify exclusive RPC access before enabling recovery."
        pending = self.db.execute("SELECT hash FROM torrent WHERE phase=? AND retry<=? ORDER BY retry, hash LIMIT 32",
                                  (PENDING, self.clock())).fetchall()
        for key, in pending:
            self.dispatch(key, v, event["event"])
            if not self.auth()["accepted"]:
                return "Recovery waits for accepted authorization."
        return "Monitoring the subsequent tracker result."

    def unordered(self, prior, obs):
        # Keep the last ordered result intact. Even a return to the original
        # value in this second cannot settle contradictory observations.
        if obs.at > prior["at"] or (obs.at == prior["at"] and obs.result == prior["result"]
                                     and prior["phase"] != AMBIGUOUS):
            return False
        if prior["phase"] != AMBIGUOUS:
            self.db.execute("UPDATE torrent SET phase=? WHERE hash=?", (AMBIGUOUS, obs.key))
        return True

    def record(self, obs, event, new_daemon):
        prior = self.db.execute("SELECT * FROM torrent WHERE hash=?", (obs.key,)).fetchone()
        same = prior and prior["layout"] == obs.layout
        if not obs.at and (not same or not prior["result"]):
            # For an empty result, at is the last inventory watermark. A first
            # completion must be strictly later. Never overwrite a lost result
            # with this baseline, since it could allow a replay after restart.
            self.db.execute("INSERT OR REPLACE INTO torrent VALUES (?,?,?,?,?,?,?,?)",
                            (obs.key, obs.layout, int(self.clock()), "", NATIVE, 0, 0, 0))
            return
        if same and self.unordered(prior, obs):
            return
        ordered = same and not new_daemon
        newer = ordered and obs.at > prior["at"]
        attempted = prior["attempted"] if prior and prior["layout"] == obs.layout else 0
        phase = prior["phase"] if ordered else NATIVE
        retry = prior["retry"] if ordered else 0
        tries = prior["tries"] if ordered else 0
        # Never replay an issued request, even if its reply was lost. A subsequent
        # completion resolves it; a failure stays visible and follows native retries.
        resolved_issue = phase == ISSUED and newer
        # Transmission reports whole seconds. A strictly later completion
        # than the one sampled just before this event's dispatch establishes
        # order even within Mousehole's fractional authorization second.
        since = event["event"]
        if resolved_issue and not event["scan"] and prior["attempted"] == prior["at"]:
            since = int(since)
        if newer and obs.at >= since:
            if obs.succeeded_after(since):
                phase = SUCCEEDED
            elif not obs.ok:
                phase = FAILED
            else:
                phase = NATIVE
        gap_failure = self.reconcile_gap and newer and not obs.ok and not resolved_issue
        if event["scan"] or gap_failure:
            phase = NATIVE
            retry, tries = 0, 0
            if (not new_daemon and (prior is None or ordered)
                    and obs.can_advance(self.clock()) and obs.at > attempted and not resolved_issue):
                phase = PENDING
            elif obs.succeeded_after(event["event"]):
                phase = SUCCEEDED
        if phase == PENDING and (obs.at > self.clock() or self.clock() - obs.at >= WORK_LIFETIME
                                 or not obs.can_advance(self.clock())):
            phase = NATIVE
        values = (obs.key, obs.layout, obs.at, obs.result, phase, attempted, retry, tries)
        if prior is None or tuple(prior) != values:
            self.db.execute("INSERT OR REPLACE INTO torrent VALUES (?,?,?,?,?,?,?,?)", values)

    def dispatch(self, key, expected, event):
        # Mousehole may block while Transmission finishes a scheduled retry.
        # Sample authorization first, then hold the writer guard for the final
        # torrent read and dispatch only.
        current = self.read_contact()
        if not current.accepted or current.at < expected.at:
            self.reject(current)
            return
        if current.ip != expected.ip or current.at != expected.at:
            return
        with self.rpc.guarded():
            hosts, exclusive = tracker_policy(self.policy)
            if not exclusive or not self.rpc.exclusive() or UNCERTAIN_WRITER.exists():
                return
            rows = self.rpc.torrents(key)
            obs = observe(rows[0], hosts) if len(rows) == 1 else None
            prior = self.db.execute("SELECT * FROM torrent WHERE hash=?", (key,)).fetchone()
            if obs and obs.key == key and obs.layout == prior["layout"]:
                with self.db:
                    if self.unordered(prior, obs):
                        return
            now = self.clock()
            if (not obs or obs.key != key or obs.layout != prior["layout"] or obs.at != prior["at"]
                    or obs.result != prior["result"] or not obs.can_advance(now) or self.rpc.generation != self.auth()["daemon"]
                    or prior["tries"] >= 8 or now - max(event, obs.at) >= WORK_LIFETIME):
                with self.db:
                    self.db.execute("UPDATE torrent SET phase=? WHERE hash=?", (NATIVE, key))
                return
            # Write ahead of the side effect. A crash or uncertain reply means observe only.
            with self.db:
                self.db.execute("UPDATE torrent SET phase=?,attempted=?,tries=tries+1 WHERE hash=?",
                                (ISSUED, obs.at, key))
            # Committing the write-ahead record can itself cross the deadline.
            if obs.due <= self.clock():
                with self.db:
                    self.db.execute("UPDATE torrent SET phase=?, attempted=? WHERE hash=?",
                                    (NATIVE, prior["attempted"], key))
                return
            try:
                self.rpc.call("torrent_reannounce", {"ids": [key]})
            except NotSent:
                deferred = True
            else:
                after = self.rpc.torrents(key)
                checked = observe(after[0], hosts) if len(after) == 1 else None
                deferred = checked == obs and obs.due > self.clock() and self.rpc.generation == self.auth()["daemon"]
            # In 4.1.4 an admitted manual event immediately sets announceAt to 'now'.
            # Only an acknowledged no-op with the identical future schedule proves deferral.
            if deferred:
                with self.db:
                    retry = self.clock() + min(300, 30 * 2 ** prior["tries"])
                    self.db.execute("UPDATE torrent SET phase=?, retry=?, attempted=? WHERE hash=?",
                                    (PENDING, retry, prior["attempted"], key))

    def latest_result(self):
        return self.db.execute(
            "SELECT hash, at, phase FROM torrent WHERE phase IN (?,?) ORDER BY at DESC LIMIT 1",
            (SUCCEEDED, FAILED)).fetchone()

    def summary(self):
        return dict(self.db.execute("SELECT phase, COUNT(*) FROM torrent GROUP BY phase"))
