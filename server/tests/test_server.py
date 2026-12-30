from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kidstube_server.app import create_app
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
    db.set_pin("cima cima baixo baixo esquerda direita esquerda direita")
    pin = db.tv_config()["adultPin"]
    assert pin["hash"] == hash_pin("UUDDLRLR", pin["salt"])  # a TV calcula sobre U/D/L/R
    assert db.check_pin("↑↑↓↓←→←→") and db.check_pin("Cima, cima, baixo, baixo, esq, dir, esq, dir")
    assert not db.check_pin("cima baixo cima baixo")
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
