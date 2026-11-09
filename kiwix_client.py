"""
MÓDULO: kiwix_client.py
DESCRIPCIÓN: Funciones de búsqueda y extracción de contenido desde Kiwix-serve.
"""

import logging
import re
import requests
import unicodedata
from html.parser import HTMLParser
from config import KIWIX_BASE_URL

logger = logging.getLogger(__name__)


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


class _ExtractorTextoHTML(HTMLParser):
    """Extrae texto legible y omite contenido no visible para el usuario."""

    _ETIQUETAS_IGNORADAS = {"script", "style", "noscript", "template"}
    _ETIQUETAS_SEPARADORAS = {
        "address", "article", "aside", "blockquote", "br", "dd", "div", "dl",
        "dt", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header",
        "li", "main", "ol", "p", "section", "table", "td", "th", "tr", "ul",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes = []
        self._etiquetas_ignoradas = []

    def handle_starttag(self, tag, attrs):
        if self._etiquetas_ignoradas:
            if tag in self._ETIQUETAS_IGNORADAS:
                self._etiquetas_ignoradas.append(tag)
            return
        if tag in self._ETIQUETAS_IGNORADAS:
            self._etiquetas_ignoradas.append(tag)
        elif tag in self._ETIQUETAS_SEPARADORAS:
            self.partes.append(" ")

    def handle_endtag(self, tag):
        if self._etiquetas_ignoradas:
            if tag in self._etiquetas_ignoradas:
                indice = len(self._etiquetas_ignoradas) - 1 - self._etiquetas_ignoradas[::-1].index(tag)
                del self._etiquetas_ignoradas[indice:]
            return
        if tag in self._ETIQUETAS_SEPARADORAS:
            self.partes.append(" ")

    def handle_data(self, data):
        if not self._etiquetas_ignoradas:
            self.partes.append(data)


def extraer_texto_html(html: str) -> str:
    """Convierte una página HTML en texto plano legible para el modelo."""
    extractor = _ExtractorTextoHTML()
    extractor.feed(html)
    extractor.close()
    return re.sub(r"\s+", " ", "".join(extractor.partes)).strip()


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
        "content": "wikipedia",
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
    """Busca en Kiwix, extrae los enlaces del Top 2 y combina su contenido."""
    query_limpia = sanitizar_busqueda(query)
    termino_busqueda = _obtener_termino_sugerido(query_limpia)
    endpoint_busqueda = f"{KIWIX_BASE_URL}/search"
    parametros_busqueda = {
        "books.name": "wikipedia",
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
                texto_plano = extraer_texto_html(html_articulo)
                
                if len(texto_plano) > 500:
                    texto_plano = texto_plano[:500] + "..."
                    
                contexto_combinado += f"\n[Artículo: {url_articulo}]\n{texto_plano}\n"
                fuentes_usadas.append(url_articulo)
                
        if not contexto_combinado:
            return "Se encontraron enlaces pero no se pudo cargar el contenido de los artículos."
        return f"Fuentes locales consultadas: {', '.join(fuentes_usadas)}\n{contexto_combinado}"
    except requests.exceptions.RequestException as e:
        return f"ERROR: No se pudo conectar con Kiwix en el puerto 8080 ({e})."