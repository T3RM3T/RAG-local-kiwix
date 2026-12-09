"""
MÓDULO: kiwix_client.py
DESCRIPCIÓN: Funciones de búsqueda y extracción de contenido desde Kiwix-serve.
"""

import logging
import difflib
import re
import requests
import unicodedata
from urllib.parse import quote
from html.parser import HTMLParser
from config import KIWIX_BASE_URL, KIWIX_BOOK_NAME

logger = logging.getLogger(__name__)

MAX_CARACTERES_ARTICULO = 4000

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
         "link", "meta", "param", "source", "track", "wbr"}

# Secciones donde el artículo deja de tener contenido útil (se compara normalizado)
_SECCIONES_FINALES = {
    "referencias", "notas", "notas y referencias", "referencias y notas",
    "vease tambien", "enlaces externos", "bibliografia", "fuentes",
    "lecturas adicionales", "otros proyectos", "enlaces",
    "references", "notes", "see also", "external links", "further reading",
}

_RE_CITA = re.compile(
    r"\[\s*(?:\d+|[a-z]|nota \d+|cita requerida|editar|¿[^\]]{0,40}\?)\s*\]", re.I
)
_RE_INVISIBLES = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
_RE_BOILERPLATE = re.compile(
    r"^(para otros usos|no confundir con|este articulo (trata|es sobre)|esta pagina)"
)
_LABELS_RUIDO = {
    "predecesor", "sucesor", "junto con", "vicepresidente", "designado por",
    "familiares", "sepultura", "residencia", "distinciones", "apodo",
    "alumno de", "padres", "firma", "imagen", "escudo", "himno", "lema",
    "coordenadas", "sitio web", "website",
}
_LABELS_RUIDO |= {"religion", "lengua materna", "residencia", "causa de muerte", "nombre completo"}

LIMITE_INFOBOX = 700

def _limpiar_texto(texto: str) -> str:
    texto = texto.replace("\xa0", " ")
    texto = _RE_INVISIBLES.sub("", texto)
    texto = _RE_CITA.sub("", texto)
    texto = re.sub(r"\s+([,.;:)])", r"\1", texto)
    texto = re.sub(r"\(\s+", "(", texto)
    return re.sub(r"\s+", " ", texto).strip()


