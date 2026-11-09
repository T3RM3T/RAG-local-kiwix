"""
MÓDULO: config.py
DESCRIPCIÓN: Configuración global del cliente LLM y parámetros del sistema.
"""

import openai

# Configuración del endpoint local para la versión clásica de OpenAI (0.28)
openai.api_base = "http://localhost:11434/v1"
openai.api_key = "offline_token"

MODEL_NAME = "qwen-local"
KIWIX_BASE_URL = "http://localhost:8080"
MAX_HISTORIAL = 6  # Equivalente a 3 turnos completos (usuario + asistente)