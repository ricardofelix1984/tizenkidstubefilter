"""SQLite: perfis, regras (comuns e por perfil), canais bloqueados, ajustes e eventos."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE,
    kind  TEXT NOT NULL CHECK (kind IN ('child', 'adult')),
    sort  INTEGER NOT NULL DEFAULT 0
);
-- profile_id NULL = lista comum (vale para todos os perfis de criança)
CREATE TABLE IF NOT EXISTS rules (
    id         INTEGER PRIMARY KEY,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE CASCADE,
    pattern    TEXT NOT NULL,
    is_regex   INTEGER NOT NULL DEFAULT 0,
    UNIQUE (profile_id, pattern)
);
CREATE TABLE IF NOT EXISTS channels (
    id         INTEGER PRIMARY KEY,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE CASCADE,
    value      TEXT NOT NULL,   -- nome do canal ou id (UC...)
    UNIQUE (profile_id, value)
);
-- vídeos liberados pelos pais: passam mesmo casando com uma regra
CREATE TABLE IF NOT EXISTS allowed_videos (
    id         INTEGER PRIMARY KEY,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE CASCADE,
    video_id   TEXT NOT NULL,
    title      TEXT,
    UNIQUE (profile_id, video_id)
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY,
    ts       TEXT NOT NULL,
    profile  TEXT,
    video_id TEXT,
    title    TEXT,
    channel  TEXT,
    reason   TEXT,
    evidence TEXT,
    place    TEXT
);
"""