class _ExtractorArticulo(HTMLParser):
    """Extrae título, infobox y contenido principal de un artículo de Wikipedia en Kiwix."""

    _ETIQUETAS_IGNORADAS = {
        "script", "style", "noscript", "template", "nav", "footer", "form",
        "button", "svg", "figure", "aside", "audio", "video",
    }
    _CLASES_IGNORADAS = {
        "reference", "mw-ref", "mw-editsection", "navbox", "catlinks",
        "printfooter", "sistersitebox", "portal", "ambox", "toc", "hatnote",
        "noprint", "metadata", "navbar", "mw-empty-elt", "reflist",
        "references", "mw-references-wrap", "thumb", "gallery",
        "shortdescription", "sinfo", "mbox-small",
    }
    _BLOQUES = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.bloques = []
        self.titulo = ""
        self._pila = []          # (etiqueta, ignora_propio, es_infobox)
        self._ign = 0            # cuántas etiquetas ignoradas hay abiertas
        self._terminado = False  # llegamos a Referencias / Enlaces externos
        self._bloque_actual = None
        self._texto_actual = []
        self._en_infobox = False
        self._th, self._td = [], []
        self._en_th = self._en_td = False
        self._leyendo_titulo = False
        self._titulo_doc = []

    # ---------- parser ----------
    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            if tag == "br" and not self._ign:
                self._agregar(" ")
            return

        a = dict(attrs)
        clases = set((a.get("class") or "").split())
        estilo = (a.get("style") or "").replace(" ", "").lower()
        ignora = (
            tag in self._ETIQUETAS_IGNORADAS
            or bool(clases & self._CLASES_IGNORADAS)
            or "display:none" in estilo
            or "hidden" in a
        )
        es_infobox = tag == "table" and any("infobox" in c.lower() for c in clases)

        self._pila.append((tag, ignora, es_infobox))
        if ignora:
            self._ign += 1
        if self._ign:
            return

        if tag == "title":
            self._leyendo_titulo = True
        elif es_infobox:
            self._en_infobox = True
        elif self._en_infobox:
            if tag == "tr":
                self._th, self._td = [], []
            elif tag == "th":
                self._en_th = True
            elif tag == "td":
                self._en_td = True
        elif tag in self._BLOQUES:
            self._finalizar_bloque()
            self._bloque_actual = tag

    def handle_endtag(self, tag):
        if tag in _VOID or not any(e[0] == tag for e in self._pila):
            return
        while self._pila:
            t, ignora, es_infobox = self._pila.pop()
            if ignora:
                self._ign -= 1
            if t == tag:
                if not ignora and not self._ign:
                    self._cerrar(t, es_infobox)
                break

    def handle_data(self, data):
        if self._ign or self._terminado:
            return
        if self._leyendo_titulo:
            self._titulo_doc.append(data)
        else:
            self._agregar(data)

    # ---------- helpers ----------
    def _agregar(self, texto):
        if self._en_infobox:
            if self._en_th:
                self._th.append(texto)
            elif self._en_td:
                self._td.append(texto)
        elif self._bloque_actual:
            self._texto_actual.append(texto)

    def _cerrar(self, tag, es_infobox):
        if tag == "title":
            self._leyendo_titulo = False
        elif self._en_infobox:
            if es_infobox:
                self._en_infobox = False
            elif tag == "th":
                self._en_th = False
            elif tag == "td":
                self._en_td = False
            elif tag == "tr":
                self._cerrar_fila()
        elif tag == self._bloque_actual:
            self._finalizar_bloque()

    def _cerrar_fila(self):
        if self._terminado:
            return
        etiqueta = _limpiar_texto("".join(self._th))
        valor = _limpiar_texto("".join(self._td))
        # Sin etiqueta no hay contexto: se descarta
        if not etiqueta or not valor:
            return
        if _normalizar_titulo_busqueda(etiqueta) in _LABELS_RUIDO:
            return
        if len(valor) > 240:
            valor = valor[:240].rsplit(" ", 1)[0] + "..."
        self.bloques.append(("infobox", f"{etiqueta}: {valor}"))

    def _finalizar_bloque(self):
        tag, partes = self._bloque_actual, self._texto_actual
        self._bloque_actual, self._texto_actual = None, []
        if not tag or self._terminado:
            return
        texto = _limpiar_texto("".join(partes))
        if not texto:
            return
        if tag in {"h2", "h3"} and _normalizar_titulo_busqueda(texto) in _SECCIONES_FINALES:
            self._terminado = True
            return
        if tag == "h1" and not self.titulo:
            self.titulo = texto
        self.bloques.append((tag, texto))

    def cerrar(self):
        self.close()
        self._finalizar_bloque()
        if not self.titulo:
            self.titulo = _limpiar_texto("".join(self._titulo_doc))

def _quitar_encabezados_huerfanos(bloques: list) -> list:
    """Elimina encabezados que no tienen texto debajo antes del siguiente encabezado."""
    salida = []
    for i, (etiqueta, texto) in enumerate(bloques):
        if _nivel(etiqueta) and _nivel(etiqueta) > 1:
            tiene_cuerpo = False
            for sig, _ in bloques[i + 1:]:
                if _nivel(sig):
                    break
                tiene_cuerpo = True
                break
            if not tiene_cuerpo:
                continue
        salida.append((etiqueta, texto))
    return salida

def _nivel(etiqueta: str):
    return int(etiqueta[1]) if len(etiqueta) == 2 and etiqueta[0] == "h" and etiqueta[1].isdigit() else None


def _filtrar_bloques(bloques: list) -> list:
    """Quita bloques cortos, no textuales, repetidos, boilerplate y encabezados vacíos."""
    vistos, limpios = set(), []
    for etiqueta, texto in bloques:
        if etiqueta in {"p", "li", "blockquote"}:
            minimo = 30 if etiqueta == "p" else 12
            letras = sum(c.isalpha() for c in texto)
            if len(texto) < minimo or letras / len(texto) < 0.5:
                continue
            if _RE_BOILERPLATE.match(_normalizar_titulo_busqueda(texto)):
                continue
        if (etiqueta, texto) in vistos:
            continue
        vistos.add((etiqueta, texto))
        limpios.append((etiqueta, texto))

    final = []
    for i, (etiqueta, texto) in enumerate(limpios):
        nivel = _nivel(etiqueta)
        if nivel and nivel > 1:
            sig = limpios[i + 1] if i + 1 < len(limpios) else None
            nivel_sig = _nivel(sig[0]) if sig else None
            if sig is None or (nivel_sig is not None and nivel_sig <= nivel):
                continue  # encabezado sin contenido debajo
        final.append((etiqueta, texto))
    return final


def _es_desambiguacion(bloques: list) -> bool:
    intro = " ".join(t for e, t in bloques[:4]).casefold()
    return "puede referirse a" in intro or "may refer to" in intro


