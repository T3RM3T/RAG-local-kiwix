"""
MÓDULO: agent.py
DESCRIPCIÓN: Lógica del agente ReAct y gestión de la memoria conversacional.
"""

import re
import openai
from config import MODEL_NAME, MAX_HISTORIAL
from kiwix_client import ejecutar_recuperacion_kiwix, sanitizar_busqueda

# Historial de conversación global
historial_chat = []

PATRON_ACCION = re.compile(
    r"^[ \t]*ACCI(?:O\u0301|[OÓ])N[ \t]*:[ \t]*BUSCAR[ \t]*"
    r"\[[ \t]*(?P<termino>[^\]\r\n]+?)[ \t]*\][ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
PATRON_RESPUESTA = re.compile(
    r"^[ \t]*RESPUESTA[ \t]*:[ \t]*(?P<respuesta>[\s\S]*)\Z",
    re.IGNORECASE | re.MULTILINE,
)


def agente_react_con_memoria(pregunta: str) -> str:
    global historial_chat
    
    prompt_sistema = (
        "Eres un agente autónomo de búsqueda local. Tu trabajo es analizar la consulta actual del usuario "
        "(teniendo en cuenta el historial de la conversación si es necesario) y decidir si necesitas buscar "
        "información en la enciclopedia o responder directamente.\n\n"
        "REGLAS ESTRUCTURALES:\n"
        "Debes responder OBLIGATORIAMENTE siguiendo uno de estos formatos:\n\n"
        "Ejemplo 1 (Requiere búsqueda):\n"
        "PENSAMIENTO: Necesito buscar la información solicitada.\n"
        "ACCION: BUSCAR[Término exacto a buscar]\n\n"
        "Ejemplo 2 (Conversación casual, saludo o respuesta directa usando el historial):\n"
        "PENSAMIENTO: Es una pregunta directa o continuación que no requiere nueva búsqueda.\n"
        "RESPUESTA: [Tu respuesta aquí]\n"
    )

    mensajes_fase1 = [{"role": "system", "content": prompt_sistema}]
    mensajes_fase1.extend(historial_chat)
    mensajes_fase1.append({"role": "user", "content": pregunta})

    try:
        res_paso1 = openai.ChatCompletion.create(
            model=MODEL_NAME,
            messages=mensajes_fase1,
            temperature=0.0,
        )
        
        salida_pensamiento = res_paso1.choices[0].message["content"].strip()

        match_accion = PATRON_ACCION.search(salida_pensamiento)
        match_respuesta = PATRON_RESPUESTA.search(salida_pensamiento)

        respuesta_final = ""

        if match_accion:
            termino_crudo = match_accion.group("termino").strip()
            termino_opt = sanitizar_busqueda(termino_crudo)
            
            contexto = ejecutar_recuperacion_kiwix(termino_opt)
            
            prompt_final = f"""Basándote en el historial de la conversación y exclusivamente en el siguiente contexto local, responde a la pregunta de forma natural y sintética.

                            Contexto Local:
                            {contexto}

                            Pregunta actual: {pregunta}
                            Respuesta:"""

            mensajes_fase2 = [{
                "role": "system",
                "content": (
                    "Eres un asistente preciso y directo. El contexto local separa "
                    "cada artículo por título y fuente, con una ficha breve y el "
                    "contenido organizado por secciones. Usa la ficha como orientación "
                    "y consulta las secciones para los detalles; no inventes datos que "
                    "no estén en el contexto."
                ),
            }]
            mensajes_fase2.extend(historial_chat)
            mensajes_fase2.append({"role": "user", "content": prompt_final})

            res_paso2 = openai.ChatCompletion.create(
                model=MODEL_NAME,
                messages=mensajes_fase2,
                temperature=0.0,
            )
            
            respuesta_final = res_paso2.choices[0].message["content"].strip()
            
        elif match_respuesta:
            respuesta_final = match_respuesta.group("respuesta").strip()
        else:
            respuesta_final = salida_pensamiento

        historial_chat.append({"role": "user", "content": pregunta})
        historial_chat.append({"role": "assistant", "content": respuesta_final})

        if len(historial_chat) > MAX_HISTORIAL:
            historial_chat = historial_chat[-MAX_HISTORIAL:]

        return respuesta_final

    except Exception as e:
        return f"[ERROR] Fallo en la ejecución del agente: {e}"