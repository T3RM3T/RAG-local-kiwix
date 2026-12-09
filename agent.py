"""
MÓDULO: agent.py
DESCRIPCIÓN: Agente de búsqueda local optimizado para Qwen3-1.7B (4 bits) + Kiwix.

Ideas clave:
  1. Charla (saludos/despedidas) se detecta SIN modelo: el 1.7B tendía a buscar.
  2. El modelo solo convierte la pregunta en una línea "BUSCAR: <tema> | <aspecto>"
     (gramática GBNF). Charla, identidad y tareas (código, traducir) se enrutan por
     reglas, no por el modelo: al ofrecerle DIRECTO lo elegía casi siempre.
  3. Memoria de tema: se le pasa al modelo el tema de la conversación y los
     seguimientos ("¿y dónde nació?") se resuelven de forma determinista.
  4. Recuperación con autocomprobación: si el contexto no cubre el aspecto
     preguntado, se reintenta con otras consultas y se elige la mejor.
  5. Modo no-thinking (/no_think), muestreo recomendado, contexto acotado.
  6. Sin datos en Kiwix -> no se llama al modelo (evita alucinaciones).
"""

import re
import unicodedata
import openai
from config import MODEL_NAME, MAX_HISTORIAL
from kiwix_client import ejecutar_recuperacion_kiwix

try:
    from config import MAX_CONTEXTO_CHARS
except ImportError:
    MAX_CONTEXTO_CHARS = 8000   # Kiwix ya limita ~7000 caracteres + cabeceras

historial_chat = []
ESTADO = {"tema": None}         # último tema sobre el que se encontraron datos

USAR_GRAMATICA = True           # requiere llama.cpp server; si falla, reintenta sin ella
USAR_REINTENTOS = False         # reintentos por cobertura: empeoraron 4 de 13 casos y no mejoraron ninguno
UMBRAL_COBERTURA = 0.6
MARGEN_MEJORA = 0.1
HIST_DECISION = 6
HIST_RESPUESTA = 4

PARAMS_DECISION = dict(temperature=0.1, top_p=0.8, top_k=20, max_tokens=48)
PARAMS_RESPUESTA = dict(temperature=0.7, top_p=0.8, top_k=20,
                        presence_penalty=1.0, max_tokens=700)

GRAMATICA = r'''root ::= "BUSCAR: " tema " | " aspecto
tema ::= [^|\n]{1,60}
aspecto ::= [^|\n]{0,60}'''

PATRON_THINK = re.compile(r"<think>[\s\S]*?(?:</think>|\Z)", re.IGNORECASE)
PATRON_BUSCAR = re.compile(r"^\s*BUSCAR\s*:\s*(?P<t>.+?)\s*$",
                           re.IGNORECASE | re.MULTILINE)
PATRON_SEGUIMIENTO = re.compile(
    r"^\W*y\b|\b(él|ella|ellos|ellas|su|sus|ese|esa|esos|esas|eso|ahí|allí)\b",
    re.IGNORECASE,
)

PREFIJOS_SIN_DATOS = ("No se encontraron", "Se encontraron enlaces pero")

PROMPT_DECISION = """Conviertes una pregunta en una consulta para buscar en Wikipedia.
Responde con UNA sola línea, sin explicaciones:
BUSCAR: <tema principal> | <aspecto concreto>

El tema principal es el título de un artículo de Wikipedia (1 a 4 palabras):
la persona, lugar, cosa o conjunto que contiene la respuesta.
El aspecto concreto es lo que se quiere saber (puede quedar vacío).
El tema NUNCA es un verbo ni una palabra suelta como "nació" o "murió".
Si la pregunta no nombra ningún tema ("¿y dónde nació?", "¿en qué año murió?"),
usa el "Tema de la conversación" indicado.

Ejemplos:
Usuario: ¿Quién fue Marie Curie?
BUSCAR: Marie Curie | biografía

Usuario: (Tema de la conversación: Marie Curie) ¿y dónde nació?
BUSCAR: Marie Curie | lugar de nacimiento

Usuario: ¿Cuál es el río más largo del mundo?
BUSCAR: Río | más largo"""

