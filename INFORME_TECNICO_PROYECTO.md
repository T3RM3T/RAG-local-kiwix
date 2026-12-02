# Informe técnico del proyecto RAG local

**Fecha de revisión:** 2 de diciembre de 2026
**Alcance:** implementación Python, configuración, recursos locales y resultados de evaluación en `C:\IA_pruebas\RAG`.
**Estado general:** prototipo funcional de consola con recuperación local y varias mejoras pendientes.

## 1. Resumen ejecutivo

El proyecto integra llama.cpp y Kiwix desde una aplicación Python. `main.py` inicia ambos servicios, `agent.py` decide entre búsqueda y respuesta directa, y `kiwix_client.py` convierte HTML de Wikipedia en contexto local.

La implementación revisada es más robusta que la descrita previamente:

- usa una decisión estructurada `BUSCAR: tema | aspecto` o `DIRECTO`;
- intenta restringir la decisión mediante gramática GBNF;
- desactiva el modo de razonamiento visible con `/no_think`;
- conserva el historial en ventanas separadas para decisión y respuesta;
- evita llamar al modelo cuando no existen datos locales útiles;
- incluye un banco de evaluación reproducible.

## 2. Arquitectura evaluada

| Módulo | Resultado |
|---|---|
| `main.py` | Inicio local, validación de modelos, limpieza de procesos y consola. |
| `agent.py` | Flujo ReAct simplificado, gramática opcional, fallback de búsqueda e historial limitado. |
| `config.py` | Configuración parcial de endpoint LLM y parámetros de conocimiento e historial. |
| `kiwix_client.py` | Sugerencias, búsqueda, extracción HTML, selección por relevancia y límites por artículo. |
| `evaluar3.0.py` | Compara decisiones, claves esperadas, idioma, recuperación y generación. |
| `test_evaluar3.py` | Prueba el modo `sin_kiwix` mediante sustitución controlada del módulo `agent`. |
| `resultados_eval.json` | Resultado detallado de tres repeticiones de seis variantes sobre el banco ampliado. |

No existe una base vectorial, embeddings, persistencia conversacional ni una API web.

## 3. Flujo observado

1. Kiwix se inicia en el puerto `8080`.
2. llama-server se inicia en `11435` salvo modificación de `LLAMA_PORT`.
3. El servidor anuncia el alias `qwen-local`.
4. El usuario introduce una pregunta.
5. El agente usa gramática GBNF si el servidor la admite.
6. Un saludo o charla corta puede responderse directamente.
7. Una pregunta factual se convierte en tema y aspecto de búsqueda.
8. Kiwix devuelve hasta dos artículos útiles.
9. El modelo genera una respuesta limitada por el contexto local.
10. El historial se conserva en cinco pares usuario/asistente como máximo.

Si el modelo produce un formato inválido, el agente utiliza palabras clave de la pregunta original como búsqueda segura.

## 4. Configuración confirmada

| Ajuste | Valor observado |
|---|---|
| Puerto predeterminado LLM | `11435` |
| Endpoint predeterminado | `http://localhost:11435/v1` |
| Alias solicitado | `qwen-local` |
| Puerto Kiwix | `8080` |
| Contexto llama-server | `4096` |
| Hilos llama-server | `2` |
| Historial global | `10` mensajes |
| Contexto adicional predeterminado | `8000` caracteres |
| Presupuestos de artículos | `4500` y `2500` caracteres |
| Dependencia OpenAI | `0.28.0` |

`main.py` utiliza `LLAMA_PORT` tanto para iniciar el servidor como para consultar `/v1/models`. `config.py` deriva el endpoint de la misma variable cuando `LLAMA_BASE_URL` no está definido.

## 5. Generación y muestreo

La fase de decisión usa temperatura `0.1`, `top_p` `0.8`, `top_k` `20` y 48 tokens máximos.

La fase de respuesta usa temperatura `0.7`, `top_p` `0.8`, `top_k` `20`, `presence_penalty` `1.0` y `max_tokens` `700`.

