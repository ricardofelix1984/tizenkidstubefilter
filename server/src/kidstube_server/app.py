"""API para a TV (/api/*, sem login, só leitura + eventos) e painel dos pais (com senha)."""

from __future__ import annotations

import logging
import secrets
from html import escape
from typing import Callable
from urllib.parse import quote

from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from .db import WEEKDAYS, Database

log = logging.getLogger(__name__)
Notifier = Callable[[dict], None]

STYLE = """
body{font-family:system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#222}
h1{font-size:1.4rem} h2{font-size:1.1rem;margin-top:2rem}
table{border-collapse:collapse;width:100%} td,th{border-bottom:1px solid #ddd;padding:.4rem;text-align:left;vertical-align:top}
form.inline{display:inline} input[type=text],input[type=password]{padding:.3rem;width:50%} input.short{width:5rem} button{padding:.3rem .7rem;cursor:pointer}
nav a{margin-right:1rem} .muted{color:#777;font-size:.9em} .err{color:#b00} .ok{color:#070}
code{background:#f3f3f3;padding:0 .2rem}
"""


def _page(title: str, body: str, msg: str = "", err: str = "") -> HTMLResponse:
    note = (f"<p class=ok>{escape(msg)}</p>" if msg else "") + (f"<p class=err>{escape(err)}</p>" if err else "")
    return HTMLResponse(
        "<!doctype html><html lang=pt-BR><head><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)} · KidsTube</title><style>{STYLE}</style></head><body>"
        "<nav><a href='/'>Perfis e ajustes</a><a href='/regras'>Lista comum</a><a href='/tempo'>Tempo de tela</a><a href='/historico'>Histórico</a><a href='/bloqueios'>Bloqueios</a></nav>"
        f"<h1>{escape(title)}</h1>{note}{body}</body></html>"
    )


def _back(path: str, **q: str) -> RedirectResponse:
    query = "&".join(f"{k}={quote(v)}" for k, v in q.items() if v)
    return RedirectResponse(path + (("&" if "?" in path else "?") + query if query else ""), status_code=303)


