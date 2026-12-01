"""
MÓDULO: config.py
DESCRIPCIÓN: Configuración global del cliente LLM y parámetros del sistema.
"""

import os

import openai

# Configuración del endpoint local para la versión clásica de OpenAI (0.28)
LLAMA_PORT = os.environ.get("LLAMA_PORT", "11435")
openai.api_base = os.environ.get(
    "LLAMA_BASE_URL", f"http://localhost:{LLAMA_PORT}/v1"
)
openai.api_key = "offline_token"

MODEL_NAME = "qwen-local"
KIWIX_BASE_URL = os.environ.get("KIWIX_BASE_URL", "http://localhost:8080")
KIWIX_BOOK_NAME = os.environ.get("KIWIX_BOOK_NAME", "wikipedia")
MAX_HISTORIAL = 10  # Equivalente a 5 turnos completos (usuario + asistente)