El contexto llama.cpp de `4096` contiene prompt y generación. Los presupuestos de Kiwix y el límite `8000` controlan el contexto Python enviado al modelo, no reemplazan el límite del servidor.

## 6. Evaluación técnica

El archivo `resultados_eval.json` contiene tres repeticiones, 114 registros por variante y seis variantes. Cada repetición ejecuta 38 turnos correspondientes a 33 casos del banco, con varios casos de seguimiento conversacional:

| Variante | Acción correcta | Claves correctas | Idioma correcto | Recuperación | Generación/alucinación | Conocimiento | Tiempo mediano |
|---|---:|---:|---:|---:|---:|---:|---:|
| `base` | 94.7 % | 83.3 % | 100 % | 13 | 6 | 0 | 11.47 s |
| `sin_kiwix` | — | 80.7 % | 100 % | 0 | 1 | 21 | 2.14 s |
| `sin_foco` | 94.7 % | 86.0 % | 100 % | 15 | 1 | 0 | 5.35 s |
| `ctx_corto` | 94.7 % | 84.2 % | 100 % | 14 | 4 | 0 | 4.26 s |
| `con_reintentos` | 94.7 % | 76.3 % | 100 % | 18 | 9 | 0 | 8.02 s |
| `conocimiento` | 94.7 % | 79.8 % | 98.2 % | 14 | 9 | 0 | 8.42 s |

### Interpretación

- **`sin_foco` obtuvo el mayor porcentaje de claves:** 86.0 %.
- **`base` quedó cerca, con 83.3 %**, y fue mejor que `ctx_corto`, `conocimiento` y `con_reintentos`.
- **`con_reintentos` tuvo el peor resultado de claves:** 76.3 %, además de la mayor cantidad de fallos de recuperación y generación/alucinación.
- **`sin_kiwix` alcanzó 80.7 % de claves**, pero produjo 21 fallos clasificados como conocimiento y no permite medir decisiones.
- **Todas las variantes con recuperación conservaron una clasificación de acciones de 94.7 %**.
- **Las cifras agregan tres repeticiones**, pero siguen siendo dependientes del modelo, del ZIM, del muestreo y del conjunto concreto de casos.

La clasificación distingue cinco causas:

- `DECISION`: la acción entre búsqueda y directo no coincide con el caso esperado;
- `RETRIEVAL`: el dato no aparece en el contexto recuperado;
- `GENERACION`: el dato estaba en el contexto, pero el modelo no lo usó;
- `ALUCINACION`: una entrada inexistente no produjo una negativa válida.
- `CONOCIMIENTO`: el modelo sin recuperación falló al responder con conocimiento interno.

## 7. Hallazgos concretos

### Riesgo alto: recuperación insuficiente

Los datos actuales contienen 13 fallos `RETRIEVAL` en `base`, frente a 15 en `sin_foco`, 14 en `ctx_corto` y `conocimiento`, y 18 en `con_reintentos`. Esto indica que una parte relevante del error ocurre antes de la generación.

**Impacto:** el modelo puede no disponer de las claves esperadas y responder de forma incompleta o negativa.
**Recomendación:** investigar qué consultas y títulos producen cada recuperación fallida; no activar reintentos de forma global sin demostrar una mejora por caso.

### Riesgo alto: generación y alucinación

`base` acumula seis fallos de generación/alucinación, `ctx_corto` cuatro y `con_reintentos`/`conocimiento` nueve cada uno. La variante sin Kiwix registra un fallo adicional de esta clase y 21 fallos de conocimiento.

**Impacto:** el modelo puede omitir datos presentes en el contexto o producir información incorrecta sin recuperación documental.
**Recomendación:** reforzar el prompt de extracción, validar hechos críticos y conservar una negativa fiable ante entidades inexistentes.

### Riesgo medio: variante sin recuperación

`sin_kiwix` alcanza 80.7 % de claves, pero su 21 fallos de conocimiento muestran una diferencia sustancial respecto a la precisión con contexto local.

