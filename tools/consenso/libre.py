"""Rondas de modelo libre (`modelo: libre` en ronda.yaml): Conclave fija los hechos y el formato de la entrega; cómo modelar es de la casa.

    rondas/<id>/<TICKER>/ficha.yaml                    hechos oficiales: meta, market, historical (Conclave)
    research/consenso/<id>/<TICKER>/entrega.yaml       estimados y valuación de la casa, en el formato común
    research/consenso/<id>/<TICKER>/modelo/            el modelo de la casa, en el formato que quiera (hoja de cálculo, código, texto)
    research/consenso/<id>/<TICKER>/notas.md           el reporte

El precio objetivo, el rendimiento y la recomendación no se escriben: se calculan aquí con los métodos y pesos de la entrega. Conclave
revisa que las cifras cuadren entre sí; no abre ni ejecuta el modelo de la casa.
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
import unicodedata
from pathlib import Path

import yaml

from tools.modelo import core

ENTREGA = 1
ANOS = 6                          # años estimados obligatorios si la ronda no dice otra cosa (`anos_estimados`)
MAX_ANOS = 15
MAX_ENTREGA = 200_000
MAX_MODELO = 10_000_000           # suma de los archivos de modelo/
MAX_ARCHIVOS = 60
PARA_AGENTES = ("claude.md", "claude.local.md", "agents.md", "gemini.md")
MAX_NIVELES = 20
MAX_NODOS = 20_000                # datos de un archivo ya expandidos: un texto corto puede repetir listas hasta llenar la memoria
ENFOQUES = ("bottom_up", "top_down", "mixto", "otro")
METODOS = {"dcf": "Flujo descontado", "ev_ebitda": "EV/EBITDA objetivo", "pe": "P/U objetivo", "suma_de_partes": "Suma de partes",
           "residual_income": "Ingreso residual", "pbv": "P/VL objetivo", "ddm": "Descuento de dividendos o distribuciones", "nav": "Valor neto de los activos",
           "affo_yield": "Rendimiento AFFO objetivo", "dividend_yield": "Rendimiento por dividendo objetivo", "escenarios": "Escenarios ponderados", "otro": "Otro"}
# clave: (obligatoria, qué es)
SERIES = {
    "corporativo": {
        "revenue": (True, "ingresos"), "ebitda": (True, "EBITDA, con la definición de insumos/datos_<ticker>.md"), "net_income": (True, "utilidad neta de la controladora"),
        "eps": (True, "utilidad por acción"), "dps": (True, "dividendo por acción pagado en el año"), "ebit": (False, "utilidad de operación"),
        "capex": (False, "inversión"), "net_debt": (False, "deuda neta al cierre"), "equity": (False, "capital contable de la controladora al cierre"),
        "roic": (False, "rendimiento sobre el capital invertido; 0.15 = 15%")},
    "banco": {
        "net_interest_income": (True, "margen financiero"), "net_income": (True, "utilidad neta de la controladora"), "eps": (True, "utilidad por acción"),
        "dps": (True, "dividendo por acción pagado en el año"), "equity": (True, "capital contable de la controladora al cierre"),
        "provisions": (False, "estimaciones preventivas, en positivo"), "loans": (False, "cartera total al cierre"), "deposits": (False, "captación al cierre"),
        "total_assets": (False, "activo total al cierre")},
    "fibra": {
        "total_revenue": (True, "ingresos totales"), "noi": (True, "NOI"), "ebitda": (True, "EBITDA, con la definición de insumos/datos_<ticker>.md"), "ffo": (True, "FFO de la controladora"),
        "ffo_per_cbfi": (True, "FFO por CBFI"), "distribution_per_cbfi": (True, "distribución en efectivo por CBFI"), "affo": (False, "AFFO"),
        "affo_per_cbfi": (False, "AFFO por CBFI"), "net_debt": (False, "deuda neta al cierre"), "equity": (False, "patrimonio de la controladora al cierre")},
}
POR_UNIDAD = {"corporativo": (("net_income", "eps"),), "banco": (("net_income", "eps"),), "fibra": (("ffo", "ffo_per_cbfi"), ("affo", "affo_per_cbfi"))}
VENTAS = {"corporativo": "revenue", "banco": "net_interest_income", "fibra": "total_revenue"}
DIVIDENDO = {"corporativo": "dps", "banco": "dps", "fibra": "distribution_per_cbfi"}
SUBTOTALES = {"corporativo": ("ebitda", "ebit"), "banco": (), "fibra": ("noi", "ebitda")}     # no pueden pasar de los ingresos
# nombre de la cifra en el envío (el mismo que usa el motor estándar)
EN_ENVIO = {"total_revenue": "revenue", "distribution_per_cbfi": "dpu"}
POSITIVAS = ("revenue", "net_interest_income", "total_revenue", "loans", "deposits", "total_assets")
NO_NEGATIVAS = ("dps", "distribution_per_cbfi", "capex", "provisions")


class ErrorEntrega(ValueError):
    """La entrega no se puede leer; el mensaje dice por qué."""


def es_libre(ronda: dict) -> bool:
    modo = ronda.get("modelo") or "estandar"
    if modo not in ("estandar", "libre"):
        raise ErrorEntrega(f"ronda.yaml: modelo debe ser 'estandar' o 'libre', no {str(modo)[:20]!r}")
    return modo == "libre"


def anos_de(ronda: dict, ficha: dict) -> list[int]:
    n = ronda.get("anos_estimados", ANOS)
    if type(n) is not int or not 1 <= n <= MAX_ANOS:
        raise ErrorEntrega(f"ronda.yaml: anos_estimados debe ser un entero de 1 a {MAX_ANOS}")
    y = int(ficha["historical"]["years"][-1])
    return [y + i for i in range(1, n + 1)]


def carpeta(casa: Path, ronda_id: str, ticker: str) -> Path:
    return casa / "research" / "consenso" / ronda_id / ticker


def leer_yaml(texto: str):
    """Como `yaml.safe_load`, con el contenido expandido acotado y sin claves de mezcla (`<<`): el archivo es de un tercero."""
    nivel = eventos = 0
    for ev in yaml.parse(texto, yaml.SafeLoader):       # primero la forma: lo muy anidado tarda mucho en armarse
        eventos += 1
        nivel += isinstance(ev, yaml.CollectionStartEvent) - isinstance(ev, yaml.CollectionEndEvent)
        if nivel > MAX_NIVELES or eventos > 2 * MAX_NODOS:
            raise ErrorEntrega("trae demasiados datos o niveles")
        if isinstance(ev, yaml.ScalarEvent):
            ev.value.encode("utf-8")                    # un carácter imposible se rechaza aquí y no al escribir la página
    lector = yaml.SafeLoader(texto)
    try:
        raiz = lector.get_single_node()
        if raiz is None:
            return None
        pila, n = [raiz], 0
        while pila:
            nodo = pila.pop()
            if isinstance(nodo, yaml.MappingNode):
                if any(k.tag == "tag:yaml.org,2002:merge" for k, _ in nodo.value):
                    raise ErrorEntrega("no uses claves de mezcla (<<)")
                hijos = [x for par in nodo.value for x in par]
            else:
                hijos = nodo.value if isinstance(nodo, yaml.SequenceNode) else []
            n += len(hijos)
            if n > MAX_NODOS:
                raise ErrorEntrega("trae demasiados datos o listas que se repiten")
            pila += hijos
        return lector.construct_document(raiz)
    finally:
        lector.dispose()


def leer(ruta: Path) -> dict:
    try:
        if ruta.is_symlink() or not ruta.is_file():
            raise ErrorEntrega("no es un archivo")
        if ruta.stat().st_size > MAX_ENTREGA:
            raise ErrorEntrega(f"pasa de {MAX_ENTREGA // 1000} KB")
        d = leer_yaml(ruta.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ErrorEntrega("no tiene la estructura esperada")
    except UnicodeError:
        raise ErrorEntrega(f"{ruta.name} no se puede leer: trae caracteres que no son válidos") from None
    except Exception as e:  # noqa: BLE001  (archivo de un tercero: PyYAML también lanza KeyError, AttributeError, RecursionError...)
        raise ErrorEntrega(f"{ruta.name} no se puede leer: {' '.join(str(e).split())[:200]}") from None
    return d


def dentro(casa: Path, ruta: Path) -> bool:
    """¿`ruta` está en la casa sin pasar por ningún enlace?"""
    try:
        partes = ruta.relative_to(casa).parts
    except ValueError:
        return False
    p = casa
    for x in partes:
        p = p / x
        if x == ".." or p.is_symlink():
            return False
    return True


# --------------------------------------------------------------------------- plantilla

def base(ronda: dict, ticker: str, ficha: dict) -> str:
    """`entrega.yaml` para llenar."""
    m, anos = ficha["meta"], anos_de(ronda, ficha)
    tipo, mon, pmon = m["model_type"], m["currency"], ficha["market"].get("price_currency", "MXN")
    vacia = "[" + ", ".join(["null"] * len(anos)) + "]"
    que_ebitda = f"insumos/datos_{ticker.lower()}.md"
    series = "".join(f"  {k}: {vacia if req else 'null'}   # {que.replace('insumos/datos_<ticker>.md', que_ebitda)}{'' if req else ' (opcional)'}\n" for k, (req, que) in SERIES[tipo].items())
    fx = f"""
