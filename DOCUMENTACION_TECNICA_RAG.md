# Documentación técnica del asistente RAG local

**Proyecto:** asistente de consola offline con recuperación documental
**Fecha de revisión:** 2 de diciembre de 2026
**Ámbito:** `main.py`, `agent.py`, `config.py`, `kiwix_client.py`, `consulta.py`, `evaluar3.0.py`, `test_evaluar3.py`, `test_debug.py`, `resultados_eval.json` y `requirements.txt`

## 1. Descripción general

El proyecto implementa un asistente conversacional local para Windows. Combina:

- **llama.cpp:** genera decisiones y respuestas mediante un modelo GGUF.
- **Kiwix:** sirve una enciclopedia Wikipedia española local desde un archivo ZIM.
- **Python:** coordina arranque, memoria conversacional, decisión de búsqueda y recuperación documental.

No utiliza embeddings, una base vectorial ni reranking semántico. La recuperación se basa en sugerencias y búsqueda textual de Kiwix, enlaces HTML, extracción de secciones y selección por coincidencia de términos.

Los servicios predeterminados usan `localhost`; por tanto, no se realiza una consulta externa si no se cambian las variables de entorno ni los endpoints.

## 2. Componentes

| Componente | Responsabilidad |
|---|---|
| `main.py` | Resuelve recursos, inicia Kiwix y llama-server, espera los servicios y ejecuta la consola. |
| `agent.py` | Decide si buscar o responder directamente, gestiona el contexto y mantiene el historial. |
| `config.py` | Define el puerto y endpoint LLM, el alias del modelo, Kiwix y el límite de historial. |
| `kiwix_client.py` | Normaliza consultas, consulta Kiwix, limpia HTML y selecciona el contexto relevante. |
| `consulta.py` | Prueba manualmente normalización y sanitización de consultas. |
| `test_debug.py` | Realiza una recuperación manual fija sobre “Simon bolivar”. |
| `evaluar3.0.py` | Compara variantes con recuperación y una línea base del modelo sin Kiwix. |
| `resultados_eval.json` | Conserva el detalle de las repeticiones del banco de evaluación. |

## 3. Flujo de ejecución

### 3.1 Arranque

1. `main.py` determina `BASE_DIR` desde el archivo fuente o desde el ejecutable distribuido.
2. Comprueba que existan el ZIM y el modelo GGUF.
3. Inicia `bin\kiwix-serve.exe` en `localhost:8080`.
4. Espera una respuesta HTTP válida de Kiwix.
5. Inicia `bin\llama-server.exe` con:
   - modelo `modelos\qwen.gguf`;
   - puerto `LLAMA_PORT`, predeterminado `11435`;
   - alias `qwen-local`;
   - contexto `4096`;
   - dos hilos.
6. Consulta `/v1/models` y exige que aparezca el alias configurado.
7. Abre el bucle interactivo.

Al salir o recibir `Ctrl+C`, registra ambos procesos para cerrarlos durante la terminación. Cada proceso recibe `terminate()` y dispone de tres segundos antes de `kill()`.

### 3.2 Decisión

`agent.py` usa una sola línea de decisión:

```text
BUSCAR: <tema> | <aspecto>
DIRECTO
```

El agente:

1. Añade el prompt de decisión y el historial reciente.
2. Añade `/no_think` a la pregunta para desactivar razonamiento visible en Qwen3.
3. Solicita temperatura `0.1`, `top_p` `0.8`, `top_k` `20` y `max_tokens` `48`.
4. Intenta enviar una gramática GBNF para restringir la salida.
5. Si el servidor no admite gramática, reintenta sin ella.
6. Solo acepta `DIRECTO` si la pregunta parece charla corta o saludo.
7. Ante una salida rota o dudosa, usa las palabras clave de la pregunta como búsqueda segura.

El tema debe tener entre una y cuatro palabras conceptuales y el aspecto describe qué dato se desea. La historia permite resolver pronombres como “él”, “eso” o “¿y cuándo murió?”.

### 3.3 Recuperación

Si se decide buscar:

