"""
MÓDULO: kiwix_client.py
DESCRIPCIÓN: Funciones de búsqueda y extracción de contenido desde Kiwix-serve.
"""

import logging
import re
import requests
import unicodedata
from html.parser import HTMLParser
from config import KIWIX_BASE_URL, KIWIX_BOOK_NAME

logger = logging.getLogger(__name__)

MAX_CARACTERES_ARTICULO = 4000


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

class _ExtractorArticulo(HTMLParser):
    """Extrae título, infoboxes estructurados y contenido principal de Wikipedia en Kiwix."""

    _ETIQUETAS_IGNORADAS = {
        "script", "style", "noscript", "template", "nav", "footer", "form",
        "button", "svg",
    }
    
    # Clases CSS típicas de Wikipedia que representan ruido o elementos secundarios
    _CLASES_IGNORADAS = {
        "reference", "mw-editsection", "navbox", "catlinks", 
        "printfooter", "sistersitebox", "portal", "ambox", "toc"
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.bloques = []
        self.titulo = ""
        self._bloque_actual = None
        self._texto_actual = []
        self._ignorar_profundidad = 0
        self._en_infobox = False
        self._actual_th = []
        self._actual_td = []
        self._en_th = False
        self._en_td = False
        self._leyendo_titulo = False
        self._titulo_doc = []

    def handle_starttag(self, tag, attrs):
        d_attrs = dict(attrs)
        classes = d_attrs.get("class", "").split()

        # Si encontramos una clase de ruido o etiqueta ignorada, aumentamos la profundidad para omitir hijos
        if any(c in self._CLASES_IGNORADAS for c in classes) or tag in self._ETIQUETAS_IGNORADAS:
            self._ignorar_profundidad += 1
            return
        
        if self._ignorar_profundidad > 0:
            self._ignorar_profundidad += 1
            return

        if tag == "title":
            self._leyendo_titulo = True
            return

        # Detección de tablas infobox en Wikipedia
        if tag == "table" and any("infobox" in c.lower() for c in classes):
            self._en_infobox = True
            return

        if self._en_infobox:
            if tag == "tr":
                self._actual_th = []
                self._actual_td = []
            elif tag == "th":
                self._en_th = True
            elif tag == "td":
                self._en_td = True
            return

        # Bloques de texto estándar
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote"}:
            self._finalizar_bloque()
            self._bloque_actual = tag

    def handle_endtag(self, tag):
        if self._ignorar_profundidad > 0:
            self._ignorar_profundidad -= 1
            return

        if tag == "title":
            self._leyendo_titulo = False

        if self._en_infobox:
            if tag == "table":
                self._en_infobox = False
            elif tag == "th":
                self._en_th = False
            elif tag == "td":
                self._en_td = False
            elif tag == "tr":
                label = re.sub(r"\s+", " ", "".join(self._actual_th)).strip()
                val = re.sub(r"\s+", " ", "".join(self._actual_td)).strip()
                if label and val:
                    self.bloques.append(("infobox", f"**{label}**: {val}"))
                elif val and not label:
                    self.bloques.append(("infobox", f"- {val}"))
            return

        if tag == self._bloque_actual:
            self._finalizar_bloque()

    def handle_data(self, data):
        if self._ignorar_profundidad > 0:
            return
        if self._leyendo_titulo:
            self._titulo_doc.append(data)
            return

        if self._en_infobox:
            if self._en_th:
                self._actual_th.append(data)
            elif self._en_td:
                self._actual_td.append(data)
            return

        if self._bloque_actual:
            self._texto_actual.append(data)

    def _finalizar_bloque(self):
        if self._bloque_actual:
            texto = re.sub(r"\s+", " ", "".join(self._texto_actual)).strip()
            if texto:
                self.bloques.append((self._bloque_actual, texto))
                if self._bloque_actual == "h1" and not self.titulo:
                    self.titulo = texto
        self._bloque_actual = None
        self._texto_actual = []

    def cerrar(self):
        self.close()
        self._finalizar_bloque()
        if not self.titulo:
            self.titulo = re.sub(r"\s+", " ", "".join(self._titulo_doc)).strip()

def extraer_texto_html(html: str) -> str:
    """Convierte HTML a texto legible, conservando encabezados, listas y tablas."""
    extractor = _ExtractorArticulo()
    extractor.feed(html)
    extractor.cerrar()
    return _formatear_bloques(extractor.bloques)


def _formatear_bloques(bloques: list) -> str:
    lineas = []
    for etiqueta, texto in bloques:
        if etiqueta == "h1":
            continue
        if etiqueta == "infobox":
            lineas.append(f"- {texto}")
        elif etiqueta.startswith("h") and etiqueta[1:].isdigit():
            nivel = int(etiqueta[1:])
            lineas.append(f"{'#' * nivel} {texto}")
        elif etiqueta == "li":
            lineas.append(f"- {texto}")
        elif etiqueta == "blockquote":
            lineas.append(f"> {texto}")
        elif etiqueta == "tr":
            lineas.append(f"| {texto} |")
        else:
            lineas.append(texto)
    return "\n\n".join(lineas).strip()


def _crear_ficha_breve(bloques: list) -> str:
    """Selecciona extractos de apertura sin resumir ni reformular el artículo."""
    extractos = [
        texto
        for etiqueta, texto in bloques
        if etiqueta in {"p", "li", "blockquote"} and len(texto) >= 40
    ][:3]
    if not extractos:
        return ""
    lineas = ["Ficha breve (extractos iniciales de la wiki):"]
    for extracto in extractos:
        if len(extracto) > 320:
            extracto = extracto[:320].rsplit(" ", 1)[0] + "..."
        lineas.append(f"- {extracto}")
    return "\n".join(lineas)


def _limitar_articulo(texto: str) -> str:
    if len(texto) <= MAX_CARACTERES_ARTICULO:
        return texto
    texto_cortado = texto[:MAX_CARACTERES_ARTICULO]
    ultimo_espacio = texto_cortado.rfind(" ")
    if ultimo_espacio >= MAX_CARACTERES_ARTICULO * 0.8:
        texto_cortado = texto_cortado[:ultimo_espacio]
    return texto_cortado.rstrip() + "\n[Contenido truncado por límite de contexto.]"


def sanitizar_busqueda(termino: str) -> str:
    """Limpia el término extraído por el LLM para optimizar la búsqueda en Kiwix."""
    termino = re.sub(r'[^\w\s]', '', termino)
    palabras = termino.split()
    return " ".join(palabras[:5])


def _normalizar_titulo_busqueda(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.casefold())
    texto = "".join(caracter for caracter in texto if not unicodedata.combining(caracter))
    return " ".join(re.sub(r"[^\w\s]", " ", texto).split())


def _obtener_termino_sugerido(termino: str) -> str:
    """Usa las sugerencias de Kiwix para corregir y precisar el término de búsqueda."""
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
        return termino

    if not isinstance(sugerencias, list):
        logger.warning("Kiwix devolvió un formato de sugerencias inesperado.")
        return termino

    titulos_sugeridos = [
        sugerencia["value"].strip()
        for sugerencia in sugerencias
        if isinstance(sugerencia, dict)
        and sugerencia.get("kind") == "path"
        and isinstance(sugerencia.get("value"), str)
        and sugerencia["value"].strip()
    ]
    if not titulos_sugeridos:
        return termino

    termino_normalizado = _normalizar_titulo_busqueda(termino)
    return next(
        (
            titulo
            for titulo in titulos_sugeridos
            if _normalizar_titulo_busqueda(titulo) == termino_normalizado
        ),
        titulos_sugeridos[0],
    )


def ejecutar_recuperacion_kiwix(query: str) -> str:
    """Busca en Kiwix y devuelve hasta dos artículos en formato estructurado."""
    query_limpia = sanitizar_busqueda(query)
    termino_busqueda = _obtener_termino_sugerido(query_limpia)
    endpoint_busqueda = f"{KIWIX_BASE_URL}/search"
    parametros_busqueda = {
        "books.name": KIWIX_BOOK_NAME,
        "pattern": termino_busqueda,
        "userlang": "es",
    }
    
    try:
        res = requests.get(endpoint_busqueda, params=parametros_busqueda, timeout=4)
        if res.status_code != 200:
            return f"ERROR: Kiwix respondió con código HTTP {res.status_code}"
        res.encoding = 'utf-8'    
        html_busqueda = res.text
        extractor_enlaces = _ExtractorEnlacesBusqueda()
        extractor_enlaces.feed(html_busqueda)
        resultados = extractor_enlaces.enlaces
        
        if not resultados:
            return "No se encontraron artículos específicos en los resultados de búsqueda local."
            
        titulo_buscado = _normalizar_titulo_busqueda(termino_busqueda)
        coincidencia_exacta = next(
            (
                enlace for enlace, titulo in resultados
                if _normalizar_titulo_busqueda(titulo) == titulo_buscado
            ),
            None,
        )
        enlaces_ordenados = [enlace for enlace, _ in resultados]
        if coincidencia_exacta:
            enlaces_ordenados = [coincidencia_exacta] + [
                enlace for enlace in enlaces_ordenados if enlace != coincidencia_exacta
            ]
        enlaces_unicos = list(dict.fromkeys(enlaces_ordenados))[:2]
        contexto_combinado = ""
        fuentes_usadas = []
        
        for enlace in enlaces_unicos:
            url_articulo = f"{KIWIX_BASE_URL}{enlace}"
            res_articulo = requests.get(url_articulo, timeout=4)
            if res_articulo.status_code == 200:
                res_articulo.encoding = res_articulo.apparent_encoding
                html_articulo = res_articulo.text
                extractor_articulo = _ExtractorArticulo()
                extractor_articulo.feed(html_articulo)
                extractor_articulo.cerrar()

                titulo_busqueda = next(
                    (titulo for resultado, titulo in resultados if resultado == enlace),
                    "",
                )
                titulo = extractor_articulo.titulo or titulo_busqueda or enlace
                texto_estructurado = _formatear_bloques(extractor_articulo.bloques)
                if not texto_estructurado:
                    texto_estructurado = extraer_texto_html(html_articulo)
                ficha_breve = _crear_ficha_breve(extractor_articulo.bloques)
                secciones = [
                    f"### Artículo: {titulo}",
                    f"Fuente: {url_articulo}",
                ]
                if ficha_breve:
                    secciones.append(ficha_breve)
                if texto_estructurado:
                    secciones.append(
                        f"Contenido estructurado:\n{texto_estructurado}"
                    )
                contexto_combinado += (
                    "\n\n" + _limitar_articulo("\n\n".join(secciones)) + "\n"
                )
                fuentes_usadas.append(url_articulo)
                
        if not contexto_combinado:
            return "Se encontraron enlaces pero no se pudo cargar el contenido de los artículos."
        return f"Fuentes locales consultadas: {', '.join(fuentes_usadas)}\n{contexto_combinado}"
    except requests.exceptions.RequestException as e:
        return f"ERROR: No se pudo conectar con Kiwix en {KIWIX_BASE_URL} ({e})."