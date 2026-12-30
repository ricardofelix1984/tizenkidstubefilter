from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kidstube_server.app import create_app
from datetime import datetime

from kidstube_server.db import Database, hash_pin, parse_rules_file

AUTH = ("pais", "segredo")


@pytest.fixture
def db():
    d = Database(":memory:")
    d.add_profile("Ana", "child")
    d.add_profile("Bia", "child")
    d.add_profile("Adulto", "adult")
    return d


@pytest.fixture
def events():
    return []


@pytest.fixture
def client(db, events):
    return TestClient(create_app(db, "segredo", notify=events.append))


def ids(db):
    return {p["name"]: p["id"] for p in db.profiles()}


def test_config_junta_lista_comum_e_extras(db):
    db.add_rule("feio")
    db.add_rule("chato", profile_id=ids(db)["Ana"])
    db.add_channel("Canal Ruim")
    cfg = db.tv_config()
    ana, bia, adulto = cfg["profiles"]
    assert [r["pattern"] for r in ana["rules"]] == ["feio", "chato"]
    assert [r["pattern"] for r in bia["rules"]] == ["feio"]
    assert ana["channels"] == ["Canal Ruim"]
    assert adulto == {"id": adulto["id"], "name": "Adulto", "kind": "adult"}
    assert cfg["redirectVideoId"] == "LGoWms_eOJE"
    assert cfg["inactivityMinutes"] == 30


def test_versao_sobe_a_cada_mudanca(db):
    v = db.tv_config()["version"]
    db.add_rule("x")
    assert db.tv_config()["version"] == v + 1


def test_pin_por_setas(db):
    db.set_pin("direita baixo esquerda cima direita")
    pin = db.tv_config()["adultPin"]
    assert pin["hash"] == hash_pin("RDLUR", pin["salt"])  # a TV calcula sobre U/D/L/R
    assert db.check_pin("→↓←↑→") and db.check_pin("Direita, baixo, esq, cima, dir")
    assert not db.check_pin("baixo baixo cima cima")
    with pytest.raises(ValueError):
        db.set_pin("cima cima")  # curta
    with pytest.raises(ValueError):
        db.set_pin("cima pulo baixo baixo")


def test_api_da_tv_sem_login_e_painel_com_senha(client):
    assert client.get("/api/config").status_code == 200
    assert client.get("/").status_code == 401
    assert client.get("/", auth=("x", "errada")).status_code == 401
    assert client.get("/", auth=AUTH).status_code == 200


def test_painel_adiciona_regras_e_extras(client, db):
    client.post("/regras", data={"pattern": "feio"}, auth=AUTH)
    ana = ids(db)["Ana"]
    client.post(f"/regras?perfil={ana}", data={"pattern": r"\bchat(o|a)\b", "is_regex": "1"}, auth=AUTH)
    r = client.post(f"/regras?perfil={ana}", data={"pattern": "(", "is_regex": "1"}, auth=AUTH, follow_redirects=False)
    assert "err=" in r.headers["location"]
    cfg = db.tv_config()
    assert [r["pattern"] for r in cfg["profiles"][0]["rules"]] == ["feio", r"\bchat(o|a)\b"]
    assert "Extras de Ana" in client.get(f"/regras?perfil={ana}", auth=AUTH).text


def test_ajustes_aceitam_link_do_youtube(client, db):
    client.post("/ajustes", data={"redirect": "https://youtu.be/dQw4w9WgXcQ?t=3", "inactivity": "45"}, auth=AUTH)
    assert db.setting("redirect_video_id") == "dQw4w9WgXcQ"
    assert db.setting("inactivity_minutes") == "45"
    r = client.post("/ajustes", data={"redirect": "curto", "inactivity": "45"}, auth=AUTH, follow_redirects=False)
    assert "err=" in r.headers["location"]


def test_evento_registra_e_avisa(client, db, events):
    r = client.post("/api/events", json={"profile": "Ana", "video_id": "abc", "title": "<b>x</b>", "reason": "palavra", "place": "player"})
    assert r.json()["ok"]
    assert events and events[0]["title"] == "<b>x</b>"
    page = client.get("/bloqueios", auth=AUTH).text
    assert "&lt;b&gt;x" in page


def test_lista_herdada_importa_40_regras():
    path = Path(__file__).resolve().parents[2] / "regras" / "palavras-iniciais.txt"
    rules = parse_rules_file(path.read_text(encoding="utf-8"))
    assert len(rules) == 40 and all(is_regex for _, is_regex in rules)


def test_painel_liberar_e_bloquear_canal_pelos_bloqueios(client, db):
    ev = db.add_event(profile="Ana", video_id="dQw4w9WgXcQ", title="T", channel="Canal X", reason="palavra", place="player")
    client.post(f"/bloqueios/{ev}/liberar", auth=AUTH)
    client.post(f"/bloqueios/{ev}/canal", auth=AUTH)
    ana = db.tv_config()["profiles"][0]
    assert ana["allowedVideos"] == ["dQw4w9WgXcQ"] and ana["channels"] == ["Canal X"]
    assert "Liberar vídeo" in client.get("/bloqueios", auth=AUTH).text
    client.post("/liberados", data={"video": "https://youtu.be/aaaaaaaaaaa"}, auth=AUTH)
    assert "aaaaaaaaaaa" in db.tv_config()["profiles"][0]["allowedVideos"]


# 2026-12-28 é segunda-feira (weekday 0)
MON_10 = datetime(2026, 12, 28, 10, 0)


