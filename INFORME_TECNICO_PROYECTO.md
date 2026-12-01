# Informe técnico del proyecto RAG local

**Fecha de revisión:** 30 de noviembre de 2026  
**Alcance:** fuentes Python, configuración, recursos locales y documentación del proyecto en `C:\IA_pruebas\RAG`.  
**Estado general:** prototipo funcional de consola con riesgos de despliegue y cobertura.

## 1. Resumen ejecutivo

El proyecto combina llama.cpp y Kiwix en una aplicación local controlada desde Python. `main.py` inicia ambos servicios; `agent.py` decide si responder con el historial o recuperar artículos; `kiwix_client.py` transforma HTML documental en contexto seleccionado.

La revisión confirmó que el arranque actual sí usa una configuración más consistente que las versiones previas: `main.py` toma `LLAMA_PORT` desde `config.py`, pasa `MODEL_NAME` como alias y valida el modelo anunciado. Sin embargo, persisten riesgos sobre nombres predeterminados, manejo de errores, rutas, pruebas y comportamiento ante entradas ambiguas.

## 2. Arquitectura evaluada

| Módulo | Resultado de la revisión |
|---|---|
| `main.py` | Implementa inicio, validación básica, consola y limpieza de procesos. |
| `agent.py` | Implementa un ciclo ReAct simplificado en dos fases y memoria global. |
| `config.py` | Centraliza parcialmente URL, puerto, alias, Kiwix y límite de historial. |
| `kiwix_client.py` | Realiza búsqueda textual, limpieza HTML y selección por relevancia. |
| `consulta.py` | Solo sirve para pruebas interactivas de dos transformaciones. |
| `test_debug.py` | Solo realiza una consulta manual fija. |

El sistema no contiene base vectorial, embeddings, reranking semántico ni persistencia conversacional.

## 3. Flujo observado

1. `main.py` inicia Kiwix en el puerto `8080`.
2. Inicia llama-server en el puerto configurado, cuyo valor predeterminado es `11435`.
3. Registra el modelo con el alias `qwen-local`.
4. Espera a que `/v1/models` anuncie ese alias.
5. El usuario introduce una pregunta.
6. El agente solicita al modelo una decisión con temperatura `0.0`.
7. El modelo puede solicitar una búsqueda o responder directamente.
8. En una búsqueda, el agente sanitiza el término y obtiene hasta dos artículos.
9. El modelo recibe el contexto y redacta la respuesta final.
10. El turno se conserva en una lista limitada a `10` mensajes.

Una salida distinta de los formatos esperados se presenta sin modificación como respuesta del agente.

## 4. Configuración confirmada

| Ajuste | Valor observado |
|---|---|
| Puerto predeterminado de llama-server | `11435` |
| URL predeterminada del cliente | `http://localhost:11435/v1` |
| Alias solicitado | `qwen-local` |
| Puerto predeterminado de Kiwix | `8080` |
| Contexto configurado en llama-server | `4096` |
| Hilos configurados | `2` |
| Historial máximo | `10` mensajes |
| Presupuestos Kiwix | `4500` y `2500` caracteres |
| Dependencia OpenAI | `0.28.0` |

El arranque ahora coincide con el puerto y el alias usados por el cliente, porque ambos se toman de `config.py`. No obstante, una URL personalizada de `LLAMA_BASE_URL` puede diferir del puerto usado por `main.py` si se establece solo la URL.

## 5. Generación y contexto

Las llamadas al modelo no incluyen `temperature` distinta de `0.0`, ni `max_tokens`. Por tanto:

- no existe un límite explícito de salida en el código Python;
- el límite efectivo depende de llama-server;
- el contexto `4096` incluye el prompt y la generación;
- el presupuesto de Kiwix controla el contexto recuperado, no el tamaño de la respuesta.

No se utilizaron en el código los límites de 100 o 180 tokens que podrían aparecer en documentación anterior.

## 6. Hallazgos y riesgos

### Riesgo alto: configuración externa divergente

`LLAMA_PORT` y `LLAMA_BASE_URL` pueden configurarse de forma contradictoria. `main.py` inicia el servidor con `LLAMA_PORT`, pero `openai.api_base` puede obtenerse directamente de `LLAMA_BASE_URL`. Si ambas variables contienen valores distintos, el arranque puede parecer correcto y las llamadas del agente pueden dirigirse a otro puerto.

**Impacto:** la validación pasa en un puerto, mientras el cliente usa otro endpoint.  
**Recomendación:** que `main.py` derive el puerto de la URL efectiva o que el arranque rechace configuraciones contradictorias.

### Riesgo alto: dependencia de la ruta de modelos

El modelo predeterminado es `RAG\modelos\qwen.gguf`. Su presencia no se verifica en la documentación, y el modelo no está incluido en el listado del repositorio fuera de esa ubicación.

**Impacto:** el ejecutable puede iniciar o el chat puede fallar si falta el modelo o no es compatible con llama.cpp.  
**Recomendación:** documentar la procedencia, tamaño aproximado, formato y versión mínima esperada del modelo.

