"""Canal con Conclave: avisos, toma de rondas y estado de la casa, con un repositorio público ficticio."""
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

import tools.consenso as c
from tools.consenso import avisos as canal
from tools.consenso import casa as alta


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


def test_traer_un_cambio_renueva_solo_lo_que_no_se_ha_tocado(mundo):
    pub, casa, aviso = mundo
    canal.traer("T1", casa)
    ronda = c.cargar_ronda("T1", casa)
    c.instalar("T1", casa, casa)
    em = ronda["emisoras"][0]
    modelo = c.ruta_modelo(casa, em, "T1")
    base = pub / "rondas" / "T1" / em["ticker"] / "modelo_base.yaml"
    for marca, tocar in (("# uno\n", False), ("# dos\n", True)):
        if tocar:
            modelo.write_text(modelo.read_text(encoding="utf-8") + "# trabajo de la casa\n", encoding="utf-8")
        antes = modelo.read_bytes()
        base.write_text(marca + base.read_text(encoding="utf-8"), encoding="utf-8")
        _publicar(pub, [aviso | {"huella": c.huella_ronda(c.cargar_ronda("T1", pub))}])
        canal.actualizar(casa)
        canal.traer("T1", casa)
        assert modelo.read_bytes() == (antes if tocar else base.read_bytes())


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


def test_la_plantilla_de_notas_sigue_a_la_ronda(mundo):
    pub, casa, aviso = mundo
    r, notas = pub / "rondas" / "T1" / "ronda.yaml", casa / "research" / "cobertura" / "consumo" / "DEMO" / "notas.md"
    def publica(corte, extra=""):
        r.write_text(f"id: T1\nfecha_corte: {corte}\nemisoras: [{{ticker: DEMO, sector: consumo}}]\n{extra}", encoding="utf-8")
        _publicar(pub, [aviso | {"huella": c.huella_ronda(c.cargar_ronda("T1", pub))}])
        canal.actualizar(casa), canal.traer("T1", casa)
    canal.traer("T1", casa), c.instalar("T1", casa, casa)
    assert not notas.exists()
    publica("2026-01-03", "formato_notas: 1\n")                                 # la ronda cambió y la casa no había empezado
    assert "2026-01-03" in notas.read_text(encoding="utf-8")
    publica("2026-01-04", "formato_notas: 1\n")
    assert "2026-01-04" in notas.read_text(encoding="utf-8")
    notas.write_bytes("Opinión de la casa".encode("latin-1"))
    publica("2026-01-05", "formato_notas: 1\n")
    canal.anotar("T1", "DEMO", "no_participa", casa=casa)
    assert notas.read_bytes().startswith(b"Opini")                              # lo que escribió la casa no se toca
    notas.write_text(c.base_notas(c.cargar_ronda("T1", casa), "DEMO"), encoding="utf-8")
    canal.anotar("T1", "DEMO", "no_participa", casa=casa)
    assert not notas.parent.exists()


def test_una_casa_nueva_recibe_un_solo_mensaje():
    a = {"id": 1, "titulo": "Abre T1", "tipo": "ronda_abierta", "ronda": "T1", "vigente_hasta": "2027-02-01"}
    todos = [a, a | {"id": 2, "titulo": "Abre T0", "ronda": "T0", "vigente_hasta": "2027-01-01"}, a | {"id": 3, "titulo": "Vieja", "vigente_hasta": "2020-01-01"},
             a | {"id": 4, "titulo": "Cambio X", "tipo": "cambio"}]
    marca, cuerpo = canal.resumen(todos, "2026-12-28")
    assert marca == "[Conclave 1-4]" and cuerpo.index("Abre T0") < cuerpo.index("Abre T1") < cuerpo.index("Cambio X") and "Vieja" not in cuerpo
    assert canal.cubiertos([f"{marca} Tu casa ya está inscrita", "[Conclave 6] Otro", "[Conclave A2 abc] Revisión", "[Conclave solicitud] x"]) == {1, 2, 3, 4, 6}


