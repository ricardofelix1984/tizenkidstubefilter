import pytest

from kidstube_server.db import Database
from kidstube_server.telegram import alert_text, handle_callback, handle_command, video_id_from


@pytest.fixture
def db():
    d = Database(":memory:")
    d.add_profile("Ana", "child")
    d.add_profile("Adulto", "adult")
    return d


def rules(db, pid=None):
    return [r["pattern"] for r in db.rules(pid)]


def test_palavra_comum_e_por_perfil(db):
    assert "lista comum" in handle_command(db, "/palavra feio")
    assert "extras de Ana" in handle_command(db, "/palavra @ana chato")
    ana = db.profile_by_name("Ana")["id"]
    assert rules(db) == ["feio"] and rules(db, ana) == ["chato"]
    assert "não encontrado" in handle_command(db, "/palavra @Adulto x")
    assert "removida" in handle_command(db, "/remover feio")
    assert rules(db) == []
    assert "não achei" in handle_command(db, "/remover feio")


def test_regex_invalida_e_comando_com_nome_do_bot(db):
    assert "inválida" in handle_command(db, "/regex (")
    assert "regex" in handle_command(db, r"/regex@meubot \bx\b")


def test_canais_e_liberar_video(db):
    handle_command(db, "/canal Canal Ruim")
    assert [c["value"] for c in db.channels(None)] == ["Canal Ruim"]
    assert "liberado" in handle_command(db, "/liberarcanal canal ruim")
    assert "liberado" in handle_command(db, "/liberar https://youtu.be/dQw4w9WgXcQ?t=2")
    assert db.tv_config()["profiles"][0]["allowedVideos"] == ["dQw4w9WgXcQ"]


def test_botoes_do_aviso(db):
    ev = db.add_event(profile="Ana", video_id="dQw4w9WgXcQ", title="T", channel="C", reason="palavra", place="player")
    assert "liberado" in handle_callback(db, f"lib:{ev}")
    assert "bloqueado" in handle_callback(db, f"can:{ev}")
    cfg = db.tv_config()["profiles"][0]
    assert cfg["allowedVideos"] == ["dQw4w9WgXcQ"] and cfg["channels"] == ["C"]
    assert handle_callback(db, "lib:999") == "evento não encontrado"


def test_lista_bloqueios_e_ajuda(db):
    handle_command(db, "/palavra feio")
    assert "feio" in handle_command(db, "/lista")
    assert handle_command(db, "/bloqueios") == "nenhum bloqueio registrado"
    assert "/palavra" in handle_command(db, "/ajuda")
    assert "desconhecido" in handle_command(db, "/xyz")


def test_video_id_e_texto_do_aviso():
    assert video_id_from("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1") == "dQw4w9WgXcQ"
    assert video_id_from("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert video_id_from("nada") is None
    assert "youtu.be/abc" in alert_text({"video_id": "abc", "title": "x"})


def test_bot_tempo_e_mais():
    from kidstube_server.db import Database
    from kidstube_server.telegram import handle_command
    d = Database(":memory:")
    d.add_profile("Ana", "child")
    assert handle_command(d, "/tempo").startswith("Ana: usou 0 min de sem limite")
    assert "use:" in handle_command(d, "/mais 30")
    assert "+30 min" in handle_command(d, "/mais @Ana 30")


def test_bot_historico_bloqueios_e_tempo():
    from kidstube_server.db import Database
    from kidstube_server.telegram import handle_callback, handle_command
    d = Database(":memory:")
    d.add_profile("Ana", "child")
    ana = d.profile_by_name("Ana")["id"]
    assert "nenhum vídeo" in handle_command(d, "/historico")
    wid = d.add_watch(ana, "abcdefghijk", "Desenho", "Canal X")
    text, markup = handle_command(d, "/historico @Ana")
    assert "1. Desenho — Canal X · Ana" in text
    assert [b["callback_data"] for b in markup["inline_keyboard"][0]] == [f"hv:{wid}", f"hc:{wid}"]
    assert "bloqueado" in handle_callback(d, f"hv:{wid}")
    assert d.blocked_videos(None)[0]["video_id"] == "abcdefghijk"
    assert "canal bloqueado" in handle_callback(d, f"hc:{wid}")
    assert "não encontrado" in handle_callback(d, "hv:999")
    assert "bloqueado pelo resto de hoje" in handle_command(d, "/bloqueartempo @Ana")
    assert not d.screen_status(ana)["allowed"]
    assert "desfeito" in handle_command(d, "/liberartempo @Ana")
    assert "use:" in handle_command(d, "/bloqueartempo")
    assert handle_command(d, "/tempohist @Ana 3").startswith("📺 Ana — 0 min em 3 dias")
    assert "bloqueado na lista comum" in handle_command(d, "/bloquearvideo https://youtu.be/zyxwvutsrqp")
    assert "desbloqueado" in handle_command(d, "/desbloquearvideo zyxwvutsrqp")