1. `ejecutar_recuperacion_kiwix(tema, aspecto)` limpia el tema.
2. Solicita sugerencias a `/suggest`.
3. Busca en `/search` usando el libro `wikipedia` e idioma español.
4. Descarta desambiguaciones y extrae hasta cuatro enlaces candidatos.
5. Descarga como máximo dos artículos útiles.
6. Si no hay datos útiles, usa las palabras clave de la pregunta original como segundo intento.
7. Cada búsqueda utiliza un timeout HTTP de cuatro segundos.

Si no se obtiene contexto utilizable, el agente responde que no encontró información en la enciclopedia local y no vuelve a invocar al modelo.

### 3.4 Respuesta

La fase de generación recibe:

- respuestas de búsqueda: temperatura `0.7`, `top_p` `0.8`, `top_k` `20`, `presence_penalty` `1.0` y `max_tokens` `700`;
- respuestas directas: los mismos parámetros de muestreo;
- contexto limitado a `8000` caracteres por defecto en `agent.py`;
- máximo cinco frases para respuestas con contexto, salvo petición de detalle.

`MAX_CONTEXTO_CHARS` puede existir en `config.py`, pero no está definido actualmente; si falta, `agent.py` usa `8000`. `MAX_CONTEXTO_CHARS` es solo un límite adicional sobre el contexto enviado al modelo.

## 4. Recuperación documental

### 4.1 Extracción HTML

El extractor conserva:

- título;
- infobox;
- encabezados H1-H6;
- párrafos;
- listas;
- citas en bloque.

Descarta scripts, navegación, formularios, imágenes, SVG, audio, vídeo, referencias, notas, tablas auxiliares, galerías y elementos ocultos. También deja de leer artículos al llegar a referencias, bibliografía, enlaces externos u otras secciones terminales reconocidas.

También elimina citas numéricas, caracteres invisibles, espacios duplicados y boilerplate conocido. Los bloques cortos, vacíos o duplicados se descartan.

### 4.2 Selección por relevancia

El infobox tiene un límite propio de `700` caracteres. Los dos artículos útiles tienen presupuestos independientes:

| Orden | Presupuesto |
|---|---|
| Primero | `4500` caracteres |
| Segundo | `2500` caracteres |

La introducción puede ocupar hasta la mitad del presupuesto. Las secciones se puntúan según coincidencias normalizadas con el tema y el aspecto. Se privilegiarían primero los títulos relevantes y después el resto por posición.

El texto se empaqueta por bloques completos. Las secciones largas pueden incluir el marcador `[Contenido truncado por límite de contexto.]`; por ello, el contexto final puede exceder ligeramente el presupuesto estructural por encabezados y metadatos.

## 5. Configuración

| Ajuste | Valor predeterminado | Configuración |
|---|---|---|
| Puerto llama-server | `11435` | `LLAMA_PORT` |
| Endpoint OpenAI | `http://localhost:11435/v1` | `LLAMA_BASE_URL` o derivado de `LLAMA_PORT` |
| Alias del modelo | `qwen-local` | `MODEL_NAME` |
| URL Kiwix | `http://localhost:8080` | `KIWIX_BASE_URL` |
| Libro ZIM | `wikipedia` | `KIWIX_BOOK_NAME` |
| Historial máximo | `10` mensajes | `MAX_HISTORIAL` |
| Contexto llama-server | `4096` | argumento `-c` |
| Hilos llama-server | `2` | argumento `-t` |

Ejemplo en PowerShell:

```powershell
$env:LLAMA_PORT = "11435"
$env:LLAMA_BASE_URL = "http://localhost:11435/v1"
$env:KIWIX_BASE_URL = "http://localhost:8080"
$env:KIWIX_BOOK_NAME = "wikipedia"
python main.py
```

`offline_token` es una clave ficticia necesaria para la API clásica de OpenAI `0.28.0`; no implementa autenticación.

No hay validación que impida configurar `LLAMA_PORT` y `LLAMA_BASE_URL` con destinos distintos. Esta combinación debe evitarse.

## 6. Historial y memoria

`historial_chat` es una lista global que contiene pares:

```text
{"role": "user", "content": pregunta}
{"role": "assistant", "content": respuesta}
```

El máximo global es `10` mensajes, cinco pares como máximo. Las fases usan ventanas diferentes:

- decisión: hasta seis mensajes, respuestas cortadas a 300 caracteres;
- generación: hasta cuatro mensajes, respuestas cortadas a 400 caracteres.

