"""
MÓDULO: agent.py
DESCRIPCIÓN: Agente de búsqueda local optimizado para Qwen3-1.7B (4 bits) + Kiwix.

Ideas clave:
  1. Decisión en UNA línea: "BUSCAR: <tema> | <aspecto>" o "DIRECTO".
     Con gramática GBNF (llama.cpp) el formato queda garantizado.
  2. El <tema> va al buscador de Kiwix (título del artículo) y el <aspecto>
     solo sirve para elegir las secciones más relevantes del artículo.
  3. Modo no-thinking (/no_think) + limpieza de <think> por si se cuela.
  4. Fallback seguro: si el formato falla, se buscan palabras clave de la pregunta.
  5. Si Kiwix no devuelve datos, NO se llama al modelo (evita alucinaciones).
  6. Historial por pares y recortado según la fase (decisión / respuesta).
"""

import re
import unicodedata
import openai
from config import MODEL_NAME, MAX_HISTORIAL
from kiwix_client import ejecutar_recuperacion_kiwix

try:
    from config import MAX_CONTEXTO_CHARS
except ImportError:
    # Kiwix ya limita ~7000 caracteres (4500 + 2500) más cabeceras
    MAX_CONTEXTO_CHARS = 8000

historial_chat = []

USAR_GRAMATICA = True   # requiere llama.cpp server; si falla, reintenta sin ella
HIST_DECISION = 6       # mensajes de historial que ve la fase de decisión
HIST_RESPUESTA = 4      # mensajes de historial que ve la fase de respuesta

# Muestreo recomendado por Qwen para modo no-thinking (nunca greedy puro).
PARAMS_DECISION = dict(temperature=0.1, top_p=0.8, top_k=20, max_tokens=48)
PARAMS_RESPUESTA = dict(temperature=0.7, top_p=0.8, top_k=20,
                        presence_penalty=1.0, max_tokens=700)

GRAMATICA = r'''root ::= "BUSCAR: " tema " | " aspecto | "DIRECTO"
tema ::= [^|\n]{1,60}
aspecto ::= [^|\n]{0,60}'''

PATRON_THINK = re.compile(r"<think>[\s\S]*?(?:</think>|\Z)", re.IGNORECASE)
PATRON_BUSCAR = re.compile(r"^\s*BUSCAR\s*:\s*(?P<t>.+?)\s*$",
                           re.IGNORECASE | re.MULTILINE)
PATRON_DIRECTO = re.compile(r"^\s*DIRECTO\b", re.IGNORECASE | re.MULTILINE)
PATRON_CHARLA = re.compile(
    r"^\W*(hola|buen[oa]s|gracias|ok|vale|genial|perfecto|adi[oó]s|chao|"
    r"hasta luego|qu[eé] tal|c[oó]mo est[aá]s|qui[eé]n eres|qu[eé] eres)\b",
    re.IGNORECASE,
)

PREFIJOS_SIN_DATOS = ("No se encontraron", "Se encontraron enlaces pero")

PROMPT_DECISION = """Decides si una pregunta necesita buscar en Wikipedia.
Responde con UNA sola línea, sin explicaciones:
- BUSCAR: <tema principal> | <aspecto concreto>
- DIRECTO   (solo saludos, agradecimientos o charla casual)

El tema principal es el título del artículo de Wikipedia (1 a 4 palabras).
El aspecto concreto es lo que se quiere saber (puede quedar vacío).
Si la pregunta usa pronombres o referencias ("él", "eso", "¿y cuándo nació?"),
reemplázalos por el tema concreto usando el historial.
Ante la duda, usa BUSCAR.

Ejemplos:
Usuario: ¿Quién fue Nikola Tesla?
BUSCAR: Nikola Tesla | biografía

Usuario (después de hablar de Nikola Tesla): ¿y dónde nació?
BUSCAR: Nikola Tesla | lugar de nacimiento

Usuario: ¿Cuál es la capital de Francia?
BUSCAR: Francia | capital

Usuario: Hola, gracias
DIRECTO"""

PROMPT_RESPUESTA_BUSQUEDA = (
    "Eres un asistente preciso y directo. Responde SIEMPRE en español. "
    "Usa únicamente el contexto local proporcionado; la sección 'Datos clave' "
    "y las secciones del artículo contienen los detalles. Si el contexto no "
    "contiene la respuesta, dilo claramente. No inventes datos."
)

PROMPT_RESPUESTA_DIRECTA = (
    "Eres un asistente amable y conciso. Responde SIEMPRE en español. "
    "Si te piden datos factuales que no conoces con certeza, dilo."
)

_STOPWORDS = set("""
el la los las un una unos unas de del al a en y o u que quien quienes cual
cuales como cuando donde cuanto cuanta cuantos cuantas por para con sin sobre
acerca es son fue fueron era eran ser esta estan estaba hay me mi tu su sus lo
le les se te nos dime dame explica explicame cuentame hablame habla favor
puedes puede podrias podria quiero quisiera saber sabes conoces
""".split())


# ------------------------------------------------------------------ utilidades
def _normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in t if not unicodedata.combining(c)).strip()


def _palabras_clave(texto: str, n: int = 5) -> str:
    """Quita palabras vacías de la pregunta: '¿Cuál es la capital de Francia?' -> 'capital Francia'."""
    utiles = [p for p in re.findall(r"\w+", texto)
              if len(p) > 2 and _normalizar(p) not in _STOPWORDS]
    return " ".join(utiles[:n])


def _chat(mensajes, **params) -> str:
    """Llamada al servidor llama.cpp con openai 0.28 (como en config.py)."""
    res = openai.ChatCompletion.create(model=MODEL_NAME, messages=mensajes, **params)
    texto = res.choices[0].message["content"] or ""
    return PATRON_THINK.sub("", texto).strip()


