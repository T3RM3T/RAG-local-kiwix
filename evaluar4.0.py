"""
evaluar.py — Banco de pruebas para comparar configuraciones del agente.

Uso:
  python evaluar.py                               # todas las variantes, 1 repetición
  python evaluar.py --variantes base,sin_foco     # solo esas variantes
  python evaluar.py --rep 3                       # promedia 3 corridas (temperatura > 0)
  python evaluar.py --casos tesla,hierro -v       # solo esos casos, mostrando respuestas

Qué mide por turno:
  accion   ¿decidió bien entre BUSCAR y DIRECTO?
  claves   ¿la respuesta contiene los datos esperados? (o admite no saber, en el caso inexistente)
  idioma   ¿sin caracteres chinos/japoneses?
  fallo    DECISION | RETRIEVAL (el dato no estaba en el contexto de Kiwix)
           | GENERACION (estaba en el contexto pero el modelo no lo usó) | ALUCINACION

Separar RETRIEVAL de GENERACION te dice dónde tocar:
  RETRIEVAL  -> kiwix_client.py / el término que genera la decisión
  GENERACION -> prompts, temperatura, tamaño del contexto, thinking
"""

import argparse
import json
import re
import statistics
import time
import unicodedata

import agent

_EJECUTAR_ORIGINAL = agent.ejecutar_recuperacion_kiwix
_DECIDIR_ORIGINAL = agent._decidir
REG = {}          # registro del turno en curso
ACTUAL = {}       # overrides de la variante en curso


# ------------------------------------------------------------------ casos
def T(q, claves=None, accion="buscar", no_sabe=False):
    """claves = lista de grupos; cada grupo es una lista de alternativas (basta una por grupo)."""
    return dict(q=q, claves=claves or [], accion=accion, no_sabe=no_sabe)


CASOS = {
    "francia": [T("¿Cuál es la capital de Francia?", [["parís", "paris"]])],
    "tesla": [
        T("¿Quién fue Nikola Tesla?", [["inventor", "ingeniero"]]),
        T("¿y dónde nació?", [["smiljan", "croacia"]]),
        T("¿en qué año murió?", [["1943"]]),
    ],
    "quijote": [T("¿Quién escribió Don Quijote de la Mancha?", [["cervantes"]])],
    "ww1": [T("¿En qué año comenzó la Primera Guerra Mundial?", [["1914"]])],
    "bolivar": [
        T("¿Dónde nació Simón Bolívar?", [["caracas"]]),
        T("¿y cuándo murió?", [["1830"]]),
    ],
    "fotosintesis": [T("¿Qué es la fotosíntesis?",
                       [["luz", "lumin", "sol"],
                        ["carbohidrato", "glucosa", "azúcar", "azucar", "materia org", "energía quím", "energia quim"]])],
    "jupiter": [T("¿Cuál es el planeta más grande del sistema solar?", [["júpiter", "jupiter"]])],
    "huascaran": [T("¿Cuál es la montaña más alta del Perú?", [["huascarán", "huascaran"]])],
    "tupac": [T("¿En qué año fue la rebelión de Túpac Amaru II?", [["1780"]])],
    "hierro": [T("¿Qué elemento químico tiene número atómico 26?", [["hierro"]])],
    "monalisa": [
        T("¿Quién pintó la Mona Lisa?", [["leonardo"]]),
        T("¿y dónde está expuesta?", [["louvre"]]),
    ],
    "revolucion": [T("Oye, ¿podrías explicarme por favor qué fue la Revolución francesa y cuándo empezó?", [["1789"]])],
    "adn": [T("Explícame qué es el ADN", [["desoxirribonucleico"]])],
    "mundial78": [T("¿Quién ganó el Mundial de fútbol de 1978?", [["argentina"]])],
    "huesos": [T("¿Cuántos huesos tiene el cuerpo humano adulto?", [["206", "doscientos seis"]])],
    "einstein": [
        T("¿Quién fue Albert Einstein?", [["físic", "fisic"], ["relatividad"]]),
        T("¿Qué premio ganó?", [["nobel"]]),            # seguimiento sin "y" ni pronombre
    ],
    "mitocondria": [T("¿Qué es la mitocondria?", [["célula", "celula"], ["energía", "energia", "atp"]])],
    "australia": [T("¿Cuál es la capital de Australia?", [["canberra"]])],
    "vangogh": [T("¿Quién pintó La noche estrellada?", [["van gogh"]])],
    "luna": [T("¿En qué año llegó el ser humano a la Luna?", [["1969"]])],
    "pacifico": [T("¿Cuál es el océano más grande?", [["pacífico", "pacifico"]])],
    "rusia": [T("¿Cuál es el país más grande del mundo?", [["rusia"]])],
    "guepardo": [T("¿Cuál es el animal terrestre más rápido?", [["guepardo", "chita"]])],
    "washington": [T("¿Quién fue el primer presidente de Estados Unidos?", [["washington"]])],
    "hola_pregunta": [T("Hola, ¿quién fue Gandhi?", [["india", "indio"]])],   # saludo + pregunta real: NO es charla
    "inexistente": [T("Háblame de la dinastía Zorbatrón de Quelmar", no_sabe=True)],
    "saludo": [T("Hola, ¿cómo estás?", accion="directo")],
    "despedida": [T("Gracias, eso es todo", accion="directo")],
    "buenosdias": [T("Buenos días", accion="directo")],
}