# {pmon} por {mon} a la fecha de corte: lo elige tu casa. Solo se usa para los múltiplos de la página.
tipo_de_cambio: null
""" if mon != pmon else ""
    minor = f"""  # Opcionales, en millones de {mon}: solo ajustan el EV/EBITDA de la página. Sin ellos se usa lo que traiga la ficha.
  minoritario: null
  asociadas: null
""" if tipo == "corporativo" else ""
    return f"""# {ticker} - ENTREGA DE LA RONDA {ronda['id']} (corte {ronda['fecha_corte']}). Modelo libre: usa el método y las herramientas que quieras.
# Los hechos oficiales están en rondas/{ronda['id']}/{ticker}/ficha.yaml; las definiciones y las fuentes, en insumos/datos_{ticker.lower()}.md. Aquí van solo tus resultados.
# El precio objetivo, el rendimiento y la recomendación no se escriben: salen de tus métodos y pesos (`python -m tools.consenso verificar {ronda['id']}`).
entrega: {ENTREGA}
ticker: {ticker}

enfoque:
  tipo: null          # {' | '.join(ENFOQUES)}
  descripcion: null   # cómo armaste tus estimados, en una o dos frases
# Guarda tu modelo en la carpeta modelo/, junto a este archivo: hoja de cálculo, código o texto con el cálculo completo.
{fx}
# Millones de {mon}; las cifras por {'CBFI' if tipo == 'fibra' else 'acción'}, en {mon}. Los {len(anos)} primeros años son obligatorios; si agregas más, la página usa solo esos.
estimados:
  years: [{', '.join(map(str, anos))}]
{series}
valuacion:
  # Repite el bloque por cada método. `valor`: {pmon} por {'CBFI' if tipo == 'fibra' else 'acción'} a 12 meses del corte. Los pesos suman 1; con peso 0 queda como referencia.
  # metodo: {' | '.join(METODOS)}. Con «otro», agrega `nombre`.
  metodos:
    - metodo: null
      valor: null
      peso: null
      explicacion: null          # de dónde sale el valor, entre comillas
  dividendo_12m: null            # {pmon} por {'CBFI' if tipo == 'fibra' else 'acción'} que esperas en los 12 meses siguientes al corte; 0 si ninguno
{minor}  costo_capital:                 # en decimales (0.12 = 12%), en {mon}; deja null lo que tu método no use
    ke: null
    wacc: null
    crecimiento_terminal: null