PROMPT_RESPUESTA_BUSQUEDA = (
    "Eres un asistente preciso y directo. Responde SIEMPRE en español. "
    "Usa únicamente el contexto local proporcionado; la sección 'Datos clave' "
    "y las secciones del artículo contienen los detalles. Si el contexto no "
    "responde la pregunta de forma explícita, di que no encontraste ese dato "
    "en la enciclopedia local; es preferible eso a adivinar. No inventes datos."
)

# Alternativa (se prueba como variante en evaluar.py): el modelo ya responde con su
# conocimiento cuando el contexto falla; así al menos lo avisa y el usuario lo sabe.
PROMPT_RESPUESTA_CONOCIMIENTO = (
    "Eres un asistente preciso y directo. Responde SIEMPRE en español. "
    "Usa primero el contexto local proporcionado. Si el contexto no responde la "
    "pregunta, puedes responder con tu conocimiento general solo si estás seguro, "
    "empezando con 'No lo encontré en la enciclopedia local, pero según mi "
    "conocimiento general:'. Si no estás seguro, di que no lo sabes. No inventes datos."
)

PROMPT_RESPUESTA_DIRECTA = (
    "Eres un asistente local que responde con ayuda de una copia offline de "
    "Wikipedia (Kiwix). Eres amable y conciso. Responde SIEMPRE en español. "
    "Si te piden datos factuales que no conoces con certeza, dilo."
)

# Peticiones que NO se resuelven con la enciclopedia: identidad y tareas (código, traducir, redactar)
_RE_IDENTIDAD = re.compile(
    r"\b(que eres|quien eres|como te llamas|cual es tu nombre|que puedes hacer|"
    r"que sabes hacer|para que sirves|en que me puedes ayudar)\b"
)
_RE_CODIGO = re.compile(
    r"\b(escrib\w*|crea\w*|haz|hazme|genera\w*|implementa\w*|programa)\b.{0,60}"
    r"\b(codigo|script|algoritmo|query|en (python|javascript|java|c\+\+|c#|sql|html|css|bash|rust|go))\b"
)
_RE_TAREA = re.compile(
    r"^\W*(traduce\w*|redacta\w*|corrige\w*|reescribe\w*|parafrasea\w*)\b"
    r"|\bescrib\w* (un|una) (poema|cuento|correo|carta|mensaje|historia|cancion|discurso|ensayo|email)\b"
)

_STOPWORDS = set("""
el la los las un una unos unas de del al a en y o u que quien quienes cual
cuales como cuando donde cuanto cuanta cuantos cuantas por para con sin sobre
acerca es son fue fueron era eran ser esta estan estaba hay me mi tu su sus lo
le les se te nos dime dame explica explicame cuentame hablame habla favor
puedes puede podrias podria quiero quisiera saber sabes conoces
hola oye buenas buenos dias tardes noches disculpa perdona gracias
explicarme explicar decirme contarme hablarme
""".split())

# Palabras que el modelo usa como "etiqueta" del aspecto y que no aparecen en el texto
_ETIQUETAS = set("""
biografia definicion historia descripcion informacion resumen caracteristicas
datos significado fecha lugar ano nombre autor ganador muerte nacimiento inicio
""".split())

_ANCLAS_CHARLA = {"hola", "buenas", "buenos", "gracias", "ok", "vale", "genial",
                  "perfecto", "adios", "chao", "chau", "hasta", "saludos",
                  "entendido", "listo"}
_RELLENO_CHARLA = _ANCLAS_CHARLA | set("""
dias tardes noches muchas luego que tal como estas eso es todo nada mas bien de
por favor claro amigo asistente y tu te el la si no muy bueno buena un saludo
cuidate nos vemos ver ayuda informacion respuesta explicacion
""".split())


# ------------------------------------------------------------------ utilidades
def _normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in t if not unicodedata.combining(c)).strip()