def create_app(db: Database, panel_password: str, notify: Notifier | None = None) -> FastAPI:
    app = FastAPI(title="KidsTube — servidor de regras")
    security = HTTPBasic(realm="KidsTube")
    notify = notify or (lambda event: None)

    def require_parent(credentials: HTTPBasicCredentials = Depends(security)) -> None:
        if not panel_password or not secrets.compare_digest(credentials.password.encode(), panel_password.encode()):
            raise HTTPException(401, "senha incorreta", headers={"WWW-Authenticate": 'Basic realm="KidsTube"'})

    # --- API da TV ----------------------------------------------------------
    @app.get("/api/health")
    def health():
        return {"ok": True, "version": int(db.setting("version", "1"))}

    @app.get("/api/config")
    def config():
        return JSONResponse(db.tv_config())

    @app.post("/api/events")
    async def event(request: Request, tasks: BackgroundTasks):
        data = await request.json()
        fields = {k: (str(data.get(k))[:1000] if data.get(k) is not None else None)
                  for k in ("profile", "video_id", "title", "channel", "reason", "evidence", "place")}
        event_id = db.add_event(**fields)
        tasks.add_task(notify, {**fields, "id": event_id})
        return {"ok": True, "id": event_id}

    @app.post("/api/usage")
    async def usage(request: Request):
        """A TV avisa a cada minuto de uso de um perfil de criança e recebe a situação atual."""
        data = await request.json()
        try:
            pid, seconds = int(data.get("profileId")), int(data.get("seconds") or 0)
        except (TypeError, ValueError):
            raise HTTPException(400, "profileId e seconds são obrigatórios")
        prof = db.profile(pid)
        if not prof or prof["kind"] != "child":
            raise HTTPException(404, "perfil de criança não encontrado")
        db.add_usage(pid, seconds)
        return db.screen_status(pid)

    @app.post("/api/watch")
    async def watch(request: Request):
        """A TV registra um vídeo aberto num perfil de criança (histórico)."""
        data = await request.json()
        try:
            pid = int(data.get("profileId"))
        except (TypeError, ValueError):
            raise HTTPException(400, "profileId é obrigatório")
        vid = str(data.get("videoId") or "")[:20]
        prof = db.profile(pid)
        if not prof or prof["kind"] != "child" or not vid:
            raise HTTPException(404, "perfil de criança ou vídeo inválido")
        clip = lambda k: (str(data.get(k))[:300] if data.get(k) else None)
        return {"ok": True, "id": db.add_watch(pid, vid, clip("title"), clip("channel"), clip("channelId"))}

    # --- painel -------------------------------------------------------------
    parent = [Depends(require_parent)]

    @app.get("/", response_class=HTMLResponse, dependencies=parent)
    def home(msg: str = "", err: str = ""):
        rows = "".join(
            f"<tr><td>{escape(p['name'])}</td><td>{'Adulto (PIN, sem filtro)' if p['kind'] == 'adult' else 'Criança'}</td>"
            f"<td>{'' if p['kind'] == 'adult' else f'''<a href='/regras?perfil={p['id']}'>extras de {escape(p['name'])}</a>'''}</td></tr>"
            for p in db.profiles()
        )
        has_pin = "definido" if db.setting("pin_hash") else "<span class=err>não definido</span>"
        rid = db.setting("redirect_video_id") or ""
        return _page("Perfis e ajustes", f"""
<table><tr><th>Perfil</th><th>Tipo</th><th></th></tr>{rows}</table>
<form method=post action='/perfis'><input type=text name=name placeholder='Nome do perfil' required>
<select name=kind><option value=child>Criança</option><option value=adult>Adulto</option></select> <button>Adicionar</button></form>
<h2>PIN do Adulto ({has_pin})</h2>
<p class=muted>Sequência de 4 a 12 setas do direcional do controle. Escreva as direções (cima, baixo, esquerda, direita) ou use ↑↓←→.</p>
<form method=post action='/pin'><input type=password name=pin placeholder='ex.: direita baixo esquerda cima' required autocomplete=off> <button>Salvar PIN</button></form>
<h2>Vídeo que toca no lugar de um proibido</h2>
<form method=post action='/ajustes'><input type=text name=redirect value='{escape(rid, quote=True)}'>
<p class=muted>Id ou link do YouTube. Atual: <a href='https://youtu.be/{escape(rid)}' target=_blank rel=noopener>youtu.be/{escape(rid)}</a></p>
<h2>Inatividade</h2>
<input type=text name=inactivity value='{escape(db.setting("inactivity_minutes") or "30", quote=True)}' style='width:5rem'> minutos sem uso até voltar à tela de perfis
<p><button>Salvar ajustes</button></p></form>
<p class=muted>Versão das regras: {escape(db.setting("version") or "1")} (a TV recarrega quando muda).</p>
""", msg, err)

    @app.post("/perfis", dependencies=parent)
    def add_profile(name: str = Form(...), kind: str = Form("child")):
        if kind not in ("child", "adult"):
            return _back("/", err="tipo inválido")
        db.add_profile(name.strip(), kind)
        return _back("/", msg="perfil salvo")

    @app.post("/pin", dependencies=parent)
    def set_pin(pin: str = Form(...)):
        try:
            db.set_pin(pin.strip())
        except ValueError as exc:
            return _back("/", err=str(exc))
        return _back("/", msg="PIN salvo")

    @app.post("/ajustes", dependencies=parent)
    def settings(redirect: str = Form(""), inactivity: str = Form("30")):
        vid = redirect.strip()
        for prefix in ("https://youtu.be/", "http://youtu.be/", "https://www.youtube.com/watch?v=", "https://youtube.com/watch?v="):
            if vid.startswith(prefix):
                vid = vid[len(prefix):]
        vid = vid.split("&")[0].split("?")[0]
        if len(vid) != 11:
            return _back("/", err="id de vídeo inválido (11 caracteres)")
        if not inactivity.isdigit() or not 1 <= int(inactivity) <= 600:
            return _back("/", err="inatividade entre 1 e 600 minutos")
        db.set_setting("redirect_video_id", vid)
        db.set_setting("inactivity_minutes", inactivity)
        return _back("/", msg="ajustes salvos")

    @app.get("/regras", response_class=HTMLResponse, dependencies=parent)
    def rules(perfil: int | None = None, msg: str = "", err: str = ""):
        prof = db.profile(perfil) if perfil else None
        if perfil and (not prof or prof["kind"] == "adult"):
            return _back("/", err="perfil inválido")
        pid = prof["id"] if prof else None
        q = f"?perfil={pid}" if pid else ""
        title = f"Extras de {prof['name']}" if prof else "Lista comum"
        hint = ("Valem só para este perfil, além da lista comum." if prof
                else "Valem para todos os perfis de criança. Comparação sem acentos e sem maiúsculas; a palavra precisa casar inteira.")
        rule_rows = "".join(
            f"<tr><td><code>{escape(r['pattern'])}</code></td><td>{'regex' if r['is_regex'] else 'palavra/frase'}</td>"
            f"<td><form class=inline method=post action='/regras/{r['id']}/remover{q}'><button>Remover</button></form></td></tr>"
            for r in db.rules(pid)
        )
        chan_rows = "".join(
            f"<tr><td>{escape(c['value'])}</td><td><form class=inline method=post action='/canais/{c['id']}/remover{q}'><button>Remover</button></form></td></tr>"
            for c in db.channels(pid)
        )
        allowed_rows = "".join(
            f"<tr><td><a href='https://youtu.be/{escape(a['video_id'])}' target=_blank rel=noopener>{escape(a['title'] or a['video_id'])}</a></td>"
            f"<td><form class=inline method=post action='/liberados/{a['id']}/remover{q}'><button>Remover</button></form></td></tr>"
            for a in db.allowed_videos(pid)
        )
        blocked_rows = "".join(
            f"<tr><td><a href='https://youtu.be/{escape(b['video_id'])}' target=_blank rel=noopener>{escape(b['title'] or b['video_id'])}</a></td>"
            f"<td><form class=inline method=post action='/bloqueados/{b['id']}/remover{q}'><button>Desbloquear</button></form></td></tr>"
            for b in db.blocked_videos(pid)
        )
        return _page(title, f"""
<p class=muted>{hint}</p>
<h2>Palavras</h2>
<form method=post action='/regras{q}'><input type=text name=pattern required> <label><input type=checkbox name=is_regex value=1> regex</label> <button>Adicionar</button></form>
<table><tr><th>Regra</th><th>Tipo</th><th></th></tr>{rule_rows}</table>
<h2>Vídeos liberados</h2>
<p class=muted>Passam mesmo que casem com uma regra.</p>
<form method=post action='/liberados{q}'><input type=text name=video placeholder='Link ou id do vídeo' required> <button>Liberar</button></form>
<table><tr><th>Vídeo</th><th></th></tr>{allowed_rows}</table>
<h2>Vídeos bloqueados</h2>
<p class=muted>Bloqueados pelo id, mesmo sem nenhuma palavra proibida.</p>
<form method=post action='/bloqueados{q}'><input type=text name=video placeholder='Link ou id do vídeo' required> <button>Bloquear</button></form>
<table><tr><th>Vídeo</th><th></th></tr>{blocked_rows}</table>
<h2>Canais bloqueados</h2>
<form method=post action='/canais{q}'><input type=text name=value placeholder='Nome exato do canal ou id UC…' required> <button>Bloquear</button></form>
<table><tr><th>Canal</th><th></th></tr>{chan_rows}</table>
""", msg, err)

    @app.post("/regras", dependencies=parent)
    def add_rule(perfil: int | None = None, pattern: str = Form(...), is_regex: str = Form("")):
        import re
        try:
            re.compile(pattern)
        except re.error as exc:
            if is_regex == "1":
                return _back(f"/regras{'?perfil=' + str(perfil) if perfil else ''}", err=f"regex inválida: {exc}")
        db.add_rule(pattern, is_regex == "1", perfil)
        return _back(f"/regras{'?perfil=' + str(perfil) if perfil else ''}", msg="regra adicionada")

    @app.post("/regras/{rule_id}/remover", dependencies=parent)
    def remove_rule(rule_id: int, perfil: int | None = None):
        db.remove_rule(rule_id)
        return _back(f"/regras{'?perfil=' + str(perfil) if perfil else ''}", msg="regra removida")

    @app.post("/canais", dependencies=parent)
    def add_channel(perfil: int | None = None, value: str = Form(...)):
        db.add_channel(value, perfil)
        return _back(f"/regras{'?perfil=' + str(perfil) if perfil else ''}", msg="canal bloqueado")

    @app.post("/canais/{channel_id}/remover", dependencies=parent)
    def remove_channel(channel_id: int, perfil: int | None = None):
        db.remove_channel(channel_id)
        return _back(f"/regras{'?perfil=' + str(perfil) if perfil else ''}", msg="canal liberado")

    @app.post("/liberados", dependencies=parent)
    def allow(perfil: int | None = None, video: str = Form(...)):
        from .telegram import video_id_from
        back = f"/regras{'?perfil=' + str(perfil) if perfil else ''}"
        vid = video_id_from(video)
        if not vid:
            return _back(back, err="link ou id de vídeo inválido")
        db.allow_video(vid, None, perfil)
        return _back(back, msg="vídeo liberado")

    @app.post("/bloqueados", dependencies=parent)
    def block(perfil: int | None = None, video: str = Form(...)):
        from .telegram import video_id_from
        back = f"/regras{'?perfil=' + str(perfil) if perfil else ''}"
        vid = video_id_from(video)
        if not vid:
            return _back(back, err="link ou id de vídeo inválido")
        db.block_video(vid, None, perfil)
        return _back(back, msg="vídeo bloqueado")

    @app.post("/bloqueados/{row_id}/remover", dependencies=parent)
    def unblock(row_id: int, perfil: int | None = None):
        db.remove_blocked(row_id)
        return _back(f"/regras{'?perfil=' + str(perfil) if perfil else ''}", msg="vídeo desbloqueado")

    @app.get("/historico", response_class=HTMLResponse, dependencies=parent)
    def history(perfil: int | None = None, msg: str = "", err: str = ""):
        rows = ""
        for w in db.watch_history(perfil, 100):
            vid = escape(w["video_id"])
            acts = f"<form class=inline method=post action='/historico/{w['id']}/video'><button>Bloquear vídeo</button></form> "
            if w["channel"]:
                acts += f"<form class=inline method=post action='/historico/{w['id']}/canal'><button>Bloquear canal</button></form>"
            rows += (f"<tr><td class=muted>{escape(w['local_ts'])}</td><td>{escape(w['profile'] or '')}</td>"
                     f"<td><a href='https://youtu.be/{vid}' target=_blank rel=noopener>{escape(w['title'] or w['video_id'])}</a>"
                     f"<br><span class=muted>{escape(w['channel'] or '')}</span></td><td>{acts}</td></tr>")
        kids = " ".join(f"<a href='/historico?perfil={p['id']}'>{escape(p['name'])}</a>" for p in db.profiles() if p["kind"] == "child")
        return _page("Histórico", f"<p>Filtrar: <a href='/historico'>todos</a> {kids}</p>"
                     "<p class=muted>Bloqueios feitos aqui valem para todos os perfis de criança.</p>"
                     f"<table><tr><th>Quando</th><th>Perfil</th><th>Vídeo</th><th></th></tr>{rows}</table>", msg, err)

    @app.post("/historico/{watch_id}/{acao}", dependencies=parent)
    def history_action(watch_id: int, acao: str):
        from .telegram import handle_callback
        code = {"video": "hv", "canal": "hc"}.get(acao)
        if not code:
            return _back("/historico", err="ação inválida")
        return _back("/historico", msg=handle_callback(db, f"{code}:{watch_id}"))

    @app.post("/liberados/{row_id}/remover", dependencies=parent)
    def disallow(row_id: int, perfil: int | None = None):
        db.disallow_video(row_id)
        return _back(f"/regras{'?perfil=' + str(perfil) if perfil else ''}", msg="vídeo removido dos liberados")

    def _child_or_none(pid: int):
        prof = db.profile(pid)
        return prof if prof and prof["kind"] == "child" else None

    @app.get("/tempo", response_class=HTMLResponse, dependencies=parent)
    def screen_time(msg: str = "", err: str = ""):
        today = db.local_now().weekday()
        parts = ["<p class=muted>Horário em que pode assistir e limite de minutos por dia (vazio = sem limite). "
                 "Fora do horário ou com o tempo esgotado, a TV volta para a tela de perfis e o perfil fica travado. "
                 "O tempo conta enquanto o perfil está em uso na TV (vídeo tocando ou navegando).</p>"]
        for p in db.profiles():
            if p["kind"] != "child":
                continue
            st = db.screen_status(p["id"])
            limit_txt = "sem limite" if st["limitMinutes"] is None else f"{st['limitMinutes']} min"
            state = ("<span class=ok>pode assistir</span>, faltam " + str(st["remainingMinutes"]) + " min"
                     if st["allowed"] else f"<span class=err>{escape(st['reason'])}</span>")
            rows = ""
            for d in range(7):
                r = db.screen_rule(p["id"], d)
                lim = "" if r["limit"] is None else str(r["limit"])
                bold = " style='font-weight:600'" if d == today else ""
                rows += (f"<tr><td{bold}>{WEEKDAYS[d]}</td>"
                         f"<td><input class=short type=text name=start{d} value='{escape(r['start'], quote=True)}'></td>"
                         f"<td><input class=short type=text name=end{d} value='{escape(r['end'], quote=True)}'></td>"
                         f"<td><input class=short type=text name=limit{d} value='{lim}' placeholder='—'> min</td></tr>")
            pid = p["id"]
            days_txt = " · ".join(
                f"{WEEKDAYS[h['weekday']][:3]} {h['day'][8:10]}/{h['day'][5:7]}: {h['minutes']} min" + (" (bloqueado)" if h["blocked"] else "")
                for h in db.usage_history(pid, 7)
            )
            parts.append(f"""
<h2>{escape(p['name'])}</h2>
<p>Hoje: usou <b>{st['usedMinutes']} min</b> de {limit_txt} · horário {escape(st['window'])} · {state}</p>
<form class=inline method=post action='/tempo/{pid}/extra'><input type=hidden name=minutes value=30><button>+30 min hoje</button></form>
<form class=inline method=post action='/tempo/{pid}/zerar'><button>Zerar uso de hoje</button></form>
<form class=inline method=post action='/tempo/{pid}/bloquear'><button>Bloquear hoje</button></form>
<form class=inline method=post action='/tempo/{pid}/liberar'><button>Desbloquear hoje</button></form>
<a href='/historico?perfil={pid}'>vídeos assistidos</a>
<p class=muted>Últimos dias: {days_txt}</p>
<form method=post action='/tempo/{pid}'>
<table><tr><th>Dia</th><th>Início</th><th>Fim</th><th>Limite</th></tr>{rows}</table>
<p><button>Salvar horários de {escape(p['name'])}</button></p></form>""")
        return _page("Tempo de tela", "".join(parts), msg, err)

    @app.post("/tempo/{pid}", dependencies=parent)
    async def save_screen_time(pid: int, request: Request):
        prof = _child_or_none(pid)
        if not prof:
            return _back("/tempo", err="perfil inválido")
        form = await request.form()
        try:
            rules = []
            for d in range(7):
                lim = str(form.get(f"limit{d}", "")).strip()
                if lim and not lim.isdigit():
                    raise ValueError(f"{WEEKDAYS[d]}: limite deve ser um número de minutos")
                rules.append((d, str(form.get(f"start{d}", "")), str(form.get(f"end{d}", "")), int(lim) if lim else None))
            from .db import parse_hhmm
            for d, start, end, lim in rules:  # valida tudo antes de gravar
                if parse_hhmm(end) <= parse_hhmm(start):
                    raise ValueError(f"{WEEKDAYS[d]}: o fim precisa ser depois do início")
        except ValueError as exc:
            return _back("/tempo", err=str(exc))
        for d, start, end, lim in rules:
            db.set_screen_rule(pid, d, start, end, lim)
        return _back("/tempo", msg=f"horários de {prof['name']} salvos")

    @app.post("/tempo/{pid}/extra", dependencies=parent)
    def extra_time(pid: int, minutes: int = Form(30)):
        prof = _child_or_none(pid)
        if not prof or not 1 <= minutes <= 600:
            return _back("/tempo", err="perfil ou minutos inválidos")
        db.add_bonus(pid, minutes)
        return _back("/tempo", msg=f"+{minutes} min hoje para {prof['name']}")

    def _block_day(pid: int, blocked: bool):
        prof = _child_or_none(pid)
        if not prof:
            return _back("/tempo", err="perfil inválido")
        db.set_day_blocked(pid, blocked)
        return _back("/tempo", msg=f"tempo de hoje de {prof['name']} {'bloqueado' if blocked else 'desbloqueado'}")

    @app.post("/tempo/{pid}/bloquear", dependencies=parent)
    def block_today(pid: int):
        return _block_day(pid, True)

    @app.post("/tempo/{pid}/liberar", dependencies=parent)
    def unblock_today(pid: int):
        return _block_day(pid, False)

    @app.post("/tempo/{pid}/zerar", dependencies=parent)
    def reset_time(pid: int):
        prof = _child_or_none(pid)
        if not prof:
            return _back("/tempo", err="perfil inválido")
        db.reset_usage(pid)
        return _back("/tempo", msg=f"uso de hoje de {prof['name']} zerado")

    @app.post("/bloqueios/{event_id}/{acao}", dependencies=parent)
    def event_action(event_id: int, acao: str):
        from .telegram import handle_callback
        code = {"liberar": "lib", "canal": "can"}.get(acao)
        if not code:
            return _back("/bloqueios", err="ação inválida")
        return _back("/bloqueios", msg=handle_callback(db, f"{code}:{event_id}"))

    def _event_row(e) -> str:
        vid = escape(e["video_id"] or "")
        title = escape(e["title"] or e["video_id"] or "")
        video = f"<a href='https://youtu.be/{vid}' target=_blank rel=noopener>{title}</a>" if vid else title
        actions = ""
        if vid:
            actions += f"<form class=inline method=post action='/bloqueios/{e['id']}/liberar'><button>Liberar vídeo</button></form> "
        if e["channel"]:
            actions += f"<form class=inline method=post action='/bloqueios/{e['id']}/canal'><button>Bloquear canal</button></form>"
        return (
            f"<tr><td class=muted>{escape(e['ts'][:16].replace('T', ' '))}</td><td>{escape(e['profile'] or '')}</td>"
            f"<td>{video}<br><span class=muted>{escape(e['channel'] or '')}</span></td>"
            f"<td>{escape(e['reason'] or '')}<br><span class=muted>{escape(e['evidence'] or '')}</span></td>"
            f"<td>{escape(e['place'] or '')}</td><td>{actions}</td></tr>"
        )

    @app.get("/bloqueios", response_class=HTMLResponse, dependencies=parent)
    def events(msg: str = "", err: str = ""):
        rows = "".join(_event_row(e) for e in db.events())
        return _page(
            "Bloqueios",
            f"<table><tr><th>Quando (UTC)</th><th>Perfil</th><th>Vídeo</th><th>Motivo</th><th>Onde</th><th></th></tr>{rows}</table>",
            msg, err,
        )

    return app
