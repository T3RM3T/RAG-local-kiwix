# Documentación técnica del asistente RAG local

**Proyecto:** asistente de consola con recuperación local de documentos  
**Fecha de revisión:** 30 de noviembre de 2026  
**Ámbito:** `main.py`, `agent.py`, `config.py`, `kiwix_client.py`, `consulta.py`, `test_debug.py` y `requirements.txt`

## 1. Descripción general

El proyecto implementa un asistente conversacional offline para Windows. El agente recibe una pregunta, decide si puede responder con el historial o si necesita consultar Wikipedia y, cuando corresponde, recupera artículos desde una instancia local de Kiwix.

La recuperación no utiliza embeddings, vectores ni un índice semántico. El proceso se basa en:

- sugerencias y búsqueda textual de Kiwix;
- análisis de enlaces y contenido HTML;
- selección de secciones por coincidencia con los términos de consulta;
- generación de texto por un modelo GGUF atendido por llama.cpp.

Los servicios requeridos pueden ejecutarse sin publicar datos en una plataforma externa, siempre que todas las variables de configuración apunten a servicios locales.

## 2. Componentes

| Componente | Ubicación | Responsabilidad |
|---|---|---|
| Orquestador | `main.py` | Resuelve rutas, inicia Kiwix y llama-server, valida los servicios y ejecuta la consola. |
| Agente | `agent.py` | Coordina las dos fases de la conversación, recupera contexto y administra el historial. |
| Configuración | `config.py` | Define el endpoint OpenAI compatible, el alias del modelo, las variables de Kiwix y el límite del historial. |
| Cliente de conocimiento | `kiwix_client.py` | Obtiene sugerencias, busca artículos, limpia HTML y selecciona bloques relevantes. |
| Utilidad de consultas | `consulta.py` | Permite probar interactivamente normalización y sanitización de términos. |
| Prueba manual de Kiwix | `test_debug.py` | Ejecuta una recuperación aislada con el término `Simon bolivar`. |
| Dependencias | `requirements.txt` | Declara el cliente OpenAI, Requests y la herramienta de compilación Nuitka. |

### Recursos ejecutables

La distribución esperada contiene:

```text
RAG\
  bin\
    kiwix-serve.exe
    llama-server.exe
  datos\
    wikipedia.zim
  modelos\
    qwen.gguf
```

No se requiere instalar otro servidor LLM o motor de búsqueda cuando se utilizan estos ejecutables y recursos incluidos.

## 3. Flujo de ejecución

### 3.1 Inicio

1. `main.py` determina la carpeta base. Cuando se ejecuta como archivo fuente, utiliza la ubicación de `main.py`; en una distribución compilada, usa la ubicación del ejecutable.
2. Comprueba la existencia del ZIM y el modelo GGUF.
3. Inicia `kiwix-serve.exe` en `http://localhost:8080`.
4. Espera una respuesta HTTP válida del puerto `8080`.
5. Inicia `llama-server.exe` con:
   - el modelo definido por `--modelo`;
   - el puerto definido por `LLAMA_PORT`;
   - el alias definido por `MODEL_NAME`;
   - una ventana de contexto de `4096`;
   - dos hilos.
6. Solicita `/v1/models` y verifica que el servidor anuncie el alias esperado.
7. Abre el bucle interactivo.

Al finalizar o recibir una interrupción, se solicita la terminación de ambos procesos. Cada proceso dispone de tres segundos para cerrarse antes de ser terminado por fuerza.

### 3.2 Procesamiento de una pregunta

El agente realiza dos posibles fases:

1. Construye un primer prompt que incluye el historial y la pregunta.
2. Solicita al modelo una decisión con temperatura `0.0`.
3. Si la salida coincide con `ACCION: BUSCAR[...]`, sanitiza el término y consulta Kiwix.
4. Si la salida coincide con `RESPUESTA: ...`, la devuelve directamente.
5. Si no coincide con ninguno de los formatos, devuelve la salida original del modelo.
6. Si existió una búsqueda, realiza una segunda generación con el contexto local.
7. Agrega la pregunta y la respuesta final al historial.