def _no_think(texto: str) -> str:
    """Soft switch de Qwen3: desactiva el razonamiento en este turno."""
    return f"{texto}\n/no_think"


def _historial_reciente(n: int, max_chars: int):
    """Últimos n mensajes (par), con las respuestas largas recortadas."""
    n = n - (n % 2)
    recientes = historial_chat[-n:] if n > 0 else []
    salida = []
    for m in recientes:
        c = m["content"]
        if m["role"] == "assistant" and len(c) > max_chars:
            c = c[:max_chars].rsplit(" ", 1)[0] + "…"
        salida.append({"role": m["role"], "content": c})
    return salida


def _termino_valido(termino: str) -> bool:
    t = termino.strip()
    if not t or len(t) > 80:
        return False
    # Descarta placeholders copiados del prompt
    return "<" not in t and "tema principal" not in t.lower()


def _es_charla(texto: str) -> bool:
    """DIRECTO solo se acepta para saludos o mensajes cortos que no son preguntas."""
    return bool(PATRON_CHARLA.search(texto)) or (
        "?" not in texto and len(texto.split()) <= 5
    )


def _es_error(contexto: str) -> bool:
    return contexto.startswith("ERROR")


def _sin_datos(contexto: str) -> bool:
    return not contexto.strip() or contexto.startswith(PREFIJOS_SIN_DATOS)


# ------------------------------------------------------------------ fases
def _decidir(pregunta: str):
    """Devuelve (accion, tema, aspecto)."""
    mensajes = [{"role": "system", "content": PROMPT_DECISION}]
    mensajes.extend(_historial_reciente(HIST_DECISION, 300))
    mensajes.append({"role": "user", "content": _no_think(pregunta)})

    params = dict(PARAMS_DECISION)
    if USAR_GRAMATICA:
        params["grammar"] = GRAMATICA
    try:
        salida = _chat(mensajes, **params)
    except Exception:
        if "grammar" not in params:
            raise
        params.pop("grammar")  # el servidor no soporta gramática: sin ella
        salida = _chat(mensajes, **params)

    m = PATRON_BUSCAR.search(salida)
    if m:
        tema, _, aspecto = m.group("t").partition("|")
        tema = tema.strip(" []\"'<>")
        aspecto = aspecto.strip(" []\"'<>")
        if _termino_valido(tema):
            return "buscar", tema, aspecto
    elif PATRON_DIRECTO.search(salida) and _es_charla(pregunta):
        return "directo", None, None

    # Formato roto, placeholder o DIRECTO dudoso: búsqueda segura
    return "buscar", _palabras_clave(pregunta) or pregunta, ""


def _buscar(tema: str, aspecto: str, pregunta: str) -> str:
    contexto = ejecutar_recuperacion_kiwix(tema, aspecto)
    if _sin_datos(contexto):
        # Segundo intento con las palabras clave de la pregunta original
        alt = _palabras_clave(pregunta)
        if alt and _normalizar(alt) != _normalizar(tema):
            contexto = ejecutar_recuperacion_kiwix(alt, alt)
    return contexto


def _responder_con_contexto(pregunta: str, contexto: str) -> str:
    if len(contexto) > MAX_CONTEXTO_CHARS:  # corte en límite de párrafo
        contexto = contexto[:MAX_CONTEXTO_CHARS].rsplit("\n\n", 1)[0]
    prompt = (
        f"Contexto local:\n{contexto}\n\n"
        f"Pregunta: {pregunta}\n"
        "Responde de forma natural y sintética en español (máximo 5 frases, "
        "salvo que pidan más detalle)."
    )
    mensajes = [{"role": "system", "content": PROMPT_RESPUESTA_BUSQUEDA}]
    mensajes.extend(_historial_reciente(HIST_RESPUESTA, 400))
    mensajes.append({"role": "user", "content": _no_think(prompt)})
    return _chat(mensajes, **PARAMS_RESPUESTA)


def _responder_directo(pregunta: str) -> str:
    mensajes = [{"role": "system", "content": PROMPT_RESPUESTA_DIRECTA}]
    mensajes.extend(_historial_reciente(HIST_RESPUESTA, 400))
    mensajes.append({"role": "user", "content": _no_think(pregunta)})
    return _chat(mensajes, **PARAMS_RESPUESTA)


def _guardar_historial(pregunta: str, respuesta: str):
    global historial_chat
    historial_chat.append({"role": "user", "content": pregunta})
    historial_chat.append({"role": "assistant", "content": respuesta})
    limite = MAX_HISTORIAL - (MAX_HISTORIAL % 2)  # siempre par
    if limite > 0 and len(historial_chat) > limite:
        historial_chat = historial_chat[-limite:]


# ------------------------------------------------------------------ API pública
def agente_react_con_memoria(pregunta: str) -> str:
    try:
        accion, tema, aspecto = _decidir(pregunta)

        if accion == "buscar":
            contexto = _buscar(tema, aspecto, pregunta)
            if _es_error(contexto):
                return contexto  # fallo de conexión: no ensucia el historial
            if _sin_datos(contexto):
                respuesta = "No encontré información sobre eso en la enciclopedia local."
            else:
                respuesta = _responder_con_contexto(pregunta, contexto)
        else:
            respuesta = _responder_directo(pregunta)

        if not respuesta:
            respuesta = "No pude generar una respuesta. ¿Puedes reformular la pregunta?"

        _guardar_historial(pregunta, respuesta)
        return respuesta

    except Exception as e:
        return f"[ERROR] Fallo en la ejecución del agente: {e}"
