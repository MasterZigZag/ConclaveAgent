"""Canal con Conclave: avisos, toma de rondas y estado de la casa, con un repositorio público ficticio."""
import subprocess

import pytest
import yaml

import tools.consenso as c
from tools.consenso import avisos as canal


def _git(d, *a):
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.com", *a], cwd=d, check=True, capture_output=True)


def _publicar(pub, lista):
    (pub / "avisos.yaml").write_text(yaml.safe_dump({"avisos": lista}), encoding="utf-8")
    _git(pub, "add", "-A"), _git(pub, "commit", "-qm", "x")


@pytest.fixture
def mundo(tmp_path, monkeypatch):
    pub, casa = tmp_path / "publico", tmp_path / "casa"
    d = pub / "rondas" / "T1" / "DEMO"
    d.mkdir(parents=True), casa.mkdir()
    (d / "modelo_base.yaml").write_text("meta: {ticker: DEMO}\n", encoding="utf-8")
    (d.parent / "ronda.yaml").write_text("id: T1\nfecha_corte: 2026-01-02\nemisoras: [{ticker: DEMO, sector: consumo}]\n", encoding="utf-8")
    _git(pub, "init", "-qb", "main"), _git(casa, "init", "-qb", "main")
    aviso = {"id": 1, "fecha": "2026-01-02", "tipo": "ronda_abierta", "ronda": "T1", "titulo": "Abre T1", "texto": "Hola",
             "huella": c.huella_ronda(c.cargar_ronda("T1", pub)), "vigente_hasta": "2999-01-01"}
    _publicar(pub, [aviso])
    monkeypatch.setenv("CONCLAVE_PUBLICO", str(pub))
    canal.actualizar(casa)
    return pub, casa, aviso


def test_aviso_nuevo_leido_y_vencido(mundo):
    pub, casa, aviso = mundo
    assert [a["id"] for a in canal.pendientes(casa)] == [1]
    canal.marcar_leidos([1], casa)
    assert not canal.pendientes(casa)
    _publicar(pub, [aviso, aviso | {"id": 2, "titulo": "Abre T2"}, aviso | {"id": 3, "vigente_hasta": "2020-01-01"}, {"id": "malo"}, "ruido"])
    canal.actualizar(casa)
    assert [a["id"] for a in canal.pendientes(casa)] == [2]          # sin leídos, vencidos ni mal formados


def test_traer_exige_la_huella_anunciada_y_no_toca_la_casa(mundo):
    pub, casa, aviso = mundo
    (casa / "research").mkdir()
    (casa / "research" / "mio.txt").write_text("mío", encoding="utf-8")
    assert canal.traer("T1", casa) == aviso["huella"]
    assert (casa / "rondas" / "T1" / "DEMO" / "modelo_base.yaml").exists() and (casa / "research" / "mio.txt").exists()
    (pub / "rondas" / "T1" / "DEMO" / "modelo_base.yaml").write_text("meta: {ticker: OTRO}\n", encoding="utf-8")
    _publicar(pub, [aviso])
    canal.actualizar(casa)
    with pytest.raises(c.ErrorConsenso, match="no es la anunciada"):
        canal.traer("T1", casa)
    assert "DEMO" in (casa / "rondas" / "T1" / "DEMO" / "modelo_base.yaml").read_text(encoding="utf-8")   # lo anterior queda intacto
    for malo in ("../T1", "T9"):
        with pytest.raises(c.ErrorConsenso):
            canal.traer(malo, casa)


def test_traer_rechaza_enlaces_simbolicos(mundo):
    pub, casa, aviso = mundo
    (pub / "rondas" / "T1" / "enlace").symlink_to("/etc/passwd")
    _publicar(pub, [aviso])
    canal.actualizar(casa)
    with pytest.raises(c.ErrorConsenso, match="no permitido"):
        canal.traer("T1", casa)


def test_estado_de_la_casa(mundo):
    _, casa, _ = mundo
    canal.traer("T1", casa)
    canal.anotar("T1", "DEMO", "en_proceso", "duda sobre la deuda", casa)
    assert canal.leer_estado(casa)["rondas"]["T1"]["DEMO"]["situacion"] == "en_proceso"
    for t, s in (("NOESTA", "en_proceso"), ("DEMO", "listo")):
        with pytest.raises(c.ErrorConsenso):
            canal.anotar("T1", t, s, None, casa)


def test_issues_no_se_repiten(mundo, monkeypatch):
    _, casa, _ = mundo
    creados = []

    class R:
        returncode, stderr = 0, ""
    def run(cmd, **k):
        r = R()
        if cmd[:3] == ["gh", "issue", "list"]:
            r.stdout = canal.json.dumps([{"title": t} for t in creados])
        elif cmd[:3] == ["gh", "issue", "create"]:
            creados.append(cmd[cmd.index("--title") + 1]); r.stdout = ""
        else:
            return real(cmd, **k)
        return r
    real = subprocess.run
    monkeypatch.setattr(canal.subprocess, "run", run)
    assert canal.abrir_issues(casa) == ["[Conclave 1] Abre T1"] and canal.abrir_issues(casa) == []