El patrón reconoce variantes con acento en `ACCIÓN` y permite texto previo seguido de la acción. La respuesta directa solo se reconoce si comienza por `RESPUESTA:`.

## 4. Configuración

### 4.1 Variables y constantes

| Ajuste | Valor predeterminado | Origen/configuración |
|---|---|---|
| Puerto LLM | `11435` | `LLAMA_PORT` |
| URL base OpenAI | `http://localhost:11435/v1` | `LLAMA_BASE_URL` o `LLAMA_PORT` |
| Alias del modelo | `qwen-local` | Constante `MODEL_NAME` |
| URL de Kiwix | `http://localhost:8080` | `KIWIX_BASE_URL` |
| Libro ZIM | `wikipedia` | `KIWIX_BOOK_NAME` |
| Historial máximo | `10` mensajes | Constante `MAX_HISTORIAL` |
| Contexto llama-server | `4096` | Argumento `-c` de `main.py` |
| Hilos llama-server | `2` | Argumento `-t` de `main.py` |

Ejemplos de configuración en PowerShell:

```powershell
$env:LLAMA_PORT = "11435"
$env:LLAMA_BASE_URL = "http://localhost:11435/v1"
$env:KIWIX_BASE_URL = "http://localhost:8080"
$env:KIWIX_BOOK_NAME = "wikipedia"
python main.py
```

El cliente clásico de OpenAI se configura con:

```python
openai.api_base = "http://localhost:11435/v1"
openai.api_key = "offline_token"
```

`offline_token` es un valor requerido por `openai==0.28.0`; no habilita autenticación ni protege el servidor.

## 5. Recuperación documental

### 5.1 Sanitización de consultas

`sanitizar_busqueda()` elimina puntuación, conserva palabras separadas y utiliza como máximo las primeras cinco palabras. Puede alterar nombres o consultas que dependan de signos específicos.

`_normalizar_titulo_busqueda()` convierte el texto a minúsculas, elimina acentos y puntuación y reemplaza espacios múltiples. Esta normalización solo se usa para comparar títulos y no modifica el documento original.

### 5.2 Estrategia de búsqueda

Para un término recibido:

1. Se solicita una sugerencia a `/suggest` con idioma `es`.
2. Si falla o no devuelve títulos válidos, se conserva el término original.
3. Se consulta `/search` con `books.name=wikipedia`, el patrón y `userlang=es`.
4. Se extraen enlaces cuyo identificador comienza por `/content/`.
5. Se prioriza un título cuya versión normalizada coincida exactamente con la sugerencia.
6. Se prueban hasta cuatro enlaces únicos.
7. Se descargan como máximo dos artículos útiles.

Todas las solicitudes HTTP usan un timeout de cuatro segundos.

### 5.3 Extracción HTML

El extractor conserva:

- título del documento;
- infobox;
- encabezados;
- párrafos;
- listas;
- citas en bloque.

Descarta scripts, navegación, formularios, imágenes, tablas auxiliares, notas, referencias, tablas de navegación y elementos ocultos o con contenido vacío. Además, deja de procesar después de secciones terminales como referencias, notas, bibliografía o enlaces externos.

El código elimina citas numéricas, texto invisible, espacios duplicados y ciertos textos de introducción repetitivos. Los encabezados sin contenido se eliminan y los bloques muy cortos o duplicados se descartan.

### 5.4 Selección y presupuesto

Los dos artículos admitidos reciben presupuestos independientes:

| Orden | Presupuesto máximo |
|---|---|
| Primer artículo | `4500` caracteres |
| Segundo artículo | `2500` caracteres |

El infobox tiene un presupuesto propio de hasta `700` caracteres. Las secciones se puntúan por coincidencias con los primeros cinco caracteres de términos normalizados relevantes. La selección privilegia la introducción y después las secciones con mayor puntuación.

El empaquetado incluye bloques completos y no corta párrafos. `_limitar_articulo()` puede agregar un marcador de truncamiento si el texto final supera el límite. Por ello, el contenido incluido puede superar ligeramente el presupuesto estructural por encabezados, fuente y marcador.