DEFAULT_SETTINGS = {
    "redirect_video_id": "LGoWms_eOJE",
    "inactivity_minutes": "30",
    "version": "1",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


ARROWS = {
    "cima": "U", "↑": "U", "baixo": "D", "↓": "D",
    "esquerda": "L", "esq": "L", "←": "L", "direita": "R", "dir": "R", "→": "R",
}


def normalize_sequence(text: str) -> str:
    """'cima cima baixo…' ou '↑↑↓↓←→' → 'UUDD…' (U/D/L/R = cima/baixo/esquerda/direita)."""
    raw = text.strip().lower()
    for arrow in "↑↓←→":
        raw = raw.replace(arrow, f" {arrow} ")
    tokens = [t for t in raw.replace(",", " ").split() if t]
    out = []
    for t in tokens:
        if t not in ARROWS:
            raise ValueError(f"direção desconhecida: {t} (use cima, baixo, esquerda, direita ou ↑↓←→)")
        out.append(ARROWS[t])
    if not 4 <= len(out) <= 12:
        raise ValueError("a sequência deve ter de 4 a 12 setas")
    return "".join(out)


def hash_pin(pin: str, salt: str) -> str:
    """sha256(salt + pin) em hex: a TV confere com o mesmo cálculo (tiny-sha256)."""
    return hashlib.sha256((salt + pin).encode()).hexdigest()


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        with self.conn:
            for k, v in DEFAULT_SETTINGS.items():
                self.conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))

    # --- ajustes -----------------------------------------------------------
    def setting(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
        if key != "version":
            self.bump()

    def bump(self) -> None:
        """Toda mudança incrementa a versão: a TV usa isso para saber que deve recarregar."""
        with self.conn:
            self.conn.execute("UPDATE settings SET value = CAST(value AS INTEGER) + 1 WHERE key = 'version'")

    def set_pin(self, sequence: str) -> None:
        """PIN do Adulto = sequência de setas do controle, guardada só como hash."""
        seq = normalize_sequence(sequence)
        salt = secrets.token_hex(8)
        self.set_setting("pin_salt", salt)
        self.set_setting("pin_hash", hash_pin(seq, salt))

    def check_pin(self, sequence: str) -> bool:
        salt, digest = self.setting("pin_salt"), self.setting("pin_hash")
        try:
            seq = normalize_sequence(sequence)
        except ValueError:
            return False
        return bool(salt and digest) and secrets.compare_digest(hash_pin(seq, salt), digest)

    # --- perfis ------------------------------------------------------------
    def add_profile(self, name: str, kind: str) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO profiles(name, kind, sort) VALUES (?, ?, (SELECT COALESCE(MAX(sort), 0) + 1 FROM profiles))"
                " ON CONFLICT(name) DO UPDATE SET kind = excluded.kind",
                (name, kind),
            )
        self.bump()
        return self.conn.execute("SELECT id FROM profiles WHERE name = ?", (name,)).fetchone()[0]

    def profiles(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM profiles ORDER BY sort, id"))

    def profile(self, profile_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()

    # --- regras e canais ---------------------------------------------------
    def add_rule(self, pattern: str, is_regex: bool = False, profile_id: int | None = None) -> None:
        pattern = pattern.strip()
        if not pattern:
            return
        with self.conn:
            exists = self.conn.execute(
                "SELECT 1 FROM rules WHERE pattern = ? AND profile_id IS ?", (pattern, profile_id)
            ).fetchone()
            if not exists:
                self.conn.execute(
                    "INSERT INTO rules(profile_id, pattern, is_regex) VALUES (?, ?, ?)",
                    (profile_id, pattern, int(is_regex)),
                )
        self.bump()

    def remove_rule(self, rule_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
        self.bump()

    def rules(self, profile_id: int | None) -> list[sqlite3.Row]:
        return list(self.conn.execute(
            "SELECT * FROM rules WHERE profile_id IS ? ORDER BY pattern", (profile_id,)
        ))

    def add_channel(self, value: str, profile_id: int | None = None) -> None:
        value = value.strip()
        if not value:
            return
        with self.conn:
            exists = self.conn.execute(
                "SELECT 1 FROM channels WHERE value = ? AND profile_id IS ?", (value, profile_id)
            ).fetchone()
            if not exists:
                self.conn.execute("INSERT INTO channels(profile_id, value) VALUES (?, ?)", (profile_id, value))
        self.bump()

    def remove_channel(self, channel_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))
        self.bump()

    def channels(self, profile_id: int | None) -> list[sqlite3.Row]:
        return list(self.conn.execute(
            "SELECT * FROM channels WHERE profile_id IS ? ORDER BY value", (profile_id,)
        ))

    def profile_by_name(self, name: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM profiles WHERE lower(name) = lower(?)", (name.strip(),)).fetchone()

    def remove_rule_pattern(self, pattern: str, profile_id: int | None = None) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM rules WHERE pattern = ? AND profile_id IS ?", (pattern.strip(), profile_id))
        if cur.rowcount:
            self.bump()
        return cur.rowcount > 0

    def remove_channel_value(self, value: str, profile_id: int | None = None) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM channels WHERE lower(value) = lower(?) AND profile_id IS ?", (value.strip(), profile_id))
        if cur.rowcount:
            self.bump()
        return cur.rowcount > 0

    # --- vídeos liberados --------------------------------------------------
    def allow_video(self, video_id: str, title: str | None = None, profile_id: int | None = None) -> None:
        with self.conn:
            exists = self.conn.execute(
                "SELECT 1 FROM allowed_videos WHERE video_id = ? AND profile_id IS ?", (video_id, profile_id)
            ).fetchone()
            if not exists:
                self.conn.execute(
                    "INSERT INTO allowed_videos(profile_id, video_id, title) VALUES (?, ?, ?)", (profile_id, video_id, title)
                )
        self.bump()

    def disallow_video(self, row_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM allowed_videos WHERE id = ?", (row_id,))
        self.bump()

    def allowed_videos(self, profile_id: int | None = None) -> list[sqlite3.Row]:
        return list(self.conn.execute(
            "SELECT * FROM allowed_videos WHERE profile_id IS ? ORDER BY id DESC", (profile_id,)
        ))

    def event(self, event_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()

    # --- eventos -----------------------------------------------------------
    def add_event(self, **fields: str | None) -> int:
        cols = ["profile", "video_id", "title", "channel", "reason", "evidence", "place"]
        values = [(fields.get(c) or None) for c in cols]
        with self.conn:
            cur = self.conn.execute(
                f"INSERT INTO events(ts, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
                [now(), *values],
            )
        return cur.lastrowid

    def events(self, limit: int = 200) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)))

    # --- configuração para a TV --------------------------------------------
    def tv_config(self) -> dict:
        common_rules = [{"pattern": r["pattern"], "regex": bool(r["is_regex"])} for r in self.rules(None)]
        common_channels = [c["value"] for c in self.channels(None)]
        common_allowed = [a["video_id"] for a in self.allowed_videos(None)]
        profiles = []
        for p in self.profiles():
            if p["kind"] == "adult":
                profiles.append({"id": p["id"], "name": p["name"], "kind": "adult"})
                continue
            profiles.append({
                "id": p["id"],
                "name": p["name"],
                "kind": "child",
                "rules": common_rules + [
                    {"pattern": r["pattern"], "regex": bool(r["is_regex"])} for r in self.rules(p["id"])
                ],
                "channels": common_channels + [c["value"] for c in self.channels(p["id"])],
                "allowedVideos": common_allowed + [a["video_id"] for a in self.allowed_videos(p["id"])],
            })
        return {
            "version": int(self.setting("version", "1")),
            "redirectVideoId": self.setting("redirect_video_id"),
            "inactivityMinutes": int(self.setting("inactivity_minutes", "30")),
            "adultPin": {"salt": self.setting("pin_salt"), "hash": self.setting("pin_hash")},
            "profiles": profiles,
        }


def parse_rules_file(text: str) -> list[tuple[str, bool]]:
    """Uma regra por linha; "re:" = regex; "#" = comentário."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        out.append((line[3:].strip(), True) if line.startswith("re:") else (line, False))
    return out