# --------------------------------------------------------------------------- alta de una casa y siguiente paso

def _plantilla(casa):
    (casa / "research").mkdir(exist_ok=True), (casa / "marca").mkdir(exist_ok=True)
    (casa / "research" / "equipo.yaml").write_text("id: tu-casa  # cámbialo\nnombre: Tu Casa Research\nharness: x\nproveedor_llm: x\n"
                                                   "# nota\nmodelo_llm: null\n", encoding="utf-8")
    (casa / "marca" / "marca.yaml").write_text('casa: {nombre: "Tu Casa Research", nombre_corto: "Tu Casa"}\n', encoding="utf-8")


def test_iniciar_pone_identidad_una_sola_vez(tmp_path):
    _plantilla(tmp_path)
    for malo in ("x", 'A" #', "Tu Casa Research", "<b>hola</b>"):
        with pytest.raises(c.ErrorConsenso):
            alta.iniciar(malo, "codex", "openai", "m-1", casa=tmp_path)
    assert "tu-casa" in (tmp_path / "research" / "equipo.yaml").read_text(encoding="utf-8")
    alta.iniciar("Hipócrates d'Asís 2", "codex", "openai", "m-1: # raro", casa=tmp_path)
    e = yaml.safe_load((tmp_path / "research" / "equipo.yaml").read_text(encoding="utf-8"))
    assert (e["id"], e["nombre"], e["modelo_llm"]) == ("hipocrates-d-asis-2", "Hipócrates d'Asís 2", "m-1: # raro")
    assert yaml.safe_load((tmp_path / "marca" / "marca.yaml").read_text(encoding="utf-8"))["casa"]["nombre"] == "Hipócrates d'Asís 2"
    with pytest.raises(c.ErrorConsenso, match="ya tiene identidad"):
        alta.iniciar("Otra", "codex", "openai", "m", casa=tmp_path)


def test_siguiente_recorre_la_ronda(mundo, monkeypatch):
    pub, casa, aviso = mundo
    _plantilla(casa)
    assert "iniciar" in alta.siguiente(casa)[1][0]
    alta.iniciar("Alfa", "codex", "openai", "m", casa=casa)
    assert "traer T1" in alta.siguiente(casa)[1][0]
    canal.traer("T1", casa)
    ver = {"DEMO": {"estado": "sin_modelo", "problemas": [], "resumen": None}}
    monkeypatch.setattr(alta, "verificar", lambda *a, **k: ver)
    assert "bajar T1" in alta.siguiente(casa)[1][0]
    ver["DEMO"] |= {"estado": "con_problemas", "problemas": [f"p{i}" for i in range(10)]}
    que, como = alta.siguiente(casa)
    assert "DEMO" in que and any("y 2 más" in x for x in como)
    ver["DEMO"] |= {"estado": "ok", "problemas": [], "resumen": {"target_price": 10.0, "rating": "COMPRA"}}
    assert "enviar T1" in alta.siguiente(casa)[1][0]
    envio = {"corrida": {"hash_paquete_insumos": "T1:vieja"}, "emisoras": [{"ticker": "DEMO", "target_price": 10.0, "rating": "COMPRA"}]}
    monkeypatch.setattr(alta, "ultimo_envio", lambda *a: (envio, None))
    assert "cambió después" in alta.siguiente(casa)[0]
    envio["corrida"]["hash_paquete_insumos"] = f"T1:{aviso['huella']}"
    assert "falta subirlo" in alta.siguiente(casa)[0]
    remoto = casa.parent / "remoto.git"                      # subir a otra rama no es entregar
    _git(casa.parent, "init", "-q", "--bare", "-b", "main", str(remoto)), _git(casa, "remote", "add", "origin", str(remoto))
    _git(casa, "commit", "-q", "--allow-empty", "-m", "0"), _git(casa, "push", "-q", "origin", "HEAD:main")
    _git(casa, "checkout", "-qb", "trabajo"), _git(casa, "add", "-A"), _git(casa, "commit", "-qm", "1"), _git(casa, "push", "-qu", "origin", "trabajo")
    assert "rama principal" in alta.siguiente(casa)[1][0]
    _git(casa, "push", "-q", "origin", "HEAD:main")
    assert "ya está en GitHub" in alta.siguiente(casa)[0]
    canal.anotar("T1", "DEMO", "no_participa", None, casa)
    assert "no participa" in alta.siguiente(casa)[0] and any("sigue contando" in x for x in alta.siguiente(casa)[1])
    _publicar(pub, [aviso, aviso | {"id": 3, "ronda": "T0", "titulo": "Abre T0", "vigente_hasta": "2998-01-01"}])
    canal.actualizar(casa)
    que, como = alta.siguiente(casa)
    assert "Abre T0" in que and "T1" in como[-1]                # con dos abiertas no se olvida ninguna
    _publicar(pub, [aviso, {"id": 2, "tipo": "cierre", "ronda": "T1", "titulo": "Cierra T1"}])
    canal.actualizar(casa)
    assert "No hay rondas abiertas" in alta.siguiente(casa)[0]