## 6. Historial y memoria

`historial_chat` es una lista global mantenida por `agent.py`. Cada turno agregado contiene:

```text
{"role": "user", "content": pregunta}
{"role": "assistant", "content": respuesta}
```

El máximo de `MAX_HISTORIAL` es `10` mensajes, equivalente a cinco pares de usuario/asistente como máximo. Cuando se supera el límite, se conserva únicamente la porción final.

No existe persistencia en disco ni aislamiento de sesiones. El historial se pierde al cerrar el proceso y no incluye identificadores de usuario.

## 7. Respuestas y límites de generación

Las llamadas a `openai.ChatCompletion.create()` no envían `max_tokens`. Por ello:

- el proyecto no impone límites separados de 100 o 180 tokens;
- el servidor llama.cpp determina el límite efectivo de salida según su configuración;
- `-c 4096` configura el contexto para el prompt y la generación;
- el límite de contexto no debe interpretarse como un límite exclusivo de los caracteres producidos por el modelo.

La primera llamada usa temperatura `0.0`; la segunda también usa esa temperatura. Esta selección reduce variabilidad, pero no garantiza una respuesta libre de errores o alucinaciones.

## 8. Ejecución

### 8.1 Instalación

Desde PowerShell y dentro de `RAG`:

```powershell
python -m pip install -r requirements.txt
python main.py
```

Las dependencias de ejecución son:

- `openai==0.28.0`
- `requests==2.34.2`

`Nuitka==4.3.5` es una dependencia de compilación y no es necesaria para ejecutar los archivos Python.

### 8.2 Opciones de inicio

```powershell
python main.py --zim "C:\ruta\wiki.zim" --modelo "C:\ruta\modelo.gguf"
```

Las rutas de los ejecutables `kiwix-serve.exe` y `llama-server.exe` siguen resolviéndose dentro de `bin`.

### 8.3 Comandos de consola

Durante el chat se puede escribir `salir`, `exit` o `quit`. `Ctrl+C` también detiene el bucle.

## 9. Comprobaciones manuales

### Recuperación de Kiwix

```powershell
python test_debug.py
```

El script consulta `Simon bolivar` y muestra el contexto obtenido. Requiere que Kiwix esté disponible en `KIWIX_BASE_URL`.

### Utilidades de consultas

```powershell
python consulta.py
```

Permite probar normalización y sanitización. Es un menú interactivo y no una suite automatizada.

No se observó un framework de pruebas ni archivos de prueba unitarios. Las pruebas deberían cubrir el agente, el parser HTML, el historial y los errores de conexión antes de considerar el sistema listo para producción.

## 10. Seguridad y privacidad

- Los endpoints predeterminados están en `localhost`.
- Sobrescribir `LLAMA_BASE_URL` o `KIWIX_BASE_URL` puede enviar preguntas o solicitudes a otro equipo.
- El ZIM, el modelo y el servicio no cifran el transporte por sí mismos si se exponen fuera de loopback.
- Las respuestas no se persistentes por el proyecto, pero podrían quedar registradas por herramientas externas o por el sistema operativo.
- El agente acepta exclusivamente texto de consola y no contiene autenticación ni autorización.
- No debe utilizarse como fuente única de verificación para datos críticos.

## 11. Limitaciones conocidas

- La recuperación depende de la calidad y estructura del HTML servido por Kiwix.
- El contenido recuperado puede omitir información si no coincide con los términos normalizados.
- Los resultados pueden incluir datos desactualizados del ZIM.
- El agente puede desviarse si el modelo no respeta los formatos `ACCION` o `RESPUESTA`.
- Los errores se devuelven como texto y no generan un registro persistente.
- No existe reranking semántico, control de citas por afirmación ni validación factual automática.
- No existe API HTTP, interfaz web ni soporte multiusuario.

## 12. Referencia de fuentes

- [main.py](./main.py)
- [agent.py](./agent.py)
- [config.py](./config.py)
- [kiwix_client.py](./kiwix_client.py)
- [consulta.py](./consulta.py)
- [test_debug.py](./test_debug.py)
- [requirements.txt](./requirements.txt)
