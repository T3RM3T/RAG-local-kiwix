# Informe técnico del proyecto RAG local

**Documento:** Informe técnico de arquitectura, funcionamiento y calidad  
**Proyecto:** asistente RAG local de Wikipedia en español  
**Fecha de revisión:** 4 de diciembre de 2026  
**Alcance:** código Python, servicios locales, recursos incluidos y resultados de evaluación  
**Estado:** prototipo funcional de escritorio por consola  

---

## 1. Resumen ejecutivo

El proyecto implementa un asistente conversacional que combina recuperación de información local y generación mediante un modelo de lenguaje. Está diseñado para ejecutarse sin consultas a servicios externos: **Kiwix** sirve el contenido de una enciclopedia Wikipedia almacenada en un ZIM y **llama.cpp** ejecuta un modelo GGUF en el equipo.

La aplicación distingue entre:

- mensajes directos o de charla, que no requieren búsqueda;
- preguntas factuales, que se transforman en una consulta de tema y aspecto;
- seguimientos conversacionales, que reutilizan el tema anterior;
- información no encontrada, que produce una negativa controlada;
- errores de arranque o conexión, que se separan de errores de respuesta.

El flujo principal está coordinado por `main.py`, mientras `agent.py` aplica la decisión de búsqueda, `kiwix_client.py` recupera y depura el contexto, y `config.py` concentra los endpoints y límites principales.

La revisión confirma que el sistema puede iniciar ambos motores, conservar temporalmente el historial y responder a partir del ZIM. La evaluación no demuestra comportamiento válido en todos los casos: existe una brecha residual entre recuperación, generación y clasificación de preguntas.

---

## 2. Alcance y objetivos

### 2.1 Objetivo del sistema

Reducir la dependencia de información externa ofreciendo respuestas conversacionales en español apoyadas en una enciclopedia local.

### 2.2 Objetivos técnicos

1. Resolver preguntas sobre hechos históricos, geográficos y científicos.
2. Mantener una conversación breve con referencias al tema anterior.
3. Limitar la generación al contexto recuperado.
4. Evitar inventar datos cuando el ZIM no contiene la respuesta.
5. Ejecutar el modelo y el servidor documental completamente en el equipo.
6. Permitir pruebas repetibles entre configuraciones del agente.

### 2.3 Funcionalidades fuera de alcance

- base vectorial o embeddings;
- reranking semántico;
- API web o interfaz gráfica;
- autenticación y autorización;
- persistencia segura del historial;
- citas verificables por cada afirmación;
- actualización automática del ZIM o del modelo;
- soporte multiusuario;
- moderación avanzada de contenido.

---

## 3. Arquitectura del sistema

```text
Usuario por consola
        |
        v
main.py
  |-- valida ZIM y modelo GGUF
  |-- inicia Kiwix
  |-- inicia llama-server
  |-- ejecuta el bucle de conversación
        |
        v
agent.py
  |-- reconoce charla
  |-- decide BUSCAR o DIRECTO
  |-- mantiene el tema e historial
  |-- genera la respuesta
        |
        +--> kiwix_client.py
        |      |-- consulta sugerencias
        |      |-- busca artículos
        |      |-- limpia HTML
        |      +-- selecciona contexto relevante
        |
        v
llama-server (OpenAI-compatible API)
  |
  v
Respuesta en español
```

### 3.1 Componentes principales

| Componente | Responsabilidad principal | Evidencia de implementación |
|---|---|---|
| `main.py` | Arranque de procesos, esperas de disponibilidad y consola | Orquestador todo-en-uno |
| `config.py` | Endpoints, alias y historial | Variables de entorno y constantes |
| `agent.py` | Decisión, memoria, recuperación y generación | API pública `agente_react_con_memoria()` |
| `kiwix_client.py` | Kiwix, búsqueda, extracción y selección HTML | HTTP, HTMLParser y puntuación textual |
| `evaluar3.0.py` | Banco de casos y análisis por fase | Tres repeticiones sobre variantes |
| `test_evaluar3.py` | Prueba automatizada del modo sin Kiwix | `unittest` con sustitución controlada |
| `main.exe` | Distribución Windows precompilada | Ejecución independiente |