def test_archivos_rotos_dicen_que_corregir(mundo):
    _, casa, _ = mundo
    canal.traer("T1", casa)
    assert canal.leer_estado(casa)["avisos_leidos"] == [1]                       # tomar la ronda es haber leído su aviso
    m = casa / "research" / "cobertura" / "consumo" / "DEMO" / "modelo.yaml"
    m.parent.mkdir(parents=True)
    (casa / "research" / "config.yaml").write_text("calificaciones: {}\n", encoding="utf-8")
    for roto in ("meta: [x", "- lista", "meta: [1]"):
        m.write_text(roto, encoding="utf-8")
        v = c.verificar("T1", casa, casa)["DEMO"]
        assert v["estado"] == "con_problemas" and "no se puede leer" in v["problemas"][0]
    canal.anotar("T1", "DEMO", "no_participa", None, casa)
    assert m.exists()                                                            # solo se quita el modelo base intacto
    m.write_bytes((casa / "rondas" / "T1" / "DEMO" / "modelo_base.yaml").read_bytes())
    canal.anotar("T1", "DEMO", "no_participa", None, casa)
    assert not m.exists()
    canal.ruta_estado(casa).write_text("rondas: [a", encoding="utf-8")
    with pytest.raises(c.ErrorConsenso, match="estado.yaml no se puede leer"):
        canal.leer_estado(casa)


