# RAG local offline

Asistente conversacional en español que combina recuperación de información local con un modelo de lenguaje ejecutado mediante `llama.cpp`.

El proyecto utiliza:

- **Kiwix** para servir una enciclopedia Wikipedia incluida en un archivo ZIM.
- **llama-server** para ejecutar un modelo GGUF de forma local.
- **Python** para decidir cuándo buscar, recuperar fragmentos relevantes y generar la respuesta.

Todo el procesamiento se realiza en el equipo. Por defecto, no se utilizan servicios externos ni una API en la nube.

## Características

- Conversación por consola en español.
- Recuperación documental desde un archivo ZIM sin base vectorial.
- Búsqueda textual y extracción de artículos HTML.
- Memoria conversacional limitada a los últimos cinco turnos.
- Resolución básica de seguimientos como «¿y dónde nació?».
- Ejecución completamente local mediante Kiwix y llama.cpp.
- Respuestas negativas cuando el dato no aparece en la enciclopedia local.
- Ejecutable Windows disponible como `main.exe`.

## Arquitectura

```text
Usuario
  |
  v
main.py
  |-- inicia bin\kiwix-serve.exe
  |-- inicia bin\llama-server.exe
  v
agent.py
  |-- decide si la pregunta necesita búsqueda
  |-- mantiene el historial reciente
  v
kiwix_client.py
  |-- consulta sugerencias y búsqueda
  |-- descarga y limpia artículos HTML
  |-- selecciona el contexto relevante
  v
llama-server
  |
  v
Respuesta en español
```

`llama-server` usa el modelo `modelos\qwen.gguf`. Kiwix sirve `datos\wikipedia.zim` en `http://localhost:8080`.

## Requisitos

- Windows.
- Python 3.10 o posterior para ejecutar desde el código fuente.
- Los recursos locales:
  - `datos\wikipedia.zim`
  - `modelos\qwen.gguf`
- Los binarios incluidos:
  - `bin\kiwix-serve.exe`
  - `bin\llama-server.exe`

El modelo y el archivo ZIM no forman parte del código; deben colocarse en las rutas indicadas antes de iniciar el programa.

## Inicio rápido

### Ejecutable Windows

Desde esta carpeta:

```powershell
.\main.exe
```

El ejecutable intenta iniciar Kiwix y llama-server automáticamente y abre la conversación en la consola.

Para indicar rutas alternativas:

```powershell
.\main.exe --zim C:\ruta\wikipedia.zim --modelo C:\ruta\modelo.gguf
```

### Desde Python

Crear y activar un entorno virtual:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

Si se usa una instalación de Python existente sin entorno virtual:

```powershell
python -m pip install -r requirements.txt
python main.py
```

Para salir de la conversación, escribe `salir`, `exit`, `quit` o pulsa `Ctrl+C`.

## Uso

Ejemplos de preguntas:

```text
¿Quién fue Marie Curie?
¿Dónde nació?
¿Cuál es la capital de Francia?
¿En qué año murió Steve Jobs?
Hola
```

Los saludos y mensajes casuales se responden sin consultar Wikipedia. Las preguntas factuales se convierten en una búsqueda con tema y aspecto, por ejemplo:

```text
BUSCAR: Marie Curie | lugar de nacimiento
```

Si no se encuentra información suficiente, el agente indica que no encontró el dato en la enciclopedia local.

## Configuración

Los valores predeterminados se encuentran en `config.py` y pueden modificarse mediante variables de entorno:

| Variable | Valor predeterminado | Descripción |
|---|---|---|
| `LLAMA_PORT` | `11435` | Puerto de llama-server |
| `LLAMA_BASE_URL` | `http://localhost:11435/v1` | API compatible con OpenAI |
| `KIWIX_BASE_URL` | `http://localhost:8080` | URL de Kiwix |
| `KIWIX_BOOK_NAME` | `wikipedia` | Nombre del libro ZIM |

Ejemplo en PowerShell:

```powershell
$env:LLAMA_PORT = "11435"
$env:LLAMA_BASE_URL = "http://localhost:11435/v1"
$env:KIWIX_BASE_URL = "http://localhost:8080"
$env:KIWIX_BOOK_NAME = "wikipedia"
python main.py
```

Mantén `LLAMA_PORT` y `LLAMA_BASE_URL` apuntando al mismo servidor.

El proyecto usa `openai==0.28.0` con una clave local ficticia. Esta clave no proporciona autenticación ni transmite datos a OpenAI.

## Procesamiento RAG

1. El agente decide si responder directamente o buscar información.
2. Kiwix devuelve sugerencias y resultados asociados al término.
3. Se excluyen páginas de desambiguación y se seleccionan hasta dos artículos.
4. El extractor obtiene título, infobox, párrafos, listas y secciones relevantes.
5. El contexto se ordena por relevancia respecto al tema y al aspecto solicitado.
6. El modelo genera una respuesta utilizando solamente el contexto recuperado.
7. Si el contexto no contiene el dato, el agente evita inventar una respuesta.

La recuperación actual es textual: no utiliza embeddings ni una base de datos vectorial.

## Pruebas y evaluación

Prueba manual de recuperación:

```powershell
python test_debug.py
```

Herramienta interactiva de normalización y sanitización:

```powershell
python consulta.py
```

Pruebas unitarias:

```powershell
python -m unittest test_evaluar3.py
```

Banco de evaluación:

```powershell
python evaluar3.0.py
python evaluar3.0.py --variantes base,thinking --casos tesla,hierro -v
python evaluar3.0.py --variantes base,sin_kiwix --casos tesla,hierro -v
python evaluar3.0.py --rep 3 --out resultados_eval.json
```

Los resultados detallados de las ejecuciones pueden guardarse en `resultados_eval.json`.

## Compilación con Nuitka

El entorno ya puede contener herramientas de compilación:

```powershell
python -m pip install -r requirements.txt
python -m nuitka --standalone --onefile --windows-console-mode=attach --include-data-dir=bin=bin --include-data-dir=datos=datos --include-data-dir=modelos=modelos --include-data-dir=icono=icono main.py
```

La distribución compilada debe conservar los archivos y carpetas `bin`, `datos`, `modelos` e `icono` junto a los recursos necesarios.

## Estructura

```text
RAG/
├── main.py                        # Inicio de servicios y bucle de consola
├── agent.py                       # Decisión, memoria y generación
├── config.py                      # Puertos, endpoints e historial
├── kiwix_client.py                # Recuperación y extracción de ZIM
├── consulta.py                    # Utilidad interactiva de búsqueda
├── evaluar3.0.py                  # Banco de evaluación
├── test_evaluar3.py               # Pruebas unitarias
├── resultados_eval.json           # Resultados de evaluación
├── requirements.txt               # Dependencias
├── bin/                           # Kiwix y llama-server
├── datos/wikipedia.zim            # Enciclopedia local
├── modelos/qwen.gguf              # Modelo GGUF
└── icono/                         # Recursos gráficos
```

## Documentación adicional

- [Documentación técnica](DOCUMENTACION_TECNICA_RAG.md)
- [Informe técnico del proyecto](INFORME_TECNICO_PROYECTO.md)

## Limitaciones

- La recuperación depende de la calidad de las búsquedas de Kiwix y del ZIM disponible.
- No existe persistencia del historial entre ejecuciones.
- No hay autenticación ni aislamiento de sesiones.
- No se registran todavía procedencia, tamaño o hash del ZIM y del modelo.
- Los endpoints pueden cambiarse mediante variables de entorno, pero por defecto solo usan `localhost`.
- El rendimiento depende del hardware, la cantidad de contexto y el modelo elegido.