No existe persistencia en disco. El historial se pierde al cerrar el proceso y no contiene identificadores de usuario.

## 7. Ejecución y comprobaciones

```powershell
python -m pip install -r requirements.txt
python main.py
```

Dependencias actuales:

- `openai==0.28.0`
- `requests==2.34.2`
- `Nuitka==4.3.5` como herramienta opcional de compilación

Prueba manual de recuperación:

```powershell
python test_debug.py
```

Utilidad interactiva:

```powershell
python consulta.py
```

Banco de evaluación:

```powershell
python evaluar3.0.py
python evaluar3.0.py --variantes base,thinking --casos tesla,hierro -v
python evaluar3.0.py --variantes base,sin_kiwix --casos tesla,hierro -v
python evaluar3.0.py --rep 3 --out resultados_eval.json
```

La evaluación utiliza los casos definidos en `evaluar3.0.py`, que incluyen hechos, conversaciones cortas y entradas inexistentes.

#### 7.1 Propósito y alcance

`evaluar3.0.py` compara configuraciones del agente sobre las mismas preguntas. Para cada variante reinicia la memoria, ejecuta todos los casos seleccionados y conserva tanto la respuesta final como los datos de decisión y recuperación. Puede repetir el banco varias veces para observar variaciones debidas al muestreo.

La ejecución calcula primero si la respuesta cumple las claves esperadas y si la decisión coincide con el tipo de caso. Después clasifica los fallos para localizar la fase responsable:

| Clase | Significado |
|---|---|
| `DECISION` | seleccionó `BUSCAR` cuando debía usar `DIRECTO`, o al contrario |
| `RETRIEVAL` | el dato esperado no apareció en el contexto recuperado |
| `GENERACION` | el dato apareció en el contexto, pero el modelo no lo utilizó |
| `CONOCIMIENTO` | ocurrió en `sin_kiwix` y el modelo sin recuperación no respondió correctamente |
| `ALUCINACION` | una entidad inexistente no produjo una negativa válida |

#### 7.2 Opciones de ejecución

| Opción | Uso |
|---|---|
| `--variantes` | Lista las variantes separadas por comas |
| `--casos` | Lista los casos separados por comas |
| `--rep` | Número de ejecuciones repetidas del conjunto |
| `--out` | Ruta del archivo JSON de salida |
| `-v`, `--verbose` | Muestra la respuesta inicial de cada fallo |
| `--sin-calentar` | Evita la ejecución preliminar de calentamiento |

Ejemplo dirigido:

```powershell
python evaluar3.0.py --variantes base,sin_kiwix --casos tesla,hierro --rep 3 -v --out resultados_eval.json
```

`--rep 3` repite cada caso tres veces y guarda cada repetición bajo `rep: 0`, `rep: 1` y `rep: 2`. Con temperatura distinta de cero, las repeticiones permiten observar variación en la generación.

#### 7.3 Variantes

| Variante | Cambio aplicado |
|---|---|
| `base` | Usa los ajustes actuales de `agent.py` |
| `sin_kiwix` | Responde por conocimiento interno sin decisión ni recuperación |
| `sin_gramatica` | Desactiva la gramática GBNF de decisión |
| `sin_foco` | Elimina el foco tema/aspecto en la recuperación |
| `con_reintentos` | Activa comprobación de cobertura y una segunda búsqueda |
| `conocimiento` | Utiliza el prompt alternativo de conocimiento |
| `temp_baja` | Cambia la temperatura de respuesta a `0.3` |
| `ctx_corto` | Limita el contexto a `4000` caracteres |
| `thinking` | Cambia parámetros de muestreo para razonamiento |

`sin_kiwix` no tiene una decisión verificable. Por ello `accion_ok` es `null` y no se incluye en el porcentaje de decisiones. Las respuestas factuales incorrectas se clasifican como `CONOCIMIENTO`.

#### 7.4 Bancos de casos

Los casos pueden contener uno o varios turnos. Los turnos consecutivos comparten historial dentro del mismo caso. Esto permite comprobar referencias conversacionales como “¿y dónde nació?” o “¿y cuándo murió?”.

