"""SQLite: perfis, regras (comuns e por perfil), canais bloqueados, tempo de tela, ajustes e eventos."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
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
-- tempo de tela por criança e dia da semana (0 = segunda … 6 = domingo); sem linha = padrão
CREATE TABLE IF NOT EXISTS screen_rules (
    profile_id    INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    weekday       INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
    start         TEXT NOT NULL,           -- HH:MM
    end           TEXT NOT NULL,           -- HH:MM (24:00 = fim do dia)
    limit_minutes INTEGER,                 -- NULL = sem limite diário
    PRIMARY KEY (profile_id, weekday)
);
-- uso por dia (data local do servidor) + minutos extras dados pelos pais
CREATE TABLE IF NOT EXISTS usage (
    profile_id    INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    day           TEXT NOT NULL,           -- AAAA-MM-DD
    seconds       INTEGER NOT NULL DEFAULT 0,
    bonus_minutes INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (profile_id, day)
);
-- vídeos assistidos nos perfis de criança (para o histórico no Telegram)
CREATE TABLE IF NOT EXISTS watch_history (
    id         INTEGER PRIMARY KEY,
    ts         TEXT NOT NULL,          -- UTC ISO
    local_ts   TEXT NOT NULL,          -- horário local AAAA-MM-DD HH:MM
    profile_id INTEGER REFERENCES profiles(id) ON DELETE CASCADE,
    video_id   TEXT NOT NULL,
    title      TEXT,
    channel    TEXT,
    channel_id TEXT
);
-- vídeos bloqueados pelos pais (pelo id, independente das palavras)
CREATE TABLE IF NOT EXISTS blocked_videos (
    id         INTEGER PRIMARY KEY,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE CASCADE,
    video_id   TEXT NOT NULL,
    title      TEXT,
    UNIQUE (profile_id, video_id)
);
"""

MIGRATIONS = [
    "ALTER TABLE usage ADD COLUMN blocked INTEGER NOT NULL DEFAULT 0",  # tempo bloqueado no dia pelos pais
]

WEEKDAYS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
DEFAULT_WINDOW = ("06:00", "24:00")

DEFAULT_SETTINGS = {
    "redirect_video_id": "LGoWms_eOJE",
    "inactivity_minutes": "30",
    "version": "1",
    "timezone": "America/Sao_Paulo",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


ARROWS = {
    "cima": "U", "↑": "U", "baixo": "D", "↓": "D",
    "esquerda": "L", "esq": "L", "←": "L", "direita": "R", "dir": "R", "→": "R",
}


def normalize_sequence(text: str) -> str:
    """'direita baixo…' ou '→↓←↑' → 'RDLU…' (U/D/L/R = cima/baixo/esquerda/direita)."""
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


def parse_hhmm(text: str) -> int:
    """'06:30' → minutos desde 00:00 (aceita 24:00)."""
    text = text.strip()
    parts = text.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise ValueError(f"horário inválido: {text!r} (use HH:MM)")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m):
        raise ValueError(f"horário inválido: {text!r}")
    return h * 60 + m