---

## 4. Flujo de ejecución detallado

### 4.1 Arranque

1. `main.py` calcula la ruta base desde el archivo, el ejecutable o el entorno compilado.
2. Comprueba la existencia del ZIM y del modelo antes de iniciar los servicios.
3. Arranca `bin\kiwix-serve.exe` en `localhost:8080`.
4. Espera una respuesta HTTP válida de Kiwix.
5. Arranca `bin\llama-server.exe` con el modelo, el puerto y el alias configurados.
6. Comprueba `/v1/models` y exige que aparezca `qwen-local`.
7. Abre el bucle interactivo.
8. En salida o `Ctrl+C`, aplica limpieza automática de procesos.

La limpieza intenta `terminate()` y concede tres segundos antes de ejecutar `kill()`.

### 4.2 Decisión

`agent.py` reconoce primero una charla pura sin invocar al modelo. Después envía al LLM una instrucción que admite solamente:

```text
BUSCAR: <tema> | <aspecto>
DIRECTO
```

La decisión utiliza temperatura `0.1`, `top_p` `0.8`, `top_k` `20` y 48 tokens. El agente añade `/no_think` para desactivar el razonamiento visible compatible con el modelo Qwen.

Si llama al servidor con gramática GBNF y este rechaza el parámetro, realiza una segunda llamada sin gramática. Si la salida no puede interpretarse como búsqueda válida o como un `DIRECTO` razonable para la pregunta, usa las palabras clave como consulta segura.

### 4.3 Resolución conversacional

El estado `ESTADO["tema"]` conserva el último tema recuperado. Una pregunta sin nombre propio que contiene pronombres o expresiones de seguimiento puede reutilizarlo.

Ejemplo:

```text
¿Quién fue Nikola Tesla?
→ tema: Nikola Tesla

¿y dónde nació?
→ tema heredado: Nikola Tesla
→ aspecto: lugar de nacimiento
```

El mecanismo es determinista, pero no equivale a un modelo completo de memoria semántica. El comportamiento depende de patrones léxicos y del tema inmediatamente recuperado.

### 4.4 Recuperación

El proceso de recuperación realiza:

1. limpieza y limitación del término;
2. consulta de sugerencias de Kiwix;
3. búsqueda con `pattern`;
4. extracción de hasta cuatro enlaces candidatos;
5. descarga de hasta dos artículos;
6. exclusión de desambiguaciones y páginas sin contenido útil;
7. selección de infobox, introducción y secciones relevantes;
8. combinación de fuentes locales en el contexto.

Las peticiones HTTP tienen timeout de cuatro segundos. Ante un error de conexión o estado distinto de `200`, la recuperación devuelve un texto diferenciable con prefijo `ERROR`.

### 4.5 Respuesta

Para contexto recuperado, `agent.py` envía:

- la pregunta;
- el contexto local;
- el prompt que prohíbe inventar datos;
- el historial reciente;
- una instrucción de máximo cinco frases.

Para charla directa, emplea un prompt amable y conciso sin recuperar contexto. Si no hay datos útiles, no vuelve a llamar al modelo y devuelve una negativa sobre el contenido local.

---

## 5. Procesamiento y depuración documental

### 5.1 Extracción HTML

El módulo `HTMLParser` conserva:

- título;
- infobox;
- encabezados H1-H6;
- párrafos;
- listas;
- citas en bloque.

Descarta scripts, navegación, formularios, imágenes, SVG, multimedia, referencias, notas, tablas auxiliares, galerías y elementos ocultos. También reconoce secciones terminales como referencias, bibliografía, enlaces externos y “véase también”.

La limpieza posterior elimina:

- caracteres invisibles;
- marcadores numéricos de cita;
- espacios duplicados;
- texto boilerplate;
- bloques repetidos;
- encabezados huérfanos;
- filas de infobox con poco valor informativo.

### 5.2 Selección por relevancia