Las claves esperadas son grupos de alternativas. Cada grupo admite varias expresiones normalizadas y la respuesta solo cumple el caso cuando contiene al menos una alternativa de cada grupo. La normalización elimina mayúsculas y tildes.

Los casos existentes cubren:

- hechos históricos y geográficos;
- respuestas científicas;
- seguimiento conversacional;
- saludos y despedidas;
- peticiones directas de texto o código;
- una entidad inexistente que debe producir una negativa.

#### 7.5 Campos del resumen de consola

Al finalizar, la tabla muestra:

- `acción%`: porcentaje de decisiones correctas, excluyendo `sin_kiwix`;
- `claves%`: porcentaje de respuestas que contienen las claves esperadas;
- `idioma%`: porcentaje de respuestas sin caracteres CJK inesperados;
- `retr.`: cantidad de fallos `RETRIEVAL`;
- `gen.`: cantidad de fallos `GENERACION` y `ALUCINACION`;
- `conoc.`: cantidad de fallos `CONOCIMIENTO`;
- `med(s)`: mediana de tiempo de ejecución por turno.

No se deben interpretar estas cifras como porcentaje de éxito general si no se conoce el número de repeticiones y casos seleccionados.

#### 7.6 Estructura de `resultados_eval.json`

La raíz es un objeto indexado por variante. Cada variante contiene una lista de objetos, cada uno por turno:

| Campo | Significado |
|---|---|
| `pregunta` | Texto enviado al agente |
| `respuesta` | Texto generado |
| `segundos` | Tiempo medido del turno |
| `accion` | Decisión registrada: `buscar`, `directo` o `sin_kiwix` |
| `tema` | Tema extraído por el decodificador |
| `aspecto` | Aspecto solicitado por la pregunta |
| `accion_ok` | Coincidencia con la acción esperada; `null` sin Kiwix |
| `claves_ok` | Cumplimiento de todas las claves esperadas |
| `idioma_ok` | Ausencia de caracteres CJK inesperados |
| `en_contexto` | Presencia de las claves en el contexto recuperado |
| `ctx_chars` | Caracteres disponibles en el contexto |
| `titulos` | Encabezados de secciones o títulos recuperados |
| `cobertura` | Cobertura numérica calculada sobre el contexto |
| `reintento` | Indica si hubo más de una búsqueda |
| `fallo` | Clasificación principal del error, o `null` |
| `caso` | Identificador del caso del banco |
| `rep` | Índice de repetición |

Para interpretar un error:

1. revise `accion_ok` y `fallo`;
2. compare `en_contexto` con `ctx_chars` y `titulos`;
3. lea `respuesta` para confirmar si la clave faltó o fue mal presentada;
4. use varias repeticiones antes de atribuir el cambio a una configuración.

## 8. Seguridad y privacidad

- Los endpoints predeterminados quedan en loopback.
- Sobrescribir `LLAMA_BASE_URL` o `KIWIX_BASE_URL` puede enviar tráfico a otro equipo.
- No hay cifrado explícito entre los componentes ni autenticación interna.
- No hay control de acceso, aislamiento de sesiones ni persistencia segura.
- Las respuestas son probabilísticas y pueden ser incorrectas o quedar desactualizadas por la versión del ZIM.
- El sistema no debe usarse como única fuente para decisiones críticas.

## 9. Limitaciones conocidas

- La gramática mejora el formato de decisión, pero el servidor debe reconocer el parámetro `grammar`.
- Las respuestas directas no se validan contra el ZIM.
- La recuperación puede omitir datos si el HTML o el índice no coincide con el tema.
- Un artículo puede ser mal clasificado como desambiguación.
- El fallo de una frase o dato no permite identificar sin ambigüedad si la causa fue el contexto o el modelo.
- No existe citación por afirmación ni verificación factual automática.
- No existe interfaz web, API HTTP ni soporte multiusuario.

## 10. Referencia de fuentes

- [main.py](./main.py)
- [agent.py](./agent.py)
- [config.py](./config.py)
- [kiwix_client.py](./kiwix_client.py)
- [evaluar3.0.py](./evaluar3.0.py)
- [test_evaluar3.py](./test_evaluar3.py)
- [resultados_eval.json](./resultados_eval.json)
- [requirements.txt](./requirements.txt)