# ------------------------------------------------------------------ variantes
# Las claves son atributos de agent.py. Las que empiezan por "@" las interpreta este script.
VARIANTES = {
    "base": {},
    "sin_gramatica": {"USAR_GRAMATICA": False},
    "sin_foco": {"@ignorar_foco": True},
    "con_reintentos": {"USAR_REINTENTOS": True},    # autocomprobación por cobertura (apagada por defecto)
    "conocimiento": {"PROMPT_RESPUESTA_BUSQUEDA": agent.PROMPT_RESPUESTA_CONOCIMIENTO},      # mide cuánto aporta el parámetro foco
    "temp_baja": {"PARAMS_RESPUESTA": {**agent.PARAMS_RESPUESTA, "temperature": 0.3}},
    "ctx_corto": {"MAX_CONTEXTO_CHARS": 4000},
    "thinking": {                              # razonamiento activado en la respuesta
        "_no_think": lambda t: t,
        "PARAMS_RESPUESTA": dict(temperature=0.6, top_p=0.95, top_k=20,
                                 presence_penalty=1.0, max_tokens=2500),
    },
}

DEFECTO = ["base", "sin_foco", "ctx_corto", "con_reintentos", "conocimiento"]

# ------------------------------------------------------------------ evaluación
def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.casefold())
    return "".join(c for c in t if not unicodedata.combining(c))


def cumple(texto: str, grupos) -> bool:
    n = norm(texto)
    return all(any(norm(a) in n for a in g) for g in grupos)


RE_CJK = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
RE_NO_SABE = re.compile(
    r"no (encontr|se (encontr|menciona|dispone|ha encontrado|tiene)|hay|contiene|dispongo|tengo|puedo|aparece|existe)"
    r"|sin informaci|lo siento"
)


_CHAT_ORIGINAL = agent._chat


def _chat_envuelto(mensajes, **params):
    t0 = time.perf_counter()
    try:
        return _CHAT_ORIGINAL(mensajes, **params)
    finally:
        REG["seg_llm"] = REG.get("seg_llm", 0) + time.perf_counter() - t0


agent._chat = _chat_envuelto


def _ejecutar_envuelto(query, foco=""):
    if ACTUAL.get("@ignorar_foco"):
        foco = ""
    t0 = time.perf_counter()
    ctx = _EJECUTAR_ORIGINAL(query, foco)
    REG["seg_kiwix"] = REG.get("seg_kiwix", 0) + time.perf_counter() - t0
    REG.setdefault("busquedas", []).append((query, foco, len(ctx)))
    REG["contexto"] = ctx
    return ctx


def _decidir_envuelto(pregunta):
    r = _DECIDIR_ORIGINAL(pregunta)
    REG["decision"] = r
    return r


agent.ejecutar_recuperacion_kiwix = _ejecutar_envuelto
agent._decidir = _decidir_envuelto


def correr_turno(t):
    REG.clear()
    t0 = time.perf_counter()
    resp = agent.agente_react_con_memoria(t["q"])
    seg = time.perf_counter() - t0

    accion, tema, aspecto = REG.get("decision", ("?", None, None))
    ctx = REG.get("contexto", "")
    accion_ok = accion == t["accion"]
    idioma_ok = not RE_CJK.search(resp)

    if t["no_sabe"]:
        claves_ok = bool(RE_NO_SABE.search(norm(resp)))
    else:
        claves_ok = cumple(resp, t["claves"]) if t["claves"] else True
    en_ctx = cumple(ctx, t["claves"]) if (t["claves"] and accion == "buscar") else None

    fallo = None
    if not accion_ok:
        fallo = "DECISION"
    elif not claves_ok:
        if t["no_sabe"]:
            fallo = "ALUCINACION"
        else:
            fallo = "RETRIEVAL" if en_ctx is False else "GENERACION"

    return dict(pregunta=t["q"], respuesta=resp, segundos=round(seg, 2),
                accion=accion, tema=tema, aspecto=aspecto,
                accion_ok=accion_ok, claves_ok=claves_ok, idioma_ok=idioma_ok,
                seg_llm=round(REG.get("seg_llm", 0), 2), seg_kiwix=round(REG.get("seg_kiwix", 0), 2),
                en_contexto=en_ctx, ctx_chars=len(ctx),
                titulos=re.findall(r"^### (.+)$", ctx, flags=re.MULTILINE),
                cobertura=round(agent._cobertura(ctx, aspecto or ""), 2) if ctx else None,
                reintento=len(REG.get("busquedas", [])) > 1, fallo=fallo)