El texto se divide en introducción y secciones identificadas por encabezados. Las secciones reciben una puntuación a partir de coincidencias normalizadas:

- dos puntos si el término aparece en el título;
- un punto si aparece en el cuerpo;
- el orden original rompe empates.

La selección aplica presupuestos independientes:

| Elemento | Presupuesto |
|---|---:|
| Infobox | 700 caracteres |
| Primer artículo | 4500 caracteres |
| Segundo artículo | 2500 caracteres |
| Contexto agregado predeterminado | 8000 caracteres |

El límite agregado se aplica después de la recuperación y puede cortar el contexto por saltos de párrafo. Los presupuestos del artículo son orientativos y pueden superarse ligeramente por cabeceras, fuentes y metadatos.

### 5.3 Estrategia de búsqueda

Si el término coincide claramente con un título y no contiene un superlativo, se busca primero el título exacto. Si no existe título claro o la pregunta contiene expresiones como “más”, “mayor” o “mejor”, se busca primero el tema junto con el aspecto.

El mecanismo no usa embeddings ni clasificación semántica; por ello puede devolver páginas relacionadas pero no necesariamente suficientes para resolver el dato exacto.

---

## 6. Configuración y recursos

### 6.1 Configuración efectiva

| Ajuste | Valor predeterminado | Variable o ubicación |
|---|---|---|
| Puerto llama-server | `11435` | `LLAMA_PORT` |
| API compatible con OpenAI | `http://localhost:11435/v1` | `LLAMA_BASE_URL` |
| Alias del modelo | `qwen-local` | `MODEL_NAME` |
| URL Kiwix | `http://localhost:8080` | `KIWIX_BASE_URL` |
| Libro ZIM | `wikipedia` | `KIWIX_BOOK_NAME` |
| Historial máximo | `10` mensajes | `MAX_HISTORIAL` |
| Contexto llama-server | `4096` | argumento `-c` |
| Hilos llama-server | `2` | argumento `-t` |
| Timeout Kiwix | `4` segundos | constantes HTTP |

Ejemplo de configuración coherente:

```powershell
$env:LLAMA_PORT = "11435"
$env:LLAMA_BASE_URL = "http://localhost:11435/v1"
$env:KIWIX_BASE_URL = "http://localhost:8080"
$env:KIWIX_BOOK_NAME = "wikipedia"
python main.py
```

### 6.2 Recursos observados

| Recurso | Tamaño aproximado | Fecha de archivo |
|---|---:|---|
| ZIM Wikipedia | 13.30 GB | 22/10/2026 |
| Modelo GGUF | 986.05 MB | 21/10/2026 |
| Ejecutable `main.exe` | 19.47 MB | 03/12/2026 |
| `kiwix-serve.exe` | 3.88 MB | 22/10/2026 |
| `llama-server.exe` | 14.73 MB | 12/11/2026 |

El ZIM, el modelo y los binarios son recursos operativos pesados que no deben excluirse de la distribución ni sustituirse sin repetir la evaluación.

### 6.3 Huellas de integridad

Las siguientes huellas SHA-256 permiten comprobar que se está usando exactamente la versión revisada del recurso:

| Recurso | SHA-256 |
|---|---|
| ZIM Wikipedia | `5601FF9ADC204F14E0ABBD291287C7B98FC028F4D2D12E9B0181948DF6F903C9` |
| Modelo GGUF | `183715C435899236895DA3869489CC30AC241476B4971A20285B1A462818A5B4` |
| `main.exe` | `E81E3382E14158024F85E2224A821E71B949342EEEF59E06A680D207131D03B7` |
| `kiwix-serve.exe` | `619ECCC76C112A57538E3CEB001D75E71CAF5A040171B2C1399C4D19F8E9BC95` |
| `llama-server.exe` | `991658EAC099A887C0D1575C78FF18F625015D4578B65F61EEBD735D8654B2F6` |
| `resultados_eval.json` | `DB5B4E6412D40433AFB0802C9BF126B76D78F317E7E54B4D30DC9CB554135C9F` |

