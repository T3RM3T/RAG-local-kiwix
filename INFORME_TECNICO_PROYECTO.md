# Informe técnico del proyecto RAG local

**Fecha de revisión:** 1 de diciembre de 2026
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
| `evaluar.py` | Compara decisiones, claves esperadas, idioma, recuperación y generación. |
| `resultados_eval.json` | Resultado detallado de una ejecución con todas las variantes y un turno por caso. |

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

El archivo `resultados_eval.json` contiene una ejecución de `evaluar.py` con una repetición, 22 turnos por variante y seis variantes:

| Variante | Acción correcta | Claves correctas | Idioma correcto | Recuperación | Generación/alucinación | Tiempo medio |
|---|---:|---:|---:|---:|---:|---:|
| `base` | 90.9 % | 95.5 % | 100 % | 0 | 1 | 26.72 s |
| `sin_gramatica` | 90.9 % | 68.2 % | 100 % | 5 | 2 | 8.95 s |
| `sin_foco` | 90.9 % | 81.8 % | 95.5 % | 1 | 3 | 15.37 s |
| `temp_baja` | 90.9 % | 81.8 % | 100 % | 2 | 2 | 15.83 s |
| `ctx_corto` | 90.9 % | 86.4 % | 100 % | 3 | 3 | 8.59 s |
| `thinking` | 95.5 % | 86.4 % | 100 % | 2 | 1 | 17.34 s |

### Interpretación

- **`base` fue la configuración con mejores claves:** 95.5 %.
- **`thinking` obtuvo la mejor clasificación de acciones:** 95.5 %.
- **`sin_gramatica` tuvo el peor resultado de claves:** 68.2 % y cinco fallos clasificados como recuperación.
- **Reducir el contexto a `4000` no mejora los hechos y aumenta los fallos de generación.**
- **Eliminar el aspecto reduce la precisión y produjo caracteres CJK en una respuesta.**
- **Las diferencias pueden verse afectadas por el tipo de muestreo y la ejecución única; no deben interpretarse como una prueba estadística con repetición suficiente.**

La clasificación distingue cuatro causas:

- `DECISION`: la acción entre búsqueda y directo no coincide con el caso esperado;
- `RETRIEVAL`: el dato no aparece en el contexto recuperado;
- `GENERACION`: el dato estaba en el contexto, pero el modelo no lo usó;
- `ALUCINACION`: una entrada inexistente no produjo una negativa válida.

## 7. Hallazgos concretos

### Riesgo alto: datos factuales erróneos

En la variante base quedó un fallo de generación:

- consulta: número atómico `26`;
- respuesta base: “sodio (Na)”;
- resultado esperado: hierro.

El dato sí estaba presente en el contexto, según el marcador `en_contexto=true`.

**Impacto:** respuestas equivocadas con una estructura lingüística plausible.
**Recomendación:** mejorar el prompt de extracción o validar hechos críticos con estructuras/documentos categóricos.

### Riesgo alto: pérdida de precisión sin gramática

La variante `sin_gramatica` produjo nombres de artículos incorrectos y preguntas erróneas en contextos conversacionales, por ejemplo Tesla, Bolívar y ADN.

**Impacto:** la decisión puede buscar el tema equivocado aunque el formato sea legible.
**Recomendación:** mantener GBNF cuando sea compatible y conservar el reintento sin gramática como fallback.

### Riesgo medio: saludos y agradecimientos mal encauzados

En varias variantes un cierre o saludo recibió búsqueda antes que respuesta directa. Esto representa una decisión errónea aunque el texto final pueda ser conversacional.

**Recomendación:** ampliar las pruebas del detector de charla y mantener una clasificación directa más conservadora.

### Riesgo medio: configuración divergente

`LLAMA_PORT` y `LLAMA_BASE_URL` pueden configurarse con destinos distintos. `main.py` inicia en el puerto de `LLAMA_PORT`, mientras el cliente usa `LLAMA_BASE_URL`.

**Impacto:** el servidor puede anunciarse correctamente pero el cliente puede hablar con otro puerto.
**Recomendación:** derivar siempre la URL del puerto efectivo o rechazar configuraciones contradictorias.

### Riesgo medio: dependencias de recursos

No se registran hash, tamaño ni procedencia del ZIM o el modelo en el repositorio.

**Impacto:** las respuestas pueden variar cuando cambia el contenido o el modelo.
**Recomendación:** fijar versiones y registrar fecha, fuente, tamaño y hash SHA-256.

### Riesgo medio: cobertura automatizada limitada

El banco contiene 22 casos y una sola ejecución por variante. No hay pruebas unitarias persistentes ni fixtures HTTP controlados en el repositorio.

**Recomendación:** añadir pruebas de parser HTML, historial, gramática, reintentos, errores HTTP y respuestas cortas.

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

Los datos de `resultados_eval.json` muestran un buen nivel de clasificación de acciones y cobertura léxica, pero también fallos relevantes: recuperación sin gramática, generación incorrecta de hechos y ambigüedades conversacionales.

La variante base fue la mejor en precisión de claves con una ejecución única. Antes de producción se recomienda repetir las pruebas, fijar los recursos, validar hechos críticos y ampliar el manejo de configuración y errores.
