"""Bot do Telegram: avisos de bloqueio com botões e comandos de gestão.

Só obedece ao chat configurado (TELEGRAM_CHAT_ID). A lógica fica em funções puras
(handle_command, handle_callback) para ser testada sem rede.
"""

from __future__ import annotations

import logging
import re
import threading
import time

import httpx

from .db import Database

log = logging.getLogger(__name__)

HELP = """Comandos do KidsTube:
/palavra feio — bloqueia na lista comum
/palavra @Nome feio — só para um filho
/regex \\bmat(ar|ou)\\b — regra em regex (comum ou @perfil)
/remover feio — remove a palavra (comum ou @perfil)
/canal Nome do Canal — bloqueia o canal (comum ou @perfil)
/liberarcanal Nome do Canal — desbloqueia o canal
/liberar <link ou id do vídeo> — libera um vídeo mesmo que case com regra
/lista — mostra a lista comum (ou /lista @Nome)
/bloqueios — últimos bloqueios
/tempo — tempo de tela de hoje de cada filho
/mais @Nome 30 — dá 30 minutos extras hoje"""

VIDEO_ID_RE = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)?([A-Za-z0-9_-]{11})(?:[?&#].*)?$")


def video_id_from(text: str) -> str | None:
    m = VIDEO_ID_RE.search(text.strip())
    return m.group(1) if m else None


def _split_profile(db: Database, args: str) -> tuple[int | None, str, str | None]:
    """'@Nome feio' → (id do perfil, 'feio', None); erro como 3º item."""
    args = args.strip()
    if args.startswith("@"):
        name, _, rest = args[1:].partition(" ")
        prof = db.profile_by_name(name)
        if not prof or prof["kind"] != "child":
            return None, "", f"perfil de criança não encontrado: {name}"
        return prof["id"], rest.strip(), None
    return None, args, None


def _where(db: Database, profile_id: int | None) -> str:
    return f"extras de {db.profile(profile_id)['name']}" if profile_id else "lista comum"


def handle_command(db: Database, text: str) -> str:
    cmd, _, args = text.strip().partition(" ")
    cmd = cmd.split("@")[0].lower()  # /palavra@nome_do_bot
    if cmd in ("/start", "/ajuda", "/help"):
        return HELP

    if cmd in ("/palavra", "/regex", "/remover", "/canal", "/liberarcanal"):
        pid, value, err = _split_profile(db, args)
        if err:
            return err
        if not value:
            return "faltou o texto. Veja /ajuda"
        if cmd == "/palavra":
            db.add_rule(value, False, pid)
            return f"✅ bloqueada na {_where(db, pid)}: {value}"
        if cmd == "/regex":
            try:
                re.compile(value)
            except re.error as exc:
                return f"regex inválida: {exc}"
            db.add_rule(value, True, pid)
            return f"✅ regex na {_where(db, pid)}: {value}"
        if cmd == "/remover":
            return (f"🗑 removida da {_where(db, pid)}: {value}" if db.remove_rule_pattern(value, pid)
                    else f"não achei “{value}” na {_where(db, pid)}")
        if cmd == "/canal":
            db.add_channel(value, pid)
            return f"✅ canal bloqueado na {_where(db, pid)}: {value}"
        return (f"🔓 canal liberado na {_where(db, pid)}: {value}" if db.remove_channel_value(value, pid)
                else f"não achei o canal “{value}” na {_where(db, pid)}")

    if cmd == "/liberar":
        vid = video_id_from(args)
        if not vid:
            return "mande o link ou o id do vídeo: /liberar https://youtu.be/xxxxxxxxxxx"
        db.allow_video(vid)
        return f"🔓 vídeo liberado para todos: https://youtu.be/{vid}"

    if cmd == "/lista":
        pid, _, err = _split_profile(db, args)
        if err:
            return err
        rules = [r["pattern"] for r in db.rules(pid)]
        chans = [c["value"] for c in db.channels(pid)]
        return (f"{_where(db, pid).capitalize()}: {len(rules)} regras\n" + "\n".join(f"• {r}" for r in rules[:80])
                + (f"\n… e mais {len(rules) - 80}" if len(rules) > 80 else "")
                + (f"\n\nCanais: " + ", ".join(chans) if chans else ""))

    if cmd == "/bloqueios":
        evs = db.events(10)
        if not evs:
            return "nenhum bloqueio registrado"
        return "\n".join(f"{e['ts'][5:16].replace('T', ' ')} · {e['profile'] or '?'} · {e['title'] or e['video_id']} ({e['reason']})" for e in evs)

    if cmd == "/tempo":
        lines = []
        for p in db.profiles():
            if p["kind"] != "child":
                continue
            st = db.screen_status(p["id"])
            limit = "sem limite" if st["limitMinutes"] is None else f"{st['limitMinutes']} min"
            state = f"faltam {st['remainingMinutes']} min" if st["allowed"] else st["reason"]
            lines.append(f"{p['name']}: usou {st['usedMinutes']} min de {limit} · {st['window']} · {state}")
        return "\n".join(lines) or "nenhum perfil de criança"

    if cmd == "/mais":
        pid, value, err = _split_profile(db, args)
        if err:
            return err
        if not pid or not value.isdigit() or not 1 <= int(value) <= 600:
            return "use: /mais @Nome 30"
        db.add_bonus(pid, int(value))
        st = db.screen_status(pid)
        return f"⏱ +{value} min hoje para {db.profile(pid)['name']} (faltam {st['remainingMinutes']} min)"

    return "comando desconhecido. Veja /ajuda"


def handle_callback(db: Database, data: str) -> str:
    action, _, raw_id = data.partition(":")
    ev = db.event(int(raw_id)) if raw_id.isdigit() else None
    if not ev:
        return "evento não encontrado"
    if action == "lib":
        if not ev["video_id"]:
            return "esse evento não tem vídeo"
        db.allow_video(ev["video_id"], ev["title"])
        return f"🔓 liberado: {ev['title'] or ev['video_id']}"
    if action == "can":
        if not ev["channel"]:
            return "esse evento não tem canal"
        db.add_channel(ev["channel"])
        return f"✅ canal bloqueado na lista comum: {ev['channel']}"
    return "ação desconhecida"


def alert_text(event: dict) -> str:
    lines = [
        "🚫 KidsTube bloqueou um vídeo",
        f"Perfil: {event.get('profile') or '?'}",
        f"Vídeo: {event.get('title') or '?'}",
        f"Canal: {event.get('channel') or '?'}",
        f"Motivo: {(event.get('reason') or '?')} {(event.get('evidence') or '')}".strip(),
    ]
    if event.get("video_id"):
        lines.append(f"https://youtu.be/{event['video_id']}")
    return "\n".join(lines)


class TelegramBot:
    def __init__(self, db: Database, token: str, chat_id: str):
        self.db, self.token, self.chat_id = db, token, str(chat_id)
        self.api = f"https://api.telegram.org/bot{token}"
        self.enabled = bool(token and chat_id)

    def _post(self, method: str, **data) -> dict:
        r = httpx.post(f"{self.api}/{method}", json={k: v for k, v in data.items() if v is not None}, timeout=40)
        return r.json()

    def notify(self, event: dict) -> None:
        if not self.enabled or event.get("place") != "player":
            return  # cards escondidos na busca não geram aviso; só a tentativa de assistir
        buttons = []
        if event.get("video_id"):
            buttons.append({"text": "🔓 Liberar vídeo", "callback_data": f"lib:{event['id']}"})
        if event.get("channel"):
            buttons.append({"text": "⛔ Bloquear canal", "callback_data": f"can:{event['id']}"})
        try:
            self._post("sendMessage", chat_id=self.chat_id, text=alert_text(event),
                       disable_web_page_preview=True,
                       reply_markup={"inline_keyboard": [buttons]} if buttons else None)
        except Exception:
            log.exception("falha ao avisar no Telegram")

    def poll_forever(self) -> None:
        offset = None
        while True:
            try:
                res = self._post("getUpdates", timeout=30, offset=offset,
                                 allowed_updates=["message", "callback_query"])
                for upd in res.get("result", []):
                    offset = upd["update_id"] + 1
                    self._handle(upd)
            except Exception:
                log.exception("falha no polling do Telegram")
                time.sleep(15)

    def _handle(self, upd: dict) -> None:
        if "callback_query" in upd:
            q = upd["callback_query"]
            if str(q.get("message", {}).get("chat", {}).get("id")) != self.chat_id:
                return
            reply = handle_callback(self.db, q.get("data", ""))
            self._post("answerCallbackQuery", callback_query_id=q["id"], text=reply[:190])
            self._post("sendMessage", chat_id=self.chat_id, text=reply)
            return
        msg = upd.get("message") or {}
        if str(msg.get("chat", {}).get("id")) != self.chat_id:
            log.warning("mensagem ignorada de outro chat")
            return
        text = msg.get("text") or ""
        if text.startswith("/"):
            self._post("sendMessage", chat_id=self.chat_id, text=handle_command(self.db, text)[:4000])

    def start(self) -> None:
        if self.enabled:
            threading.Thread(target=self.poll_forever, name="telegram", daemon=True).start()