def _formatear_bloques(bloques: list) -> str:
    lineas = []
    for etiqueta, texto in bloques:
        nivel = _nivel(etiqueta)
        if etiqueta == "h1":
            continue
        if etiqueta in {"infobox", "li"}:
            lineas.append(f"- {texto}")
        elif nivel:
            lineas.append(f"{'#' * nivel} {texto}")
        elif etiqueta == "blockquote":
            lineas.append(f"> {texto}")
        else:
            lineas.append(texto)
    return "\n\n".join(lineas).strip()

def _empaquetar(bloques: list, limite: int) -> str:
    """Toma bloques completos, en orden, hasta llenar el límite. Nunca corta a mitad de párrafo."""
    salida, usado = [], 0
    for b in bloques:
        t = _formatear_bloques([b])
        if not t:
            continue
        if usado + len(t) + 2 > limite:
            break
        salida.append(t)
        usado += len(t) + 2
    while salida and re.match(r"#{1,6} ", salida[-1]):
        salida.pop()
    return "\n\n".join(salida)


def _seleccionar_por_relevancia(bloques: list, consulta: str, limite: int) -> str:
    infobox = [t for e, t in bloques if e == "infobox"]
    texto = [b for b in bloques if b[0] != "infobox"]

    # Infobox compacto: una fila por línea, con tope propio
    filas, usado_ib = [], 0
    for fila in infobox:
        if usado_ib + len(fila) + 3 > LIMITE_INFOBOX:
            break
        filas.append(f"- {fila}")
        usado_ib += len(fila) + 3
    bloque_ib = "\n".join(filas)

    secciones = [[]]
    
    for b in texto:
        if b[0] == "h2":
            secciones.append([])
        secciones[-1].append(b)
    secciones = [_quitar_encabezados_huerfanos(s) for s in secciones]

    tokens = {t[:5] for t in _normalizar_titulo_busqueda(consulta).split() if len(t) > 3}

    def puntaje(sec):
        if not sec:
            return 0
        cab = _normalizar_titulo_busqueda(sec[0][1]) if _nivel(sec[0][0]) else ""
        cuerpo = _normalizar_titulo_busqueda(" ".join(t for _, t in sec))
        return sum((2 if tk in cab else 0) + (1 if tk in cuerpo else 0) for tk in tokens)

    puntajes = {i: puntaje(secciones[i]) for i in range(1, len(secciones))}
    hay = any(p > 0 for p in puntajes.values())

    presupuesto = limite - len(bloque_ib) - 30

    # Intro: párrafos completos, máximo la mitad del presupuesto
    intro = _empaquetar(secciones[0], int(presupuesto * 0.5))
    if not intro and secciones[0]:  # primer párrafo gigante: se corta una sola vez, sin marcador
        intro = _limitar_articulo(_formatear_bloques(secciones[0][:1]), int(presupuesto * 0.5))
        intro = intro.replace("\n[Contenido truncado por límite de contexto.]", "...")
    restante = presupuesto - len(intro)

    # Secciones por relevancia; si no caben enteras, entran parcialmente (por párrafos)
    elegidas = {}
    orden = sorted(puntajes, key=lambda i: (-puntajes[i], i))
    if hay:
        orden = [i for i in orden if puntajes[i] > 0]
    orden = [i for i in orden if secciones[i]]

    cuota = max(600, restante // max(1, min(len(orden), 3)))
    for i in orden:
        if restante < 300:
            break
        limite_sec = min(cuota, restante)
        elegidas[i] = _empaquetar(secciones[i], limite_sec)
        restante -= len(elegidas[i]) + 2

    partes = [intro]
    if bloque_ib:
        partes.append("Datos clave:\n" + bloque_ib)
    partes += [elegidas[i] for i in sorted(elegidas) if elegidas[i]]
    return "\n\n".join(p for p in partes if p)


def extraer_texto_html(html: str, consulta: str = "", limite: int = MAX_CARACTERES_ARTICULO) -> str:
    extractor = _ExtractorArticulo()
    extractor.feed(html)
    extractor.cerrar()
    return _seleccionar_por_relevancia(_filtrar_bloques(extractor.bloques), consulta, limite)
class _ExtractorEnlacesBusqueda(HTMLParser):
    """Extrae los enlaces a artículos y sus títulos desde la página de búsqueda."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.enlaces = []
        self._href = None
        self._texto = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href", "")
            if href.startswith("/content/"):
                self._href = href
                self._texto = []

    def handle_data(self, data):
        if self._href is not None:
            self._texto.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.enlaces.append((self._href, "".join(self._texto).strip()))
            self._href = None
            self._texto = []

def _limitar_articulo(texto: str, limite: int = MAX_CARACTERES_ARTICULO) -> str:
    if len(texto) <= limite:
        return texto
    corte = texto[:limite]
    sp = corte.rfind(" ")
    if sp >= limite * 0.8:
        corte = corte[:sp]
    return corte.rstrip() + "\n[Contenido truncado por límite de contexto.]"

def sanitizar_busqueda(termino: str) -> str:
    """Limpia el término extraído por el LLM para optimizar la búsqueda en Kiwix."""
    termino = re.sub(r'[^\w\s]', ' ', termino)
    palabras = termino.split()
    return " ".join(palabras[:8])   # había 5: "Universidad Nacional Mayor de San Marcos" quedaba sin "Marcos"


def _normalizar_titulo_busqueda(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(caracter for caracter in texto if not unicodedata.combining(caracter))
    return " ".join(re.sub(r"[^\w\s]", " ", texto).split())


def _sugerir(termino: str):
    """Usa las sugerencias de Kiwix. Devuelve (titulo, es_titulo).

    es_titulo=True si el término coincide con un artículo (exacto o corrección
    ortográfica); False si no hay un título claro (p. ej. "país más grande").
    """
    endpoint_sugerencias = f"{KIWIX_BASE_URL}/suggest"
    parametros = {
        "userlang": "es",
        "content": KIWIX_BOOK_NAME,
        "term": termino,
    }

    try:
        res = requests.get(endpoint_sugerencias, params=parametros, timeout=4)
        res.raise_for_status()
        sugerencias = res.json()
    except (requests.exceptions.RequestException, ValueError) as error:
        logger.warning("No se pudieron obtener sugerencias de Kiwix: %s", error)
        return termino, False

    if not isinstance(sugerencias, list):
        logger.warning("Kiwix devolvió un formato de sugerencias inesperado.")
        return termino, False

    titulos_sugeridos = [
        sugerencia["value"].strip()
        for sugerencia in sugerencias
        if isinstance(sugerencia, dict)
        and sugerencia.get("kind") == "path"
        and isinstance(sugerencia.get("value"), str)
        and sugerencia["value"].strip()
    ]
    if not titulos_sugeridos:
        return termino, False

    termino_normalizado = _normalizar_titulo_busqueda(termino)
    exacto = next(
        (t for t in titulos_sugeridos if _normalizar_titulo_busqueda(t) == termino_normalizado),
        None,
    )
    if exacto:
        return exacto, True
    # La primera sugerencia solo vale si parece una corrección del término
    # (typos, acentos), no una ampliación: "ADN" -> "ADN ligasa" desviaba la búsqueda.
    primero = titulos_sugeridos[0]
    parecido = difflib.SequenceMatcher(
        None, termino_normalizado, _normalizar_titulo_busqueda(primero)
    ).ratio()
    if parecido >= 0.8:
        return primero, True
    return termino, False


def _obtener_termino_sugerido(termino: str) -> str:
    return _sugerir(termino)[0]

LIMITES_POR_ARTICULO = [4500, 2500]  # el 1.º (mejor coincidencia) pesa más que el 2.º

# Palabras que el modelo usa como "etiqueta" del aspecto y que no aparecen en el texto
_ETIQUETAS_FOCO = {
    "biografia", "definicion", "historia", "descripcion", "informacion", "resumen",
    "caracteristicas", "datos", "significado", "tamano",
}

# Prefijo de URL de los artículos (p. ej. /content/wikipedia/A/), aprendido de los resultados
_PREFIJO_CONTENIDO = {"v": None}


def _foco_para_busqueda(foco: str, n: int = 4) -> str:
    palabras = [p for p in re.findall(r"\w+", foco)
                if _normalizar_titulo_busqueda(p) not in _ETIQUETAS_FOCO]
    return " ".join(palabras[:n])


def _patrones_busqueda(query_limpia: str, foco: str, titulo: str, es_titulo: bool) -> list:
    """Orden de intentos.

    - Entidad con artículo propio ("Sistema solar", "Albert Einstein"): primero el
      título. Buscar antes por texto con el aspecto ("planeta más grande") traía
      artículos ruidosos (Eris, Anexo:Islas de Brasil) y empeoró las pruebas.
    - Sin título claro ("país más grande"): primero texto con tema + aspecto.
    """
    foco_b = _foco_para_busqueda(foco)
    combinado = " ".join(f"{query_limpia} {foco_b}".split()[:9])
    patrones = [titulo, combinado] if es_titulo else [combinado, titulo]
    return list(dict.fromkeys(p for p in patrones if p.strip()))


def _aprender_prefijo(resultados):
    """Guarda el prefijo más común de las URLs de resultados (para pedir artículos por título)."""
    if _PREFIJO_CONTENIDO["v"] is not None:
        return
    prefijos = [h.rsplit("/", 1)[0] + "/" for h, _ in resultados
                if h.startswith("/content/") and h.count("/") >= 3]
    if prefijos:
        _PREFIJO_CONTENIDO["v"] = max(set(prefijos), key=prefijos.count)


def _url_directa(titulo: str):
    """URL del artículo por su título; kiwix-serve sigue las redirecciones (ADN -> Ácido desoxirribonucleico)."""
    prefijo = _PREFIJO_CONTENIDO["v"]
    t = titulo.strip().replace(" ", "_")
    if not prefijo or not t:
        return None
    return prefijo + quote(t[0].upper() + t[1:], safe="_(),.-")


def _recuperar(patron: str, consulta: str, directo: bool = False):
    """Busca `patron` y arma el contexto. Devuelve (contexto, None) o (None, mensaje)."""
    res = requests.get(
        f"{KIWIX_BASE_URL}/search",
        params={"books.name": KIWIX_BOOK_NAME, "pattern": patron, "userlang": "es"},
        timeout=10,
    )
    if res.status_code != 200:
        return None, f"ERROR: Kiwix respondió con código HTTP {res.status_code}"
    res.encoding = "utf-8"

    extractor_enlaces = _ExtractorEnlacesBusqueda()
    extractor_enlaces.feed(res.text)
    resultados = [(h.split("#")[0], t) for h, t in extractor_enlaces.enlaces]
    _aprender_prefijo(resultados)

    titulo_buscado = _normalizar_titulo_busqueda(patron)
    exacta = next((h for h, t in resultados if _normalizar_titulo_busqueda(t) == titulo_buscado), None)
    # Sin coincidencia exacta, se prueba el artículo por título: cubre siglas y
    # redirecciones ("ADN") que la búsqueda de texto no pone primero.
    directa = _url_directa(patron) if (directo and not exacta) else None
    enlaces = ([exacta] if exacta else []) + ([directa] if directa else []) \
        + [h for h, _ in resultados if h != exacta]
    enlaces = list(dict.fromkeys(enlaces))[:5]  # candidatos extra por si alguno falla o es desambiguación
    if not enlaces:
        return None, "No se encontraron artículos específicos en los resultados de búsqueda local."

    partes, fuentes, vistos = [], [], set()
    for enlace in enlaces:
        if len(partes) >= len(LIMITES_POR_ARTICULO):
            break
        url = f"{KIWIX_BASE_URL}{enlace}"
        r = requests.get(url, timeout=8)
        if r.status_code != 200:
            continue
        r.encoding = "utf-8"

        ex = _ExtractorArticulo()
        ex.feed(r.text)
        ex.cerrar()
        bloques = _filtrar_bloques(ex.bloques)
        if not bloques or _es_desambiguacion(bloques):
            continue

        limite = LIMITES_POR_ARTICULO[len(partes)]
        cuerpo = _seleccionar_por_relevancia(bloques, consulta, limite)
        if not cuerpo:
            continue
        titulo = ex.titulo or enlace
        if titulo in vistos:   # el artículo directo y un resultado pueden ser el mismo
            continue
        vistos.add(titulo)
        partes.append(_limitar_articulo(f"### {titulo}\nFuente: {url}\n\n{cuerpo}", limite + 200))
        fuentes.append(url)

    if not partes:
        return None, "Se encontraron enlaces pero no se pudo cargar contenido útil de los artículos."
    return f"Fuentes locales consultadas: {', '.join(fuentes)}\n\n" + "\n\n".join(partes), None


def ejecutar_recuperacion_kiwix(query: str, foco: str = "") -> str:
    query_limpia = sanitizar_busqueda(query)
    titulo, es_titulo = _sugerir(query_limpia)
    consulta = f"{query_limpia} {foco}".strip()   # solo para elegir secciones del artículo

    mensaje = "No se encontraron artículos específicos en los resultados de búsqueda local."
    try:
        for patron in _patrones_busqueda(query_limpia, foco, titulo, es_titulo):
            contexto, falla = _recuperar(patron, consulta, directo=patron in (titulo, query_limpia))
            if contexto:
                return contexto
            mensaje = falla
            if falla.startswith("ERROR"):
                return falla
        return mensaje
    except requests.exceptions.RequestException as e:
        return f"ERROR: No se pudo conectar con Kiwix en {KIWIX_BASE_URL} ({e})."