---

## 7. Historial y contrato de memoria

`historial_chat` es una lista global con pares alternados:

```json
[
  {"role": "user", "content": "¿Quién fue Nikola Tesla?"},
  {"role": "assistant", "content": "Fue un inventor..."}
]
```

El valor predeterminado conserva cinco pares como máximo. Las ventanas varían por fase:

| Fase | Máximo de mensajes | Máximo de caracteres por respuesta |
|---|---:|---:|
| Decisión | 6 | 300 |
| Respuesta | 4 | 400 |

El historial se pierde al cerrar el proceso y no incluye identificadores de usuario. También es compartido por todas las preguntas ejecutadas en la misma sesión de consola.

---

## 8. Muestreo y generación

| Fase | Temperatura | top_p | top_k | Máximo de salida |
|---|---:|---:|---:|---:|
| Decisión | 0.1 | 0.8 | 20 | 48 tokens |
| Respuesta | 0.7 | 0.8 | 20 | 700 tokens |

El contexto llama.cpp es `4096` tokens. Los límites de caracteres de Python actúan sobre el contenido enviado, pero no crean capacidad adicional en el servidor. Si el modelo ignora el formato, el código elimina la parte `<think>`, acepta el formato esperado o aplica una salida segura.

---

## 9. Diseño de evaluación

### 9.1 Banco de casos

`evaluar3.0.py` define casos con preguntas, claves esperadas, acción esperada y aceptación de negativas. Los casos incluyen:

- hechos históricos y geográficos;
- hechos científicos;
- seguimientos conversacionales;
- saludos y despedidas;
- solicitudes directas de código;
- una entidad inexistente;
- una petición extensa de información general.

Cada clave puede contener varias alternativas y todos los grupos deben aparecer en la respuesta para considerar el caso correcto.

### 9.2 Variantes evaluadas

| Variante | Modificación |
|---|---|
| `base` | Configuración predeterminada |
| `sin_kiwix` | Respuesta directa sin decisiones ni recuperación |
| `sin_gramatica` | Desactiva GBNF |
| `sin_foco` | Ignora el aspecto solicitado en la recuperación |
| `con_reintentos` | Activa reintentos por cobertura |
| `conocimiento` | Permite conocimiento general si falta el contexto |
| `temp_baja` | Usa temperatura de respuesta `0.3` |
| `ctx_corto` | Limita el contexto agregado a `4000` caracteres |
| `thinking` | Quita `/no_think` y modifica el muestreo |

### 9.3 Clasificación de fallos

| Clase | Causa inferida |
|---|---|
| `DECISION` | no seleccionó correctamente búsqueda/directo |
| `RETRIEVAL` | la clave esperada no apareció en el contexto |
| `GENERACION` | la clave estaba en el contexto, pero no se usó |
| `ALUCINACION` | no produjo una negativa válida para una entidad inexistente |
| `CONOCIMIENTO` | falló el comparador sin recuperación |

Las clasificaciones son diagnósticas, no una prueba aislada de causalidad: una respuesta puede reflejar varios errores en cadena.

---

## 10. Resultados de evaluación

El archivo `resultados_eval.json` contiene tres repeticiones de seis variantes sobre 33 casos identificados y 38 turnos por repetición. Los porcentajes agregados son:

| Variante | Acción correcta | Claves correctas | Idioma correcto | Recuperación fallida | Generación/alucinación | Conocimiento | Tiempo mediano |
|---|---:|---:|---:|---:|---:|---:|---:|
| `base` | 94.7 % | 83.3 % | 100 % | 13 | 6 | 0 | 11.47 s |
| `sin_kiwix` | — | 80.7 % | 100 % | 0 | 1 | 21 | 2.14 s |
| `sin_foco` | 94.7 % | 86.0 % | 100 % | 15 | 1 | 0 | 5.35 s |
| `ctx_corto` | 94.7 % | 84.2 % | 100 % | 14 | 4 | 0 | 4.26 s |
| `con_reintentos` | 94.7 % | 76.3 % | 100 % | 18 | 9 | 0 | 8.02 s |
| `conocimiento` | 94.7 % | 79.8 % | 98.2 % | 14 | 9 | 0 | 8.42 s |