### Riesgo medio: ZIM sin versión o procedencia explícita

El archivo `datos/wikipedia.zim` determina la cobertura factual y puede estar desactualizado.

**Impacto:** respuestas plausibles pueden referirse a información antigua o incompleta.  
**Recomendación:** registrar fecha de descarga, idioma, tamaño, origen y procedimiento de actualización.

### Riesgo medio: manejo genérico de errores

`agent.py` devuelve toda excepción como `[ERROR] Fallo en la ejecución del agente: ...`. Esto puede mezclar errores de transporte, formato de respuesta y errores internos.

**Impacto:** dificultad para diagnosticar fallos sin exponer stack traces ni clasificar el origen.  
**Recomendación:** separar errores de conexión, validación de salida y recuperación; registrar exclusivamente datos técnicos necesarios.

### Riesgo medio: estructura frágil de decisiones

El agente depende de que el modelo produzca exactamente `ACCION: BUSCAR[...]` o `RESPUESTA:`.

**Impacto:** una respuesta válida en lenguaje natural puede ser devuelta sin recuperación o sin reprocesamiento.  
**Recomendación:** validar el JSON o usar otro mecanismo estructurado compatible con el modelo antes de implementar parsing basado en expresiones regulares.

### Riesgo medio: cobertura automatizada inexistente

Solo existen utilidades manuales.

**Impacto:** cambios en el HTML de Wikipedia, las rutas de Kiwix, el formato de sugerencias o el alias del modelo podrían pasar inadvertidos.  
**Recomendación:** incorporar pruebas unitarias con respuestas simuladas y una prueba de integración local controlada.

### Riesgo bajo: rutas relativas

Las rutas de recursos se basan en la ubicación del archivo o del ejecutable, lo que mejora una distribución compilada. Los ejecutables siguen dentro de `bin` y no pueden modificarse mediante argumentos separados.

**Impacto:** una distribución incompleta puede iniciar un servicio o fallar sin indicar qué binario falta.  
**Recomendación:** comprobar todos los binarios antes de iniciar y devolver una lista precisa de recursos faltantes.

## 7. Privacidad y seguridad

Los servicios usan loopback por defecto y no requieren una clave remota. Sin embargo, se puede sobrescribir el endpoint LLM o Kiwix mediante variables de entorno.

No se observa:

- cifrado de datos local;
- autenticación entre componentes;
- control de acceso;
- aislamiento por usuario;
- persistencia segura del historial;
- registro de versiones y procedencia de documentos;
- filtrado o validación de contenido peligroso.

El sistema es adecuado para uso local controlado. Antes de exponerlo a una red debe añadirse autenticación, aislamiento de procesos, límites de entrada y protección de logs.

## 8. Pruebas recomendadas

### Unidad

- normalización y sanitización de búsquedas;
- detección de acciones y respuestas directas;
- límites y actualización del historial;
- extracción de infobox, encabezados y secciones;
- descarte de desambiguaciones y contenido auxiliar;
- límites de caracteres por artículo.

### Integración

- Kiwix disponible y ZIM válido;
- llama-server disponible y modelo con alias;
- puerto y URL coherentes;
- respuesta de `/v1/models`;
- fallback ante sugerencias y enlaces vacíos;
- cierre correcto de procesos.

### Usabilidad

- entrada vacía;
- interrupción con `Ctrl+C`;
- archivo ZIM inexistente;
- modelo inexistente;
- puerto ocupado;
- pérdida de conexión durante una búsqueda;
- salida inválida del modelo.

## 9. Plan de mejora priorizado

1. **Unificar endpoint y puerto.** Derivar `LLAMA_PORT` de `LLAMA_BASE_URL` o validar que ambos apunten al mismo destino.
2. **Agregar diagnóstico estructurado.** Distinguir fallos de inicio, conexión, modelo, Kiwix y parser.
3. **Corregir salida estructurada.** Validar el formato de la decisión y usar JSON si el modelo lo admite de forma fiable.
4. **Crear pruebas automatizadas.** Empezar por funciones puras y respuestas HTTP simuladas.
5. **Registrar recursos.** Documentar hash o versión del ZIM y del modelo, tamaño y procedencia.
6. **Revisar rutas y distribución.** Comprobar todos los ejecutables y recursos antes de iniciar.
7. **Reducir la dependencia de HTML.** Mantener pruebas con páginas representativas del ZIM utilizado.

## 10. Conclusión

El proyecto constituye un prototipo RAG local razonablemente integrado: sus componentes están separados, usa servicios locales por defecto y dispone de rutas de recuperación y generación claramente identificables.

No se encontraron indicios de un fallo actual de puerto entre `main.py` y `config.py`, porque ambos usan `LLAMA_PORT` como fuente predeterminada. Sí existen riesgos si se utilizan variables discordantes, si faltan recursos o si el modelo no respeta el formato de decisión.

Antes de desplegarlo como herramienta fiable se recomienda completar pruebas automatizadas, robustecer el manejo de configuración y errores, fijar la procedencia de los recursos y documentar los límites de exactitud de las respuestas.