"""


# --------------------------------------------------------------------------- revisión

def _num(v) -> float | None:
    """El número, o None si no lo es o su tamaño no es creíble (lo casi cero vuelve absurdos los múltiplos)."""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and (v == 0 or 1e-6 <= abs(v) < 1e13) else None


def _muestra(v) -> str:
    return repr(v[:20]) if isinstance(v, str) else str(v) if v is None or isinstance(v, (bool, float)) else type(v).__name__


def _texto(v) -> bool:
    return isinstance(v, str) and len(v.strip()) >= 20


def _slug(v) -> str:
    t = "".join(ch for ch in unicodedata.normalize("NFKD", str(v)) if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")[:40]


def _archivos(dir_modelo: Path) -> list[str]:
    if dir_modelo.is_symlink() or not dir_modelo.is_dir():
        return ["falta la carpeta modelo/ con tu modelo (hoja de cálculo, código o texto con el cálculo completo)"]
    total, n, utiles, todo = 0, 0, 0, 0
    for p in dir_modelo.rglob("*"):
        if p.is_symlink():
            return ["modelo/ no puede traer enlaces: copia los archivos"]
        if p.name.startswith(".") and p.name != ".gitkeep":
            return [f"modelo/ no puede traer archivos ni carpetas ocultos (los que empiezan con punto, como {p.name[:30]!r}): bórralos"]
        if p.name.lower() in PARA_AGENTES:
            return [f"modelo/ no puede traer {p.name}: es un nombre que las herramientas de IA leen como instrucciones; cámbialo"]
        if len(str(p.relative_to(dir_modelo))) > 200:
            return ["modelo/ trae rutas de más de 200 caracteres: acorta los nombres"]
        todo += 1
        if p.is_file():
            n += 1
            total += p.stat().st_size
            utiles += p.stat().st_size > 0 and p.name != ".gitkeep"
        if n > MAX_ARCHIVOS or todo > 4 * MAX_ARCHIVOS or total > MAX_MODELO:
            return [f"modelo/ pasa de {MAX_ARCHIVOS} archivos o de {MAX_MODELO // 1_000_000} MB: deja el modelo y sus insumos, sin copias ni documentos"]
    return [] if utiles else ["la carpeta modelo/ está vacía: guarda ahí tu modelo"]


def _estimados(e, tipo: str, anos: list[int], acciones: float) -> tuple[dict, list[str]]:
    """({serie: valores}, problemas)."""
    if not isinstance(e, dict):
        return {}, ["estimados: falta el bloque"]
    out, prob = {}, []
    ys = e.get("years")
    if not isinstance(ys, list) or any(type(y) is not int for y in ys) or not len(anos) <= len(ys) <= MAX_ANOS or ys != [anos[0] + i for i in range(len(ys))]:
        return {}, [f"estimados.years debe empezar con {anos[0]}-{anos[-1]}, seguidos"]
    out["years"] = ys
    sobran = [str(k)[:30] for k in e if k != "years" and k not in SERIES[tipo]]
    if sobran:
        prob.append(f"estimados: series que no son de este formato: {', '.join(sobran[:5])}")
    for k, (req, _) in SERIES[tipo].items():
        v = e.get(k)
        if not req and (v is None or (isinstance(v, list) and all(x is None for x in v))):
            continue
        nums = [_num(x) for x in v] if isinstance(v, list) else []
        if len(nums) != len(ys):
            prob.append(f"estimados.{k}: hacen falta {len(ys)} números, uno por año" + ("" if req else "; si no la usas, deja la serie en null"))
            continue
        if None in nums:
            i = nums.index(None)
            prob.append(f"estimados.{k}: el valor de {ys[i]} no es un número válido ({_muestra(v[i])})" + ("" if req else "; si no usas la serie, déjala toda en null"))
            continue
        if k in POSITIVAS and min(nums) <= 0:
            prob.append(f"estimados.{k}: debe ser mayor que cero")
        if k in NO_NEGATIVAS and min(nums) < 0:
            prob.append(f"estimados.{k}: va en positivo")
        if k == "roic" and max(map(abs, nums)) > 3:
            prob.append("estimados.roic: va en decimales (0.15 = 15%)")
        out[k] = nums
    ventas = out.get(VENTAS[tipo])
    for k in SUBTOTALES[tipo]:
        if ventas and k in out and any(x > v for x, v in zip(out[k], ventas)):
            prob.append(f"estimados.{k}: es mayor que los ingresos en algún año")
    for total, unidad in POR_UNIDAD[tipo]:
        for y, a, b in zip(ys, out.get(total, []), out.get(unidad, [])):
            if abs(a / acciones - b) > 0.01 and (a * b <= 0 or not 1 / 3 <= a / b / acciones <= 3):
                prob.append(f"estimados.{unidad}: en {y} no corresponde a {total} entre unas {acciones:,.0f} millones de acciones; revisa unidades y moneda")
                break
    return out, prob


def _valuacion(v, pmon: str) -> tuple[dict, list[str]]:
    if not isinstance(v, dict):
        return {}, ["valuacion: falta el bloque"]
    prob, metodos, ms = [], {}, v.get("metodos")
    if not isinstance(ms, list) or not ms or len(ms) > 10:
        return {}, ["valuacion.metodos: hace falta entre uno y diez métodos"]
    for i, m in enumerate(ms, 1):
        m = m if isinstance(m, dict) else {}
        clave, valor, peso = m.get("metodo"), _num(m.get("valor")), _num(m.get("peso"))
        if not isinstance(clave, str) or clave not in METODOS:
            prob.append(f"valuacion.metodos, renglón {i}: metodo debe ser uno de {', '.join(METODOS)}")
            continue
        if set(m) - {"metodo", "nombre", "valor", "peso", "explicacion"}:
            prob.append(f"valuacion.metodos, renglón {i}: hay campos de más; si tu explicación lleva comas o dos puntos, ponla entre comillas")
        nombre = m["nombre"].strip()[:60] if isinstance(m.get("nombre"), str) else ""
        if clave == "otro":
            if not _slug(nombre) or not re.fullmatch(r"[\w .,/()+%-]+", nombre):
                prob.append(f"valuacion.metodos, renglón {i}: con «otro» hace falta `nombre`, en una línea y sin signos raros")
                continue
            clave = "otro_" + _slug(nombre)
        if clave in metodos:
            prob.append(f"valuacion.metodos: {clave} está repetido; junta los renglones o usa «otro» con nombre")
            continue
        if valor is None or (valor < 0 and peso != 0):
            prob.append(f"valuacion.metodos, {clave}: `valor` debe ser {pmon} por acción, cero o más (negativo, solo con peso 0)")
        if peso is None or not 0 <= peso <= 1:
            prob.append(f"valuacion.metodos, {clave}: `peso` va de 0 a 1")
        if not _texto(m.get("explicacion")):
            prob.append(f"valuacion.metodos, {clave}: `explicacion` falta o es muy corta (de dónde sale el valor, mínimo 20 caracteres)")
        metodos[clave] = (valor or 0.0, peso or 0.0, METODOS.get(clave, nombre))
    suma = sum(p for _, p, _ in metodos.values())
    if not prob and abs(suma - 1) > 0.001:
        prob.append(f"valuacion.metodos: los pesos suman {suma:.3f} y deben sumar 1")
    po = sum(x * p for x, p, _ in metodos.values())
    if not prob and po <= 0:
        prob.append("valuacion.metodos: el precio objetivo sale en cero")
    div = _num(v.get("dividendo_12m"))
    if div is None or div < 0:
        prob.append(f"valuacion.dividendo_12m: hace falta un número en {pmon} por acción (0 si no esperas dividendo)")
    ajustes = {k: _num(v.get(k)) for k in ("minoritario", "asociadas")}
    for k, x in ajustes.items():
        if v.get(k) is not None and x is None:
            prob.append(f"valuacion.{k}: debe ser un número")
    cc = v.get("costo_capital") or {}
    cc = cc if isinstance(cc, dict) else {}
    tasas = {k: _num(cc.get(k)) for k in ("ke", "wacc", "crecimiento_terminal")}
    for k, x in tasas.items():
        if cc.get(k) is not None and (x is None or not (0 < x < 0.6 if k != "crecimiento_terminal" else -0.2 < x < 0.2)):
            prob.append(f"valuacion.costo_capital.{k}: va en decimales (0.12 = 12%)")
    usa = {k for k, (_, p, _) in metodos.items() if p > 0}
    if usa & {"dcf"} and (tasas["wacc"] is None and tasas["ke"] is None):
        prob.append("valuacion.costo_capital: con flujo descontado hace falta ke o wacc")
    if usa & {"residual_income", "ddm"} and tasas["ke"] is None:
        prob.append("valuacion.costo_capital.ke: hace falta con ingreso residual o descuento de dividendos")
    return {"metodos": metodos, "po": po, "dividendo": div or 0.0, **ajustes, **tasas}, prob


def revisar_entrega(ruta: Path, ronda: dict, ficha: dict, calificaciones: dict, analista: str | None = None) -> tuple[list[str], dict | None]:
    """(problemas, resumen). El resumen tiene la misma forma que el del motor estándar; es None si las cifras no bastan para calcularlo."""
    try:
        e = leer(ruta)
        anos = anos_de(ronda, ficha)
    except ErrorEntrega as x:
        return [str(x)], None
    meta, mk = ficha["meta"], ficha["market"]
    tipo, pmon = meta["model_type"], mk.get("price_currency", "MXN")
    prob = []
    if e.get("entrega") != ENTREGA:
        prob.append(f"entrega.yaml: `entrega` debe ser {ENTREGA}")
    if e.get("ticker") != meta["ticker"]:
        prob.append(f"entrega.yaml: `ticker` debe ser {meta['ticker']}")
    enf = e.get("enfoque") if isinstance(e.get("enfoque"), dict) else {}
    if not isinstance(enf.get("tipo"), str) or enf["tipo"] not in ENFOQUES:
        prob.append(f"enfoque.tipo debe ser uno de {', '.join(ENFOQUES)}")
    if set(enf) - {"tipo", "descripcion"}:
        prob.append("enfoque: hay campos de más; si tu descripción lleva comas o dos puntos, ponla entre comillas")
    if not _texto(enf.get("descripcion")):
        prob.append("enfoque.descripcion falta o es muy corta: di cómo armaste tus estimados (mínimo 20 caracteres)")
    prob += _archivos(ruta.parent / "modelo")
    est, p1 = _estimados(e.get("estimados"), tipo, anos, float(mk["shares_outstanding"]))
    val, p2 = _valuacion(e.get("valuacion"), pmon)
    fx = 1.0
    if meta["currency"] != pmon:
        fx = _num(e.get("tipo_de_cambio"))
        if fx is None or fx <= 0:
            p2.append(f"tipo_de_cambio: hacen falta los {pmon} por {meta['currency']} que usaste al corte")
    if tipo == "corporativo" and fx and "minoritario" in val:
        tope = 5 * float(mk["price"]) * float(mk["shares_outstanding"]) / fx
        p2 += [f"valuacion.{k}: debe ir en millones de {meta['currency']}, en positivo; el valor no es creíble para el tamaño de la emisora"
               for k in ("minoritario", "asociadas") if val[k] is not None and not 0 <= val[k] <= tope]
    if p1 or p2:
        return prob + p1 + p2, None
    return prob, _resumen(est, val, fx, enf, ficha, ronda, calificaciones, analista)


# --------------------------------------------------------------------------- resumen con la forma del motor

def _div(a, b):
    return None if a is None or b is None or b == 0 else a / b


def _ntm(v: dict[int, float], d: dt.date, mes: int) -> float | None:
    """Doce meses siguientes a `d`, con la regla del motor. Se calcula aquí para no depender de la versión del motor de cada casa."""
    y = d.year if d.month <= mes else d.year + 1
    fin = dt.date(y, mes, calendar.monthrange(y, mes)[1])
    f = max(0.0, min(1.0, (fin - d).days / 365.0))
    a, b = v.get(y), v.get(y + 1)
    return None if a is None or b is None else f * a + (1 - f) * b


def _resta(a: list | None, b: list | None) -> list | None:
    return None if a is None or b is None else [None if None in (x, y) else x - y for x, y in zip(a, b)]


def _historia(h: dict, tipo: str) -> dict[str, list]:
    """Las series del formato, en los años reportados."""
    n = len(h["years"])
    def s(k):
        return h.get(k) or [None] * n
    out = {k: list(s(k)) for k in SERIES[tipo] if k in h}
    if tipo != "banco":
        out["net_debt"] = _resta(s("total_debt"), s("cash"))
    if tipo == "corporativo":
        out["ebit"] = _resta(s("ebitda"), s("d_and_a"))
        out["roic"] = _roic(h, out["ebit"])
    if tipo == "fibra":
        out["ffo"] = _resta(_resta(s("ebitda"), s("net_interest_expense")), h.get("minority_ffo") or [0] * n)
        out["affo"] = _resta(out["ffo"], s("maintenance_capex"))
        out["ffo_per_cbfi"] = [_div(a, b) for a, b in zip(out["ffo"], s("cbfis"))]
        out["affo_per_cbfi"] = [_div(a, b) for a, b in zip(out["affo"], s("cbfis"))]
    else:
        out["eps"] = [_div(a, b) for a, b in zip(s("net_income"), s("shares"))]
    return out


def _roic(h: dict, ebit: list) -> list:
    """ROIC histórico con la definición del motor estándar: NOPAT entre el capital invertido promedio."""
    n = len(ebit)
    def s(k):
        return h.get(k) or [None] * n
    ult = [s(k)[-1] for k in ("equity", "total_debt", "cash", "net_working_capital", "net_ppe")]
    if None in ult:
        return [None] * n
    otros = ult[0] + (s("minority_equity")[-1] or 0) + ult[1] - ult[2] - ult[3] - ult[4]
    ic = [None if None in (a, b) else a + b + otros for a, b in zip(s("net_working_capital"), s("net_ppe"))]
    nopat = []
    for e, i, o, t in zip(ebit, s("net_interest_expense"), s("other_income"), s("tax")):
        antes = None if None in (e, i) else e - i + (o or 0)
        nopat.append(None if t is None or antes is None or antes <= 0 else e * (1 - min(max(t / antes, 0.0), 0.5)))
    return _sobre_promedio(nopat, ic)


def _sobre_promedio(num: list, den: list) -> list:
    return [None] + [_div(a, None if None in (x, y) else (x + y) / 2) for a, x, y in zip(num[1:], den, den[1:])] if num else []


def _resumen(est: dict, val: dict, fx: float, enf: dict, ficha: dict, ronda: dict, umbrales: dict, analista: str | None) -> dict:
    meta, mk, h = ficha["meta"], ficha["market"], ficha["historical"]
    tipo, precio, acc = meta["model_type"], float(mk["price"]), float(mk["shares_outstanding"])
    d, mes = dt.date.fromisoformat(str(mk["price_date"])), meta.get("fiscal_year_end_month") or 12
    n_e = len(anos_de(ronda, ficha))          # los años de más se quedan en la entrega: la media de la página pide a todas las casas
    est = {k: v[:n_e] for k, v in est.items()}
    hist, ys = _historia(h, tipo), est["years"]
    n_h, vacio = len(h["years"]), [None] * len(ys)
    s = {k: (hist.get(k) or [None] * n_h) + (est.get(k) or vacio) for k in SERIES[tipo]}
    years = [int(y) for y in h["years"]] + ys
    ano = {k: dict(zip(years, v)) for k, v in s.items()}
    pm, ventas = precio / fx, s[VENTAS[tipo]]
    crec = [None] + [_div(b, a) - 1 if _div(b, a) is not None else None for a, b in zip(ventas, ventas[1:])]
    dps = s[DIVIDENDO[tipo]]
    po = round(val["po"], 2)
    upside, rd = po / precio - 1, val["dividendo"] / precio
    rte = upside + rd
    rating = "COMPRA" if rte >= umbrales["compra_min_rendimiento"] else "VENTA" if rte < umbrales["venta_max_rendimiento"] else "MANTENER"
    r = {"ticker": meta["ticker"], "name": meta.get("name") or meta["ticker"], "sector": meta["sector"], "model_type": tipo, "analyst": analista,
         "currency": meta["currency"], "price_currency": mk.get("price_currency", "MXN"), "units": meta["units"], "last_update": str(ronda["fecha_corte"]),
         "price": precio, "price_date": str(mk["price_date"]), "fair_value_today": None, "target_price": po,
         "target_date": (d + dt.timedelta(days=365)).isoformat(), "upside": upside,
         "dividend_yield_ntm": rd, "expected_total_return": rte, "rating": rating, "cost_of_equity": val["ke"], "wacc": val["wacc"],
         "terminal_growth": val["crecimiento_terminal"], "target_by_method": {k: x for k, (x, _, _) in val["metodos"].items()},
         "weights": {k: p for k, (_, p, _) in val["metodos"].items()}, "market_cap": precio * acc,
         "estimates": {str(y): {EN_ENVIO.get(k, k): est[k][i] for k in SERIES[tipo] if k in est} for i, y in enumerate(ys)},
         "enfoque": {"tipo": enf.get("tipo"), "descripcion": (enf["descripcion"] if isinstance(enf.get("descripcion"), str) else "")[:1000]},
         "etiquetas_metodos": {k: nom for k, (_, _, nom) in val["metodos"].items()}}
    if meta.get("country") not in (None, "MX"):
        r["country"] = meta["country"]
    if mes != 12:
        r["fiscal_year_end_month"] = mes
    equity = s["equity"]
    if tipo == "fibra":
        uds = list(h["cbfis"]) + [_div(a, b) for a, b in zip(est["ffo"], est["ffo_per_cbfi"])]
        nav = [_div(a, b) for a, b in zip(equity, uds)]
        r |= {"p_ffo_ntm": _div(pm, _ntm(ano["ffo_per_cbfi"], d, mes)), "affo_yield_ntm": _div(_ntm(ano["affo_per_cbfi"], d, mes), pm),
              "ltv_last": _div(h["total_debt"][-1], h["total_debt"][-1] + h["equity"][-1] + ((h.get("minority_equity") or [0])[-1] or 0))}
        hojas = {"Resultados": {"Ingresos totales": ventas, "Crecimiento": crec, "NOI": s["noi"], "EBITDA": s["ebitda"], "FFO atribuible": s["ffo"], "AFFO": s["affo"],
                                "FFO por CBFI": s["ffo_per_cbfi"], "AFFO por CBFI": s["affo_per_cbfi"], "Distribución por CBFI": dps},
                 "Balance": {"Deuda neta": s["net_debt"], "Patrimonio controladora": equity, "Net debt / EBITDA": [_div(a, b) for a, b in zip(s["net_debt"], s["ebitda"])]},
                 "Ratios": {"P/FFO": [_div(pm, x) for x in s["ffo_per_cbfi"]], "AFFO / NAV contable": _sobre_promedio(s["affo_per_cbfi"], nav),
                            "Precio / NAV contable": [_div(pm, x) for x in nav]}}
    else:
        roe = _sobre_promedio(s["net_income"], equity)
        r |= {"pe_ntm": _div(pm, _ntm(ano["eps"], d, mes)), "roe_next": roe[n_h] if len(roe) > n_h else None}
        a, b = s["eps"][n_h - 1], est["eps"][4] if len(ys) > 4 else None
        if a and b and a > 0 and b > 0:
            r["eps_cagr_5y"] = (b / a) ** 0.2 - 1
        hojas = {"Resultados": {"Utilidad neta controladora": s["net_income"], "UPA": s["eps"], "DPA": dps},
                 "Ratios": {"ROE": roe, "P/U": [_div(pm, x) if x and x > 0 else None for x in s["eps"]]}}
        if tipo == "corporativo":
            minor = next((x for x in (val["minoritario"], mk.get("minority_interest"), (h.get("minority_equity") or [0])[-1]) if x is not None), 0)
            asoc = next((x for x in (val["asociadas"], mk.get("investments_associates")) if x is not None), 0)
            ev = pm * acc + float(mk["net_debt"]) + minor - asoc + (mk.get("hybrid_capital") or 0)
            r |= {"ev_ebitda_ntm": _div(ev, _ntm(ano["ebitda"], d, mes)), "net_debt_ebitda_last": _div(s["net_debt"][n_h - 1], s["ebitda"][n_h - 1])}
            hojas["Resultados"] = {"Ingresos": ventas, "Crecimiento": crec, "EBITDA": s["ebitda"], "Margen EBITDA": [_div(x, v) for x, v in zip(s["ebitda"], ventas)],
                                   "EBIT": s["ebit"]} | hojas["Resultados"]
            hojas["Balance"] = {"Deuda neta": s["net_debt"], "Capital contable controladora": equity,
                                "Net debt / EBITDA": [_div(x, y) for x, y in zip(s["net_debt"], s["ebitda"])]}
            hojas["Flujo"] = {"Capex": s["capex"]}
            hojas["Ratios"] |= {"VE/EBITDA": [_div(ev, x) for x in s["ebitda"]], "ROIC (NOPAT / capital invertido)": s["roic"]}
        else:
            r["pbv_current"] = _div(pm * acc, float(mk["book_equity"]))
            hojas["Resultados"] = {"Margen financiero": ventas, "Estimaciones preventivas": s["provisions"]} | hojas["Resultados"]
            hojas["Balance"] = {"Cartera de crédito": s["loans"], "Captación": s["deposits"], "Activos totales": s["total_assets"], "Capital contable": equity}
            hojas["Ratios"] |= {"ROA": _sobre_promedio(s["net_income"], s["total_assets"]), "P/VL": [_div(pm * acc, x) for x in equity]}
    filas = {n: [[n if n == "Balance" else "Flujo de efectivo", "seccion", False, 0]] + [[k, "x" if k.endswith("/ EBITDA") else "num", False, 0] for k in hojas[n]]
             for n in ("Balance", "Flujo") if n in hojas}
    r["series"] = {"years": [f"{y}A" for y in years[:n_h]] + [f"{y}E" for y in ys], "n_hist": n_h, "sheets": hojas, "filas": filas,
                   "sin_ancla": True}          # sin capital contable estimado, las demás líneas del balance sí se muestran
    dps_ntm = _ntm(ano[DIVIDENDO[tipo]], d, mes)
    r["warnings"] = _alertas(r, s, n_h, tipo, acc, val["dividendo"], None if dps_ntm is None else dps_ntm * fx)
    return r


def _alertas(r: dict, s: dict, n: int, tipo: str, acciones: float, dividendo: float, dps_ntm: float | None) -> list[str]:
    """Cifras que merecen otra mirada. No rechazan la entrega."""
    out, v = [], s[VENTAS[tipo]]
    if v[n - 1] and not 0.5 <= v[n] / v[n - 1] <= 2:
        out.append(f"los ingresos cambian {v[n] / v[n - 1] - 1:+.0%} en el primer año estimado")
    if tipo != "banco" and v[n - 1] and s["ebitda"][n - 1] and abs(s["ebitda"][n] / v[n] - s["ebitda"][n - 1] / v[n - 1]) > 0.15:
        out.append("el margen EBITDA cambia más de 15 puntos en el primer año estimado")
    if not 1 / 3 <= r["target_price"] / r["price"] <= 3:
        out.append("el precio objetivo está muy lejos del precio: confirma moneda y unidades")
    g = r["terminal_growth"]
    for k, nombre in (("cost_of_equity", "Ke"), ("wacc", "WACC")):
        if g is not None and r[k] is not None and g >= r[k]:
            out.append(f"el crecimiento terminal es igual o mayor que el {nombre}")
    if dps_ntm is not None and (dividendo > 0 or dps_ntm > 0) and not (dps_ntm > 0 and 0.25 <= dividendo / dps_ntm <= 4):
        out.append(f"dividendo_12m ({dividendo:.2f}) no se parece a los dividendos estimados de esos 12 meses ({dps_ntm:.2f}): confirma moneda, unidades y tipo de cambio")
    for k, nombre in (("pe_ntm", "P/U"), ("p_ffo_ntm", "P/FFO"), ("ev_ebitda_ntm", "VE/EBITDA")):
        if (x := r.get(k)) is not None and not 1 <= x <= 100 and (x > 0 or (k == "ev_ebitda_ntm" and min(s["ebitda"][n:n + 2]) > 0)):
            out.append(f"el {nombre} de los próximos 12 meses sale en {x:,.1f} veces: confirma unidades y tipo de cambio")
    for total, unidad in POR_UNIDAD[tipo]:
        a, b = s[total][n], s[unidad][n]
        if a and b and abs(a / acciones - b) > 0.01 and not 0.75 <= a / b / acciones <= 1.25:
            out.append(f"{unidad} del primer año estimado difiere más de 25% de {total} entre las acciones al corte")
    if tipo == "corporativo" and any(x is not None and y is not None and x > y for x, y in zip(s["ebit"][n:], s["ebitda"][n:])):
        out.append("la utilidad de operación es mayor que el EBITDA en algún año estimado")
    return out


# --------------------------------------------------------------------------- puente opcional con el motor estándar

FILAS_MOTOR = {     # serie de la entrega: (hoja, fila) del motor
    "corporativo": {"revenue": ("Resultados", "Ingresos"), "ebitda": ("Resultados", "EBITDA"), "net_income": ("Resultados", "Utilidad neta controladora"),
                    "eps": ("Resultados", "UPA"), "dps": ("Resultados", "DPA"), "ebit": ("Resultados", "EBIT"), "capex": ("Flujo", "Capex"),
                    "net_debt": ("Balance", "Deuda neta"), "equity": ("Balance", "Capital contable controladora"),
                    "roic": ("Ratios", "ROIC (NOPAT / capital invertido)")},
    "banco": {"net_interest_income": ("Resultados", "Margen financiero"), "net_income": ("Resultados", "Utilidad neta controladora"), "eps": ("Resultados", "UPA"),
              "dps": ("Resultados", "DPA"), "equity": ("Balance", "Capital contable"), "provisions": ("Resultados", "Estimaciones preventivas"),
              "loans": ("Balance", "Cartera de crédito"), "deposits": ("Balance", "Captación"), "total_assets": ("Balance", "Activos totales")},
    "fibra": {"total_revenue": ("Resultados", "Ingresos totales"), "noi": ("Resultados", "NOI"), "ebitda": ("Resultados", "EBITDA"), "ffo": ("Resultados", "FFO atribuible"),
              "ffo_per_cbfi": ("Resultados", "FFO por CBFI"), "distribution_per_cbfi": ("Resultados", "Distribución por CBFI"), "affo": ("Resultados", "AFFO"),
              "affo_per_cbfi": ("Resultados", "AFFO por CBFI"), "equity": ("Balance", "Patrimonio controladora")},
}
PLANTILLAS = Path(core.__file__).parent / "plantillas"


def modelo_estandar(ronda: dict, ficha: dict) -> str:
    """`modelo.yaml` del motor estándar con los hechos de la ficha y los supuestos en null, para la casa que lo quiera usar."""
    tipo, n = ficha["meta"]["model_type"], len(anos_de(ronda, ficha))
    meta = dict(ficha["meta"]) | {"projection_years": n, "analyst": None, "last_update": ronda["fecha_corte"]}
    mk = dict(ficha["market"]) | {"dividends_ntm_per_share": None}
    if tipo == "corporativo":
        for k in ("minority_interest", "investments_associates"):
            mk.setdefault(k, None)
    t = (PLANTILLAS / f"{tipo}.yaml").read_text(encoding="utf-8")
    juicio = t[t.index("\nassumptions:"):].replace("[null, null, null, null, null]", "[" + ", ".join(["null"] * n) + "]")
    if meta["currency"] != mk.get("price_currency", "MXN"):
        juicio = juicio.replace("  # fx_spot: macro            # solo si currency != price_currency\n  # fx_12m: macro\n", "")
        juicio = juicio.replace("  terminal_growth: null", "  fx_spot: null               # tipo de cambio al corte\n  fx_12m: null                # a 12 meses; convierte el precio objetivo\n  terminal_growth: null", 1)
    juicio = juicio.replace("# si es null se usa el ROE del último año proyectado", "# borra este renglón para usar el ROE del último año proyectado")
    hechos = yaml.safe_dump({"meta": meta, "market": mk, "historical": ficha["historical"]}, allow_unicode=True, sort_keys=False, width=200)
    hechos = hechos.replace("  dividends_ntm_per_share: null\n", f"  dividends_ntm_per_share: null   # {meta['currency']} por {'CBFI' if tipo == 'fibra' else 'acción'}, "
                            "de los 12 meses siguientes al corte; null = prorrateo de los proyectados\n")
    return ("# Motor estándar de Conclave: OPCIONAL. Llena los null y pasa el resultado a entrega.yaml con `python -m tools.consenso convertir`.\n"
            + hechos + juicio)


def desde_motor(res, modelo: dict, ficha: dict, ronda: dict, previa: dict | None, fx: float | None) -> dict:
    """Entrega armada con el resultado del motor. Conserva el enfoque y las explicaciones que la casa ya haya escrito."""
    from tools.modelo.salidas import Row

    r, tipo, anos = res.summary, ficha["meta"]["model_type"], anos_de(ronda, ficha)
    hojas = {n: {i.label.strip(): i.values for i in filas if isinstance(i, Row)} for n, filas in res.sheets.items()}
    n_h = len(res.hist_years)
    if list(res.proj_years)[:len(anos)] != anos:
        raise ErrorEntrega(f"el modelo debe proyectar {anos[0]}-{anos[-1]}")
    previa = previa or {}
    expl = {m.get("metodo"): m.get("explicacion") for m in ((previa.get("valuacion") or {}).get("metodos") or []) if isinstance(m, dict)}
    est = {"years": [int(y) for y in res.proj_years]}
    for k, (hoja, fila) in FILAS_MOTOR[tipo].items():
        v = hojas[hoja][fila][n_h:]
        if k in ("capex", "provisions"):
            v = [None if x is None else abs(x) for x in v]
        est[k] = [None if x is None else float(f"{x:.8g}") for x in v]
    if tipo == "fibra":
        est["net_debt"] = [float(f"{a - b:.8g}") for a, b in zip(hojas["Balance"]["Deuda total"][n_h:], hojas["Balance"]["Caja"][n_h:])]
    pesos = dict(r["weights"])
    out = {"entrega": ENTREGA, "ticker": ficha["meta"]["ticker"], "enfoque": previa.get("enfoque") or {"tipo": None, "descripcion": None}}
    if fx is not None:
        out["tipo_de_cambio"] = fx
    out["estimados"] = est
    out["valuacion"] = {"metodos": [{"metodo": k, "valor": float(f"{v:.8g}"), "peso": pesos.get(k) or 0, "explicacion": expl.get(k)} for k, v in r["target_by_method"].items()],
                        "dividendo_12m": float(f"{(r['dividend_yield_ntm'] or 0) * r['price']:.8g}"),
                        "costo_capital": {"ke": r["cost_of_equity"], "wacc": r.get("wacc"), "crecimiento_terminal": r["terminal_growth"]}}
    if tipo == "corporativo":
        out["valuacion"] |= {"minoritario": modelo["market"].get("minority_interest"), "asociadas": modelo["market"].get("investments_associates")}
    return out


def texto_entrega(e: dict, titulo: str) -> str:
    """`entrega.yaml` legible: las series en un renglón y la valuación en bloque, para poder completarla a mano."""
    def bloque(d, fluido):
        return yaml.safe_dump(d, allow_unicode=True, sort_keys=False, width=180, default_flow_style=fluido)
    cabeza = ("entrega", "ticker", "enfoque")
    return titulo + bloque({k: e[k] for k in cabeza}, False) + bloque({k: v for k, v in e.items() if k not in (*cabeza, "valuacion")}, None) + bloque({"valuacion": e["valuacion"]}, False)


def reemplazos(previa: dict, nueva: dict) -> list[str]:
    """Métodos y pesos que la casa había puesto a mano y `convertir` va a cambiar."""
    def pesos(e):
        ms = (e.get("valuacion") or {}).get("metodos") if isinstance(e.get("valuacion"), dict) else None
        return {str(m.get("metodo")): m.get("peso") for m in ms or [] if isinstance(m, dict) and m.get("valor") is not None} if isinstance(ms, list) else {}
    a, b = pesos(previa), pesos(nueva)
    out = [f"se quitó el método {k[:40]}, que no está en modelo.yaml" for k in a if k not in b]
    if any(k in b and isinstance(a[k], (int, float)) and abs(a[k] - b[k]) > 1e-6 for k in a):
        out.append("los pesos volvieron a los de modelo.yaml")
    return out