### 10.1 Interpretación

- `sin_foco` obtuvo el mayor porcentaje de claves, con 86.0 %, aunque produjo una recuperación fallida adicional respecto de `base`.
- `base` obtuvo 83.3 % de claves y fue más estable que `con_reintentos` y `conocimiento`.
- `ctx_corto` obtuvo 84.2 %, pero no supera de forma concluyente a `base`.
- `con_reintentos` fue la peor variante: menos claves y más errores de recuperación y generación.
- `sin_kiwix` no mide decisión, consiguió menos claves que `base` y produjo 21 fallos de conocimiento.
- Todas las variantes con recuperación conservaron el 94.7 % de decisiones correctas.

Los resultados dependen del ZIM, del modelo, de la temperatura y de la coincidencia de cadenas clave. Una sola ejecución no es suficiente para atribuir superioridad a una variante.

---

## 11. Hallazgos técnicos

### Riesgo alto: recuperación insuficiente

La recuperación produjo 13 fallos en `base`, 15 en `sin_foco`, 14 en `ctx_corto` y `conocimiento`, y 18 con reintentos.

**Causa probable:** consulta ambigua, resultado asociado a artículos diferentes, selección incorrecta de secciones o ausencia del dato exacto en el ZIM.

**Impacto:** el modelo responde sin los datos esperados o devuelve una negativa válida pero incompleta.

**Acción:** registrar consulta, títulos, enlaces y contexto por caso; evaluar mejoras sobre fallos individuales antes de activar reintentos globales.

### Riesgo alto: generación y alucinación

`base` acumuló seis fallos de generación/alucinación, `ctx_corto` cuatro y `con_reintentos`/`conocimiento` nueve.

**Impacto:** el modelo puede omitir datos presentes o inventar afirmaciones en ausencia de documentos suficientes.

**Acción:** reforzar prompts de extracción, exigir justificación mínima y aplicar validaciones a entidades y entidades inexistentes.

### Riesgo medio: reintentos

La variante desactivada por defecto activa una segunda consulta solo en casos con baja cobertura. La ejecución agregada mostró que los reintentos empeoran las métricas y los contextos sustituidos.

**Acción:** mantener desactivados hasta diseñar una política basada en tipos de consulta y puntuación verificable.

### Riesgo medio: configuración divergente

`LLAMA_PORT` sirve para iniciar llama-server y consultar modelos, mientras `LLAMA_BASE_URL` puede apuntar a otro destino.

**Impacto:** un servidor puede iniciar correctamente en un puerto pero el cliente puede consultar otro.

**Acción:** derivar siempre el endpoint del puerto efectivo o rechazar valores contradictorios al inicio.

### Riesgo medio: reproducibilidad

No se registran versión, fecha, tamaño ni hash SHA-256 del ZIM y del modelo.

**Impacto:** una actualización silenciosa puede cambiar las respuestas y invalidar comparaciones anteriores.

**Acción:** añadir manifestación de recursos y registrar hashes antes de cada evaluación.

### Riesgo medio: cobertura automatizada

Existe una prueba ejecutable para el modo sin Kiwix. Las pruebas no cubren el arranque real, HTML complejo, endpoints HTTP simulados ni todas las decisiones.

**Acción:** añadir pruebas sobre extractor, errores HTTP, fallback GBNF, historial y búsqueda por caso.

### Riesgo bajo: dependencia de rutas

Los nombres de binarios y recursos están fijados dentro de `bin`, `datos`, `modelos` e `icono`.

**Impacto:** una distribución incompleta puede iniciar parcialmente o fallar al cargar recursos.

**Acción:** ejecutar una validación previa de ZIM, modelo y ejecutables.

---

## 12. Seguridad, privacidad y confiabilidad

### 12.1 Privacidad

Por defecto, Kiwix y llama.cpp utilizan loopback. Los datos no se envían a OpenAI: `openai.api_key` contiene una clave local ficticia requerida por la versión clásica de la biblioteca.