def _palabras_clave(texto: str, n: int = 5) -> str:
    """'¿Cuál es la capital de Francia?' -> 'capital Francia'."""
    utiles = [p for p in re.findall(r"\w+", texto)
              if len(p) > 2 and _normalizar(p) not in _STOPWORDS]
    return " ".join(utiles[:n])


def _dividir_consulta(pregunta: str):
    """Respaldo sin modelo: nombres propios -> tema; el resto de palabras clave -> aspecto.

    '¿En qué año comenzó la Primera Guerra Mundial?' -> ('Primera Guerra Mundial', 'año comenzó')
    """
    palabras = re.findall(r"\w+", pregunta)
    propios = [p for i, p in enumerate(palabras) if i > 0 and (p[0].isupper() or p.isdigit())][:4]
    claves = _palabras_clave(pregunta, 8).split()
    if propios:
        resto = [w for w in claves if w not in propios]
        return " ".join(propios), " ".join(resto[:3])
    return " ".join(claves[:5]) or pregunta, ""


def _chat(mensajes, **params) -> str:
    """Llamada al servidor llama.cpp con openai 0.28 (como en config.py)."""
    res = openai.ChatCompletion.create(model=MODEL_NAME, messages=mensajes, **params)
    texto = res.choices[0].message["content"] or ""
    return PATRON_THINK.sub("", texto).strip()


def _no_think(texto: str) -> str:
    """Soft switch de Qwen3: desactiva el razonamiento en este turno."""
    return f"{texto}\n/no_think"


def reiniciar():
    """Nueva conversación."""
    historial_chat.clear()
    ESTADO["tema"] = None


def _historial_reciente(n: int, max_chars: int):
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
    return "<" not in t and "tema principal" not in t.lower()


def _es_charla_pura(texto: str) -> bool:
    """Saludo/agradecimiento/despedida sin contenido: no hace falta ni preguntar al modelo."""
    palabras = [_normalizar(p) for p in re.findall(r"\w+", texto)]
    return (bool(palabras) and len(palabras) <= 8
            and any(p in _ANCLAS_CHARLA for p in palabras)
            and all(p in _RELLENO_CHARLA for p in palabras))


def _es_tarea_directa(texto: str) -> bool:
    """Identidad del asistente o tarea (código, traducción, redacción): no se busca."""
    n = _normalizar(texto)
    return bool(_RE_IDENTIDAD.search(n) or _RE_CODIGO.search(n) or _RE_TAREA.search(n))


def _es_seguimiento(pregunta: str) -> bool:
    return bool(PATRON_SEGUIMIENTO.search(pregunta))


def _tiene_nombre_propio(pregunta: str) -> bool:
    palabras = re.findall(r"\w+", pregunta)
    return any(p[0].isupper() or p.isdigit() for p in palabras[1:])


def _es_error(contexto: str) -> bool:
    return contexto.startswith("ERROR")


def _sin_datos(contexto: str) -> bool:
    return not contexto.strip() or contexto.startswith(PREFIJOS_SIN_DATOS)


def _tokens(texto: str):
    """Raíces (5 letras) de las palabras con contenido; ignora etiquetas genéricas."""
    out = set()
    for p in re.findall(r"\w+", texto):
        n = _normalizar(p)
        if n in _STOPWORDS or n in _ETIQUETAS:
            continue
        if len(n) > 3 or n.isdigit():
            out.add(n[:5])
    return out


def _cobertura(contexto: str, aspecto: str) -> float:
    """Mayor fracción de palabras del aspecto presentes en UN mismo párrafo del contexto."""
    toks = _tokens(aspecto)
    if not toks:
        return 1.0
    mejor = 0.0
    for par in contexto.split("\n"):
        pn = _normalizar(par)
        if len(pn) < 30:
            continue
        mejor = max(mejor, sum(t in pn for t in toks) / len(toks))
    return mejor