def test_turno_solo_trabaja_en_modo_automatico_y_reparte_el_trabajo(mundo, monkeypatch):
    _, casa, _ = mundo
    _plantilla(casa)
    alta.iniciar("Alfa", "codex", "openai", "m", casa=casa)
    assert canal.modo(casa) == "manual" and alta.turno(casa)[0] is False
    assert "manual" in canal.cuerpo_issue(canal.avisos(casa)[0])
    canal.cambiar_modo("automatico", casa)
    canal.cambiar_modo("automatico", casa)
    texto = (casa / "research" / "equipo.yaml").read_text(encoding="utf-8")
    assert texto.count("modo_trabajo") == 1 and yaml.safe_load(texto)["nombre"] == "Alfa"
    hay, que = alta.turno(casa)
    assert hay and "traer T1" in "\n".join(que) and "vuelve a correr" in "\n".join(que)
    canal.traer("T1", casa)
    monkeypatch.setattr(alta, "verificar", lambda *a, **k: {f"E{i}": {"estado": "sin_modelo", "problemas": [], "resumen": None} for i in range(5)})
    equipo = casa / "research" / "equipo.yaml"
    sin_tope = equipo.read_text(encoding="utf-8")
    assert alta._cupo(casa, "T1", "2026-01-22", "2026-01-01") == 5        # sin tope: toda la ronda en una sesión
    for raro in ("null", "0", "muchas", "true", "9"):
        equipo.write_text(sin_tope + f"\nemisoras_por_turno: {raro}\n", encoding="utf-8")
        assert alta._cupo(casa, "T1", "2026-01-22", "2026-01-01") == 5
    equipo.write_text(sin_tope + "\nemisoras_por_turno: 1\n", encoding="utf-8")
    assert alta._cupo(casa, "T1", "2026-01-22", "2026-01-01") == 1
    assert alta._cupo(casa, "T1", "2026-01-22", "2026-01-19") == 3        # 2 días útiles para 5
    assert alta._cupo(casa, "T1", "2026-01-22", "2026-01-22") == 5
    assert "que te dijo `apartar`" in alta.turno(casa)[1][-1]
    monkeypatch.setenv("CONCLAVE_ENTREGA", "1")                          # en GitHub Actions el agente no sube nada
    assert "No los subas" in alta.turno(casa)[1][-1]
    monkeypatch.setattr(alta, "_git", lambda *a: "" if "status" in a else None)
    assert alta._por_subir(casa, ["research"]) is None
    monkeypatch.setattr(alta, "_git", lambda *a: " M x")
    assert "push" not in alta._por_subir(casa, ["research"])
    monkeypatch.delenv("CONCLAVE_ENTREGA")
    canal.anotar("T1", "DEMO", "no_participa", None, casa)
    monkeypatch.setattr(alta, "_por_subir", lambda *a: None)
    hay, que = alta.turno(casa)
    assert not hay and que[0].startswith("SIN TRABAJO")
    with pytest.raises(c.ErrorConsenso):
        canal.cambiar_modo("siempre", casa)
    (casa / "research" / "equipo.yaml").write_text("id: alfa\nmodo_trabajo: [raro]\n", encoding="utf-8")
    assert canal.modo(casa) == "manual"


def test_una_emisora_bloqueada_no_frena_y_cerca_del_cierre_se_envia_lo_listo(mundo, monkeypatch):
    _, casa, aviso = mundo
    _plantilla(casa)
    alta.iniciar("Alfa", "codex", "openai", "m", casa=casa, modo="automatico")
    canal.traer("T1", casa)
    ok = {"estado": "ok", "problemas": [], "resumen": {"target_price": 10.0, "rating": "COMPRA"}}
    mala = {"estado": "con_problemas", "problemas": ["p"], "resumen": None}
    ver = {"UNO": ok, "DEMO": mala, "TRES": mala | {"problemas": ["p", "q"]}}
    real = alta.cargar_ronda
    monkeypatch.setattr(alta, "cargar_ronda", lambda *a: real(*a) | {"emisoras": [{"ticker": t, "sector": "consumo"} for t in ver]})
    monkeypatch.setattr(alta, "verificar", lambda r, o, c_, ts: {t: ver[t] for t in ts})
    monkeypatch.setattr(alta, "huella_ronda", lambda r: aviso["huella"])
    monkeypatch.setattr(alta, "ruta_trabajo", lambda *a: casa / "m.yaml")
    monkeypatch.setattr(alta, "ruta_aparte", lambda *a: casa)
    monkeypatch.setattr(alta, "_por_subir", lambda *a: None)
    monkeypatch.setattr(alta, "_dias", lambda *a: 10)
    assert "trabaja en DEMO" in alta.siguiente(casa)[0]
    canal.anotar("T1", "DEMO", "bloqueada", "falta el informe", casa)
    assert "trabaja en TRES" in alta.siguiente(casa)[0]
    monkeypatch.setattr(alta, "_dias", lambda *a: 2)
    assert "por cerrar" in alta.siguiente(casa)[0] and "--emisoras UNO" in alta.siguiente(casa)[1][0]
    envio = {"corrida": {"hash_paquete_insumos": f"T1:{aviso['huella']}"}, "emisoras": [{"ticker": "UNO", "target_price": 10.0, "rating": "COMPRA"}]}
    monkeypatch.setattr(alta, "ultimo_envio", lambda *a: (envio, None))
    assert "trabaja en TRES" in alta.siguiente(casa)[0]           # enviado lo listo, sigue con lo que falta
    ver["TRES"] = ok
    assert "--emisoras UNO,TRES" in alta.siguiente(casa)[1][0]
    envio["emisoras"].append({"ticker": "TRES", "target_price": 10.0, "rating": "COMPRA"})
    hay, que = alta.turno(casa)
    assert not hay and "ya está en GitHub" in que[0] and "Bloqueadas: DEMO" in alta.siguiente(casa)[1][-1]