**Impacto:** el conocimiento interno no es una línea base estable ni sustituye los datos del ZIM.
**Recomendación:** usar esta variante como comparador controlado y no como comportamiento predeterminado.

### Riesgo medio: reintentos activados

La variante `con_reintentos` empeora las métricas agregadas: registra menos claves y más fallos que `base`.

**Impacto:** una segunda consulta puede introducir contexto menos útil o desplazar el dato relevante.
**Recomendación:** mantener los reintentos desactivados hasta medir una política de selección que mejore casos individuales.

### Riesgo medio: configuración divergente

`LLAMA_PORT` y `LLAMA_BASE_URL` pueden configurarse con destinos distintos. `main.py` inicia en el puerto de `LLAMA_PORT`, mientras el cliente usa `LLAMA_BASE_URL`.

**Impacto:** el servidor puede anunciarse correctamente pero el cliente puede hablar con otro puerto.
**Recomendación:** derivar siempre la URL del puerto efectivo o rechazar configuraciones contradictorias.

### Riesgo medio: dependencias de recursos

No se registran hash, tamaño ni procedencia del ZIM o el modelo en el repositorio.

**Impacto:** las respuestas pueden variar cuando cambia el contenido o el modelo.
**Recomendación:** fijar versiones y registrar fecha, fuente, tamaño y hash SHA-256.

### Riesgo medio: cobertura automatizada limitada

El banco actual contiene 33 casos identificados y 38 turnos por repetición. Existe una prueba unitaria para el modo `sin_kiwix`; se obtuvieron dos pruebas ejecutables correctamente con `python -m unittest test_evaluar3.py`.

**Recomendación:** añadir fixtures HTTP controlados y ampliar las pruebas de parser HTML, historial, gramática, reintentos y respuestas cortas.

### Riesgo bajo: rutas y distribución

Los recursos se resuelven desde `main.py` o el ejecutable. Los nombres de los binarios están fijados dentro de `bin`.

**Impacto:** una distribución incompleta puede fallar sin comprobar todos los recursos juntos.
**Recomendación:** validar ZIM, modelo y ambos ejecutables antes de iniciar.

## 8. Privacidad y seguridad

Los servicios usan loopback por defecto. Sin embargo:

- se permite reemplazar los endpoints;
- no existe autenticación entre componentes;
- no existe cifrado obligatorio;
- el historial no se persiste ni se aisla por usuario;
- no se registra procedencia o versión del ZIM;
- no existe filtrado de contenido peligroso.

Antes de exposición externa se requieren autenticación, límites de entrada, aislamiento de sesiones y protección de logs.

## 9. Plan de mejora priorizado

1. Unificar y validar `LLAMA_PORT`/`LLAMA_BASE_URL`.
2. Mantener GBNF como comportamiento principal y crear pruebas de fallback.
3. Añadir validación de datos críticos y respuestas negativas.
4. Repetir la evaluación varias veces y registrar versión del ZIM, modelo y parámetros.
5. Crear pruebas unitarias con HTML y respuestas HTTP simuladas.
6. Registrar procedencia y hash de ZIM y modelo.
7. Verificar todos los ejecutables y recursos antes de iniciar servicios.

## 10. Conclusión

El sistema es un prototipo RAG local funcional que integra decisiones estructuradas, recuperación textual y generación local.

Los datos de `resultados_eval.json` muestran una clasificación de acciones estable en 94.7 % para las variantes con recuperación. `sin_foco` obtuvo la mejor proporción de claves (86.0 %), seguida de `base` (83.3 %), pero los índices agregados no deben interpretarse como evidencia concluyente de superioridad.

Antes de producción se recomienda fijar los recursos, revisar los fallos por turno y caso, validar hechos críticos y ampliar las pruebas unitarias e HTTP. La versión actual conserva los reintentos desactivados por defecto y incluye una prueba automatizada del modo sin recuperación.