No existe cifrado interno ni autenticación. El reemplazo de endpoints puede redirigir el tráfico a otra máquina.

### 12.2 Memoria

El historial solo se conserva en RAM y se limita a diez mensajes. No existe aislamiento por usuario, cifrado ni borrado seguro.

### 12.3 Integridad

Las respuestas pueden ser incorrectas aunque estén bien redactadas. No hay citación por afirmación ni verificación automática contra el ZIM.

### 12.4 Requisitos previos a exposición externa

Antes de publicar el sistema fuera de un equipo local se deberían añadir:

1. autenticación;
2. aislamiento de sesiones;
3. límites de longitud y frecuencia;
4. protección de logs;
5. cifrado de conexiones;
6. moderación de entradas y respuestas;
7. monitorización de disponibilidad y errores;
8. control de actualizaciones de ZIM y modelo.

---

## 13. Pruebas y criterios de aceptación

### 13.1 Comandos disponibles

```powershell
python -m pip install -r requirements.txt
python main.py
python test_debug.py
python consulta.py
python -m unittest test_evaluar3.py
python evaluar3.0.py --rep 3 --out resultados_eval.json
```

### 13.2 Evidencia existente

- el modo sin Kiwix tiene dos pruebas unitarias;
- la prueba confirma que no decide ni consulta Kiwix;
- la prueba confirma que clasifica fallos de conocimiento;
- el banco conserva 114 registros por variante en la ejecución registrada.

### 13.3 Criterios mínimos recomendados

| Área | Criterio |
|---|---|
| Arranque | Kiwix y llama-server quedan activos y se cierran al salir |
| Recursos | ZIM, modelo y binarios existen antes de iniciar |
| Decisión | Una sola línea válida o fallback controlado |
| Recuperación | HTTP fallido no se confunde con “sin datos” |
| Respuesta | Sin contexto utilizable no se invoca al modelo |
| Memoria | El historial nunca supera diez mensajes |
| Calidad | La evaluación documenta recurso, versión y repetición |
| Seguridad | No hay endpoints externos por configuración predeterminada |

---

## 14. Plan de mejora priorizado

1. Unificar `LLAMA_PORT` y `LLAMA_BASE_URL` y validar contradicciones.
2. Registrar nombres, tamaños y hashes SHA-256 del ZIM y del modelo.
3. Crear fixtures HTTP y HTML para recuperar casos sin depender de un servidor real.
4. Añadir pruebas de gramática GBNF, historial, seguimientos y respuesta negativa.
5. Analizar los 13–18 fallos de recuperación por consulta y artículo.
6. Mantener `USAR_REINTENTOS=False` hasta demostrar una mejora por caso.
7. Añadir resumen de métricas por caso, no solo promedios por variante.
8. Reforzar validación de hechos críticos y entidades inexistentes.
9. Crear una interfaz de salud que compruebe ambos servidores y recursos.
10. Preparar límites, autenticación y cifrado si se expone fuera de loopback.

---

## 15. Riesgo residual y conclusión

El sistema es un prototipo RAG local funcional. La arquitectura demuestra una separación clara entre decisión, recuperación y generación, y conserva suficiente trazabilidad para distinguir decisiones correctas, contexto recuperado y respuestas generadas.

Sin embargo, el comportamiento no debe considerarse una fuente verificable de datos. La recuperación textual puede seleccionar contenido periférico; el modelo puede omitir hechos presentes; y una variante sin recuperación no reemplaza el conocimiento documental local.

Los resultados de la ejecución registrada muestran estabilidad en las decisiones, pero no una superioridad concluyente de una variante. `base` ofrece un equilibrio razonable frente a `sin_foco`, `ctx_corto`, `conocimiento` y `con_reintentos`, aunque su recuperación debe seguir analizada caso por caso.

Antes de una puesta en producción, el proyecto necesita reproducibilidad de recursos, pruebas HTTP y HTML más completas, registro de fallos por turno y controles de seguridad básicos.