def fmt_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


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
        for sql in MIGRATIONS:
            try:
                with self.conn:
                    self.conn.execute(sql)
            except sqlite3.OperationalError:
                pass  # já aplicada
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

    # --- tempo de tela -----------------------------------------------------
    def local_now(self) -> datetime:
        try:
            from zoneinfo import ZoneInfo
            return datetime.now(ZoneInfo(self.setting("timezone") or "America/Sao_Paulo"))
        except Exception:  # sem tzdata: horário de Brasília fixo
            return datetime.now(timezone(timedelta(hours=-3)))

    def screen_rule(self, profile_id: int, weekday: int) -> dict:
        row = self.conn.execute(
            "SELECT * FROM screen_rules WHERE profile_id = ? AND weekday = ?", (profile_id, weekday)
        ).fetchone()
        if not row:
            return {"start": DEFAULT_WINDOW[0], "end": DEFAULT_WINDOW[1], "limit": None}
        return {"start": row["start"], "end": row["end"], "limit": row["limit_minutes"]}

    def set_screen_rule(self, profile_id: int, weekday: int, start: str, end: str, limit: int | None) -> None:
        s_min, e_min = parse_hhmm(start), parse_hhmm(end)
        if e_min <= s_min:
            raise ValueError(f"{WEEKDAYS[weekday]}: o fim ({end}) precisa ser depois do início ({start})")
        if limit is not None and not 0 <= limit <= 24 * 60:
            raise ValueError(f"{WEEKDAYS[weekday]}: limite entre 0 e 1440 minutos")
        with self.conn:
            self.conn.execute(
                "INSERT INTO screen_rules(profile_id, weekday, start, end, limit_minutes) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(profile_id, weekday) DO UPDATE SET start = excluded.start, end = excluded.end,"
                " limit_minutes = excluded.limit_minutes",
                (profile_id, weekday, fmt_hhmm(s_min), fmt_hhmm(e_min), limit),
            )
        self.bump()

    def _usage_row(self, profile_id: int, day: str) -> tuple[int, int]:
        row = self.conn.execute(
            "SELECT seconds, bonus_minutes, blocked FROM usage WHERE profile_id = ? AND day = ?", (profile_id, day)
        ).fetchone()
        return (row[0], row[1], row[2]) if row else (0, 0, 0)

    def add_usage(self, profile_id: int, seconds: int, at: datetime | None = None) -> None:
        seconds = max(0, min(int(seconds), 180))  # um aviso da TV cobre no máximo 3 min
        if not seconds:
            return
        day = (at or self.local_now()).date().isoformat()
        with self.conn:
            self.conn.execute(
                "INSERT INTO usage(profile_id, day, seconds) VALUES (?, ?, ?)"
                " ON CONFLICT(profile_id, day) DO UPDATE SET seconds = seconds + excluded.seconds",
                (profile_id, day, seconds),
            )

    def add_bonus(self, profile_id: int, minutes: int, at: datetime | None = None) -> None:
        day = (at or self.local_now()).date().isoformat()
        with self.conn:
            self.conn.execute(
                "INSERT INTO usage(profile_id, day, bonus_minutes) VALUES (?, ?, ?)"
                " ON CONFLICT(profile_id, day) DO UPDATE SET bonus_minutes = bonus_minutes + excluded.bonus_minutes,"
                " blocked = 0",
                (profile_id, day, int(minutes)),
            )

    def set_day_blocked(self, profile_id: int, blocked: bool, at: datetime | None = None) -> None:
        """Bloqueia (ou libera) o tempo de tela do dia inteiro, independente do limite."""
        day = (at or self.local_now()).date().isoformat()
        with self.conn:
            self.conn.execute(
                "INSERT INTO usage(profile_id, day, blocked) VALUES (?, ?, ?)"
                " ON CONFLICT(profile_id, day) DO UPDATE SET blocked = excluded.blocked",
                (profile_id, day, int(blocked)),
            )

    def usage_history(self, profile_id: int, days: int = 7, at: datetime | None = None) -> list[dict]:
        """Uso dos últimos `days` dias (hoje primeiro), com zeros nos dias sem uso."""
        today = (at or self.local_now()).date()
        rows = {r["day"]: r for r in self.conn.execute(
            "SELECT day, seconds, bonus_minutes, blocked FROM usage WHERE profile_id = ? AND day >= ?",
            (profile_id, (today - timedelta(days=days - 1)).isoformat()),
        )}
        out = []
        for i in range(days):
            d = today - timedelta(days=i)
            r = rows.get(d.isoformat())
            out.append({
                "day": d.isoformat(), "weekday": d.weekday(),
                "minutes": (r["seconds"] // 60) if r else 0,
                "bonus": r["bonus_minutes"] if r else 0,
                "blocked": bool(r["blocked"]) if r else False,
            })
        return out

    # --- histórico e vídeos bloqueados --------------------------------------
    def add_watch(self, profile_id: int, video_id: str, title: str | None = None,
                  channel: str | None = None, channel_id: str | None = None) -> int | None:
        """Registra um vídeo assistido; ignora repetição do mesmo vídeo no mesmo perfil em 30 min."""
        recent = self.conn.execute(
            "SELECT id FROM watch_history WHERE profile_id = ? AND video_id = ? AND ts >= ?",
            (profile_id, video_id, (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat(timespec="seconds")),
        ).fetchone()
        if recent:
            return None
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO watch_history(ts, local_ts, profile_id, video_id, title, channel, channel_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (now(), self.local_now().strftime("%Y-%m-%d %H:%M"), profile_id, video_id, title, channel, channel_id),
            )
            # guarda só os últimos 2000 registros
            self.conn.execute("DELETE FROM watch_history WHERE id <= (SELECT MAX(id) - 2000 FROM watch_history)")
        return cur.lastrowid

    def watch_history(self, profile_id: int | None = None, limit: int = 10) -> list[sqlite3.Row]:
        sql = ("SELECT w.*, p.name AS profile FROM watch_history w LEFT JOIN profiles p ON p.id = w.profile_id"
               + (" WHERE w.profile_id = ?" if profile_id else "") + " ORDER BY w.id DESC LIMIT ?")
        return list(self.conn.execute(sql, (profile_id, limit) if profile_id else (limit,)))

    def watch(self, watch_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM watch_history WHERE id = ?", (watch_id,)).fetchone()

    def block_video(self, video_id: str, title: str | None = None, profile_id: int | None = None) -> None:
        with self.conn:
            exists = self.conn.execute(
                "SELECT 1 FROM blocked_videos WHERE video_id = ? AND profile_id IS ?", (video_id, profile_id)
            ).fetchone()
            if not exists:
                self.conn.execute(
                    "INSERT INTO blocked_videos(profile_id, video_id, title) VALUES (?, ?, ?)", (profile_id, video_id, title)
                )
            # bloquear tira o vídeo dos liberados (senão a liberação venceria)
            self.conn.execute("DELETE FROM allowed_videos WHERE video_id = ?", (video_id,))
        self.bump()

    def unblock_video(self, video_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM blocked_videos WHERE video_id = ?", (video_id,))
        if cur.rowcount:
            self.bump()
        return cur.rowcount > 0

    def remove_blocked(self, row_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM blocked_videos WHERE id = ?", (row_id,))
        self.bump()

    def blocked_videos(self, profile_id: int | None = None) -> list[sqlite3.Row]:
        return list(self.conn.execute(
            "SELECT * FROM blocked_videos WHERE profile_id IS ? ORDER BY id DESC", (profile_id,)
        ))

    def reset_usage(self, profile_id: int, at: datetime | None = None) -> None:
        day = (at or self.local_now()).date().isoformat()
        with self.conn:
            self.conn.execute("DELETE FROM usage WHERE profile_id = ? AND day = ?", (profile_id, day))

    def screen_status(self, profile_id: int, at: datetime | None = None) -> dict:
        """Situação de agora para um perfil de criança: pode assistir? quanto falta?"""
        at = at or self.local_now()
        rule = self.screen_rule(profile_id, at.weekday())
        seconds, bonus, blocked = self._usage_row(profile_id, at.date().isoformat())
        used = seconds // 60
        minute = at.hour * 60 + at.minute
        s_min, e_min = parse_hhmm(rule["start"]), parse_hhmm(rule["end"])
        limit = None if rule["limit"] is None else rule["limit"] + bonus
        to_window_end = e_min - minute
        remaining = to_window_end if limit is None else min(to_window_end, limit - used)
        status = {
            "allowed": True, "reason": None, "usedMinutes": used, "limitMinutes": limit,
            "remainingMinutes": max(0, remaining), "window": f"{rule['start']}–{rule['end']}",
        }
        if blocked:
            status.update(allowed=False, reason="Tempo bloqueado hoje", remainingMinutes=0)
        elif not s_min <= minute < e_min:
            status.update(allowed=False, reason="Fora do horário", remainingMinutes=0)
        elif limit is not None and used >= limit:
            status.update(allowed=False, reason="Tempo de hoje esgotado", remainingMinutes=0)
        return status

    # --- configuração para a TV --------------------------------------------
    def tv_config(self) -> dict:
        common_rules = [{"pattern": r["pattern"], "regex": bool(r["is_regex"])} for r in self.rules(None)]
        common_channels = [c["value"] for c in self.channels(None)]
        common_allowed = [a["video_id"] for a in self.allowed_videos(None)]
        common_blocked = [b["video_id"] for b in self.blocked_videos(None)]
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
                "blockedVideos": common_blocked + [b["video_id"] for b in self.blocked_videos(p["id"])],
                "screen": self.screen_status(p["id"]),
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