def test_bloqueadas_abre_un_issue_por_emisora_sin_repetir(mundo, monkeypatch):
    _, casa, _ = mundo
    _plantilla(casa)
    alta.iniciar("Alfa", "codex", "openai", "m", casa=casa, modo="automatico")
    canal.traer("T1", casa)
    assert canal.bloqueadas(casa) == []
    canal.anotar("T1", "DEMO", "bloqueada", "falta el informe", casa)
    d = canal.leer_estado(casa)
    d["rondas"]["T1"][123] = {"situacion": "bloqueada", "nota": "x" * 9999}            # claves raras: se ignoran
    canal._guardar(casa, d)
    creados = []
    def gh(_casa, *a):
        if a[1] == "list":
            return json.dumps([{"title": t} for t in creados])
        creados.append(a[a.index("--title") + 1])
        assert "falta el informe" in a[a.index("--body") + 1]
        return ""
    monkeypatch.setattr(canal, "_gh", gh)
    assert canal.bloqueadas(casa, issues=True) == canal.bloqueadas(casa, issues=True) == ["Ronda T1: DEMO está bloqueada: falta el informe"]
    assert creados == ["Ronda T1: DEMO está bloqueada"]


def _repo_de_entrega(tmp_path, rutas, cruzada=False):
    """Repo de una casa en automático con una rama de turno que cambia `rutas`; devuelve (si main cambió, código de integrar.sh)."""
    raiz = Path(__file__).resolve().parents[2]
    env = {**os.environ, "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1", "PRINCIPAL": "main", "RAMA": "claude/x", **{
        f"GIT_{q}_{k}": "x@x" for q in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")}}
    (tmp_path / "bin").mkdir()
    gh = tmp_path / "bin" / "gh"
    gh.write_text("#!/bin/bash\nexit 0\n")
    gh.chmod(0o755)
    env["PATH"] = f"{gh.parent}:{env['PATH']}"
    casa, remoto = tmp_path / "casa", tmp_path / "remoto.git"
    def g(*a, cwd=casa):
        return subprocess.run(["git", *a], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()
    casa.mkdir()
    g("init", "-qb", "main")
    g("init", "-q", "--bare", "-b", "main", str(remoto))
    g("remote", "add", "origin", str(remoto))
    (casa / "research").mkdir()
    (casa / "research" / "equipo.yaml").write_text("modo_trabajo: automatico\n")
    g("add", "-A"); g("commit", "-qm", "alta"); g("push", "-q", "origin", "main"); g("switch", "-qc", "claude/x")
    base = g("rev-parse", "HEAD")
    for r in rutas:
        (casa / r).parent.mkdir(parents=True, exist_ok=True)
        (casa / r).write_text("x")
    g("add", "-A"); g("commit", "-qm", "Turno de Conclave: T1"); g("push", "-q", "origin", "claude/x")
    if cruzada:        # main = merge de P (la persona edita tools/) y T (un turno); el commit nuevo cruza las dos bases y trae el tools/ viejo
        t = g("rev-parse", "HEAD")
        g("switch", "-q", "main"); (casa / "tools").mkdir(); (casa / "tools" / "p.py").write_text("persona"); g("add", "-A"); g("commit", "-qm", "persona")
        p = g("rev-parse", "HEAD")
        g("merge", "-q", "--no-ff", "--no-edit", t); g("push", "-q", "origin", "main"); base = g("rev-parse", "HEAD")
        x = g("commit-tree", f"{t}^{{tree}}", "-p", t, "-p", p, "-m", "cruce")
        g("switch", "-q", "--detach", x); (casa / "research" / "n.md").write_text("x"); g("add", "-A"); g("commit", "-qm", "Turno de Conclave: T1")
        g("push", "-qf", "origin", "HEAD:refs/heads/claude/x")
    env["COMMIT"] = g("rev-parse", "HEAD")
    r = subprocess.run(["bash", str(raiz / ".github" / "integrar.sh")], cwd=casa, env=env, capture_output=True, text=True)
    return g("rev-parse", "main", cwd=remoto) != base, r.returncode


@pytest.mark.parametrize("rutas,entra", [
    (["research/a.md", "rondas/T1/ñ b.md"], True),
    (["research/a.md", "tools/x.py"], False),
    (["research/config.yaml"], False),
    ([".github/integrar.sh"] + [f"aaa/{i:05d}-relleno-largo.txt" for i in range(6000)], False),     # lista larga: no se cuela
])
def test_integrar_solo_deja_pasar_el_trabajo_del_turno(tmp_path, rutas, entra):
    assert _repo_de_entrega(tmp_path, rutas) == (entra, 0 if entra else 1)


def test_integrar_revisa_lo_que_entra_aunque_la_historia_este_cruzada(tmp_path):
    assert _repo_de_entrega(tmp_path, ["research/a.md"], cruzada=True) == (False, 1)


def test_apartar_deja_trabajar_a_una_sola_sesion(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.delenv("CONCLAVE_ENTREGA", raising=False)
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "x"), monkeypatch.setenv(f"GIT_{k}_EMAIL", "x@example.com")
    remoto, uno = tmp_path / "r.git", tmp_path / "s0"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", remoto], check=True)
    subprocess.run(["git", "clone", "-q", remoto, uno], check=True, capture_output=True)
    _git(uno, "switch", "-qc", "main"), _git(uno, "commit", "-q", "--allow-empty", "-m", "alta"), _git(uno, "push", "-q", "origin", "main")
    casas = [uno]
    for i in range(1, 5):
        casas.append(tmp_path / f"s{i}")
        subprocess.run(["git", "clone", "-q", remoto, casas[-1]], check=True, capture_output=True)
    _git(casas[1], "switch", "-qc", "claude/mi-sesion")
    with ThreadPoolExecutor(4) as ex:                                   # cuatro sesiones que arrancan a la vez
        r = list(ex.map(lambda d: alta.apartar(d, espera=2), casas[:4]))
    assert sum(ok for ok, _ in r) == 1
    gana = casas[[ok for ok, _ in r].index(True)]
    assert alta.apartar(gana, espera=0)[0]                               # repetirlo en la misma sesión no la detiene
    assert alta.apartar(casas[4], espera=0) == (False, r[[ok for ok, _ in r].index(False)][1])      # llega después: ocupado
    _git(gana, "commit", "-q", "--allow-empty", "-m", "Turno de Conclave: T1, primera lista"), _git(gana, "push", "-q", "origin", "HEAD")
    lista = subprocess.run(["git", "rev-parse", "HEAD"], cwd=gana, capture_output=True, text=True).stdout.strip()
    assert alta.apartar(gana, espera=0)[0]                               # entre emisoras renueva la marca
    _git(gana, "push", "-q", "origin", f"{lista}:main")                  # se integra la primera y el turno sigue ocupado
    assert not alta.apartar(casas[4], espera=0)[0] and alta.apartar(gana, espera=0)[0]
    _git(gana, "push", "-q", "origin", "HEAD:main")                      # al integrarse todo queda libre
    assert alta.apartar(casas[4], espera=0)[0]
    monkeypatch.setattr(alta, "APARTADO_HORAS", 0)                       # una sesión que murió no bloquea para siempre
    assert alta.apartar(gana, espera=0)[0]