def test_tempo_padrao_e_por_dia(db):
    ana = ids(db)["Ana"]
    st = db.screen_status(ana, MON_10)
    assert st["allowed"] and st["limitMinutes"] is None and st["window"] == "06:00–24:00"
    assert not db.screen_status(ana, datetime(2026, 12, 28, 5, 59))["allowed"]
    db.set_screen_rule(ana, 0, "14:00", "18:00", 60)
    st = db.screen_status(ana, MON_10)
    assert st == {**st, "allowed": False, "reason": "Fora do horário"}
    tue = db.screen_status(ana, datetime(2026, 12, 29, 10, 0))  # terça segue o padrão
    assert tue["allowed"]
    with pytest.raises(ValueError):
        db.set_screen_rule(ana, 1, "18:00", "14:00", None)


def test_limite_diario_extra_e_zerar(db):
    ana, bia = ids(db)["Ana"], ids(db)["Bia"]
    db.set_screen_rule(ana, 0, "06:00", "24:00", 2)
    db.add_usage(ana, 60, MON_10)
    st = db.screen_status(ana, MON_10)
    assert st["allowed"] and st["usedMinutes"] == 1 and st["remainingMinutes"] == 1
    db.add_usage(ana, 999, MON_10)  # cada aviso vale no máximo 3 min
    st = db.screen_status(ana, MON_10)
    assert not st["allowed"] and st["reason"] == "Tempo de hoje esgotado" and st["usedMinutes"] == 4
    assert db.screen_status(bia, MON_10)["usedMinutes"] == 0
    db.add_bonus(ana, 30, MON_10)
    assert db.screen_status(ana, MON_10)["remainingMinutes"] == 28
    db.reset_usage(ana, MON_10)
    assert db.screen_status(ana, MON_10)["usedMinutes"] == 0
    assert db.screen_status(ana, datetime(2026, 12, 29, 10, 0))["usedMinutes"] == 0  # dia novo


def test_api_de_uso_e_config(client, db):
    ana, adulto = ids(db)["Ana"], ids(db)["Adulto"]
    r = client.post("/api/usage", json={"profileId": ana, "seconds": 60})
    assert r.status_code == 200 and "allowed" in r.json()
    assert client.post("/api/usage", json={"profileId": adulto, "seconds": 60}).status_code == 404
    assert client.post("/api/usage", json={}).status_code == 400
    cfg = db.tv_config()
    assert "screen" in cfg["profiles"][0] and "screen" not in cfg["profiles"][2]


def test_painel_tempo(client, db):
    ana = ids(db)["Ana"]
    assert client.get("/tempo").status_code == 401
    assert "Tempo de tela" in client.get("/tempo", auth=AUTH).text
    form = {f"start{d}": "07:00" for d in range(7)} | {f"end{d}": "21:00" for d in range(7)} | {f"limit{d}": "90" for d in range(7)}
    form["limit6"] = ""
    r = client.post(f"/tempo/{ana}", data=form, auth=AUTH, follow_redirects=False)
    assert r.status_code == 303 and "salvos" in r.headers["location"]
    assert db.screen_rule(ana, 3) == {"start": "07:00", "end": "21:00", "limit": 90}
    assert db.screen_rule(ana, 6)["limit"] is None
    bad = form | {"end2": "06:00"}
    r = client.post(f"/tempo/{ana}", data=bad, auth=AUTH, follow_redirects=False)
    assert "err=" in r.headers["location"]
    assert db.screen_rule(ana, 2)["end"] == "21:00"  # nada gravado
    client.post(f"/tempo/{ana}/extra", data={"minutes": 30}, auth=AUTH)
    assert db._usage_row(ana, db.local_now().date().isoformat())[1] == 30


def test_historico_bloqueio_de_video_e_dia(client, db):
    ana = ids(db)["Ana"]
    r = client.post("/api/watch", json={"profileId": ana, "videoId": "abcdefghijk", "title": "Desenho", "channel": "Canal X"})
    assert r.status_code == 200 and r.json()["id"]
    assert client.post("/api/watch", json={"profileId": ana, "videoId": "abcdefghijk"}).json()["id"] is None  # repetido
    assert client.post("/api/watch", json={"profileId": ids(db)["Adulto"], "videoId": "abcdefghijk"}).status_code == 404
    w = db.watch_history(ana)[0]
    assert w["title"] == "Desenho" and w["profile"] == "Ana"
    db.allow_video("abcdefghijk")
    db.block_video("abcdefghijk", "Desenho")
    cfg = db.tv_config()
    assert "abcdefghijk" in cfg["profiles"][0]["blockedVideos"] and "abcdefghijk" not in cfg["profiles"][0]["allowedVideos"]
    assert "Desenho" in client.get("/historico", auth=AUTH).text
    assert client.post(f"/historico/{w['id']}/canal", auth=AUTH, follow_redirects=False).status_code == 303
    assert [c["value"] for c in db.channels(None)] == ["Canal X"]
    db.set_day_blocked(ana, True, MON_10)
    st = db.screen_status(ana, MON_10)
    assert not st["allowed"] and st["reason"] == "Tempo bloqueado hoje"
    db.add_bonus(ana, 10, MON_10)  # dar tempo desfaz o bloqueio
    assert db.screen_status(ana, MON_10)["allowed"]
    hist = db.usage_history(ana, 3, MON_10)
    assert [h["day"] for h in hist] == ["2026-12-28", "2026-12-27", "2026-12-26"] and hist[0]["bonus"] == 10
    assert client.post(f"/tempo/{ana}/bloquear", auth=AUTH, follow_redirects=False).status_code == 303
    assert not db.screen_status(ana)["allowed"]
    assert client.post(f"/tempo/{ana}/zerar", auth=AUTH, follow_redirects=False).status_code == 303