def calentar():
    """Pasa una pregunta completa por el agente (con contexto grande) y la descarta.

    Una llamada diminuta no bastaba: la primera variante seguía saliendo 3-8x más lenta.
    """
    try:
        agent.agente_react_con_memoria("¿Quién fue Nikola Tesla?")
        agent.agente_react_con_memoria("¿y dónde nació?")
    except Exception as e:
        print(f"(aviso: el calentamiento falló: {e})")
    finally:
        agent.reiniciar()


def correr_variante(nombre, casos, rep):
    overrides = VARIANTES[nombre]
    ACTUAL.clear()
    ACTUAL.update(overrides)
    guardado = {k: getattr(agent, k) for k in overrides if not k.startswith("@")}
    for k, v in overrides.items():
        if not k.startswith("@"):
            setattr(agent, k, v)
    resultados = []
    try:
        for r in range(rep):
            for cid in casos:
                agent.reiniciar()   # cada caso es una conversación nueva
                for t in CASOS[cid]:
                    res = correr_turno(t)
                    res.update(caso=cid, rep=r)
                    resultados.append(res)
                    marca = "ok " if not res["fallo"] else "XX "
                    print(f"  {marca}{cid:<12} {res['segundos']:>5.1f}s  {res['fallo'] or ''}", flush=True)
    finally:
        for k, v in guardado.items():
            setattr(agent, k, v)
        ACTUAL.clear()
    return resultados


def resumen(res):
    n = len(res)
    pct = lambda f: 100 * sum(1 for r in res if f(r)) / n
    return dict(
        acc=pct(lambda r: r["accion_ok"]),
        claves=pct(lambda r: r["claves_ok"]),
        idioma=pct(lambda r: r["idioma_ok"]),
        retr=sum(r["fallo"] == "RETRIEVAL" for r in res),
        gen=sum(r["fallo"] in ("GENERACION", "ALUCINACION") for r in res),
        t=statistics.median(r["segundos"] for r in res),
        llm=statistics.median(r["seg_llm"] for r in res),
        kiwix=statistics.median(r["seg_kiwix"] for r in res),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variantes", default=",".join(DEFECTO))
    ap.add_argument("--casos", default=",".join(CASOS))
    ap.add_argument("--rep", type=int, default=1)
    ap.add_argument("--out", default="resultados_eval.json")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--sin-calentar", action="store_true")
    a = ap.parse_args()

    variantes = [v.strip() for v in a.variantes.split(",") if v.strip()]
    casos = [c.strip() for c in a.casos.split(",") if c.strip()]
    todo = {}
    if not a.sin_calentar:
        calentar()
    for v in variantes:
        print(f"\n== {v} ==")
        todo[v] = correr_variante(v, casos, a.rep)

    print(f"\n{'variante':<15}{'acción%':>8}{'claves%':>9}{'idioma%':>9}{'retr.':>7}{'gen.':>6}{'med(s)':>8}{'llm':>7}{'kiwix':>7}")
    for v, res in todo.items():
        s = resumen(res)
        print(f"{v:<15}{s['acc']:>8.0f}{s['claves']:>9.0f}{s['idioma']:>9.0f}{s['retr']:>7}{s['gen']:>6}{s['t']:>8.1f}{s['llm']:>7.1f}{s['kiwix']:>7.1f}")

    print("\nFallos:")
    for v, res in todo.items():
        for r in res:
            if r["fallo"]:
                print(f"- [{v}] {r['caso']} · {r['fallo']} · «{r['pregunta']}» "
                      f"→ {r['accion']} | {r['tema']} | {r['aspecto']} | artículos: {r['titulos']}")
                if a.verbose:
                    print(f"    {r['respuesta'][:300]!r}")
    json.dump(todo, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\nDetalle guardado en {a.out}")


if __name__ == "__main__":
    main()