# ------------------------------------------------------------------ fases
def _resolver_seguimiento(pregunta, tema, aspecto):
    """Si es un seguimiento sin nombre propio, el tema es el de la conversación."""
    tema_conv = ESTADO["tema"]
    if (tema_conv and _es_seguimiento(pregunta)
            and not _tiene_nombre_propio(pregunta)
            and _normalizar(tema) != _normalizar(tema_conv)):
        aspecto = _palabras_clave(f"{tema} {aspecto}") or _palabras_clave(pregunta)
        tema = tema_conv
    return tema, aspecto


def _decidir(pregunta: str):
    """Devuelve (accion, tema, aspecto)."""
    if not historial_chat:
        ESTADO["tema"] = None
    if _es_charla_pura(pregunta) or _es_tarea_directa(pregunta):
        return "directo", None, None

    tema_conv = ESTADO["tema"]
    contenido = pregunta if not tema_conv else f"(Tema de la conversación: {tema_conv}) {pregunta}"
    mensajes = [{"role": "system", "content": PROMPT_DECISION}]
    mensajes.extend(_historial_reciente(HIST_DECISION, 300))
    mensajes.append({"role": "user", "content": _no_think(contenido)})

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
            return ("buscar",) + _resolver_seguimiento(pregunta, tema, aspecto)

    # Formato roto o placeholder: consulta construida sin el modelo
    tema, aspecto = _dividir_consulta(pregunta)
    return ("buscar",) + _resolver_seguimiento(pregunta, tema, aspecto)


def _buscar(tema: str, aspecto: str, pregunta: str) -> str:
    """Busca en Kiwix. Si no hay datos, reintenta con las palabras clave de la pregunta.

    Con USAR_REINTENTOS=True además reintenta cuando el contexto no cubre el aspecto
    (desactivado por defecto: en las pruebas reemplazaba contextos buenos por peores).
    """
    mejor = ejecutar_recuperacion_kiwix(tema, aspecto)
    if _es_error(mejor):
        return mejor

    if _sin_datos(mejor):
        alt = _palabras_clave(pregunta)
        if alt and _normalizar(alt) != _normalizar(tema):
            ctx = ejecutar_recuperacion_kiwix(alt, alt)
            if not _es_error(ctx) and not _sin_datos(ctx):
                return ctx
        return mejor

    if not USAR_REINTENTOS:
        return mejor

    mejor_cob = _cobertura(mejor, aspecto)
    if mejor_cob >= UMBRAL_COBERTURA:
        return mejor
    consulta = f"{tema} {aspecto}".strip()
    vistos = {_normalizar(tema)}
    for alt in (_palabras_clave(consulta, 5), _palabras_clave(pregunta, 5)):
        clave = _normalizar(alt)
        if not alt or clave in vistos:
            continue
        vistos.add(clave)
        ctx = ejecutar_recuperacion_kiwix(alt, alt)
        if _es_error(ctx) or _sin_datos(ctx):
            continue
        cob = _cobertura(ctx, aspecto)
        if cob > mejor_cob + MARGEN_MEJORA:
            mejor, mejor_cob = ctx, cob
        if mejor_cob >= UMBRAL_COBERTURA:
            break
    return mejor


def _responder_con_contexto(pregunta: str, contexto: str) -> str:
    if len(contexto) > MAX_CONTEXTO_CHARS:  # corte en límite de párrafo
        contexto = contexto[:MAX_CONTEXTO_CHARS].rsplit("\n\n", 1)[0]
    prompt = (
        f"Pregunta: {pregunta}\n\n"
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
    historial_chat.append({"role": "user", "content": pregunta})
    historial_chat.append({"role": "assistant", "content": respuesta})
    limite = MAX_HISTORIAL - (MAX_HISTORIAL % 2)  # siempre par
    if limite > 0 and len(historial_chat) > limite:
        del historial_chat[:-limite]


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
                ESTADO["tema"] = tema
                respuesta = _responder_con_contexto(pregunta, contexto)
        else:
            respuesta = _responder_directo(pregunta)

        if not respuesta:
            respuesta = "No pude generar una respuesta. ¿Puedes reformular la pregunta?"

        _guardar_historial(pregunta, respuesta)
        return respuesta

    except Exception as e:
        return f"[ERROR] Fallo en la ejecución del agente: {e}"
