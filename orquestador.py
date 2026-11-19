"""
MÓDULO: main.py (Orquestador Todo-en-Uno)
DESCRIPCIÓN: Levanta Kiwix y el LLM en segundo plano, abre la interfaz de chat y libera RAM al cerrar.
"""

import os
import sys
import time
import atexit
import argparse
import subprocess
import requests
from agent import agente_react_con_memoria

# --- CONFIGURACIÓN FIJA POR DEFECTO ---
DEFAULT_KIWIX_BIN = os.path.join("bin", "kiwix-serve.exe")
DEFAULT_LLM_BIN = os.path.join("bin", "llama-server.exe")
DEFAULT_ZIM = os.path.join("datos", "wikipedia.zim")
DEFAULT_MODEL = os.path.join("modelos", "qwen.gguf")

procesos_activos = []

def limpiar_procesos():
    """Cierra los servidores en segundo plano al salir para liberar la RAM en Windows 8."""
    print("\n[SISTEMA] Cerrando motores locales y liberando memoria RAM...")
    for p in procesos_activos:
        try:
            p.terminate()
            p.wait(timeout=3)
        except Exception:
            p.kill()

# Registramos la limpieza automática incluso si hay un cierre inesperado
atexit.register(limpiar_procesos)

def esperar_servicio(url: str, nombre: str, reintentos: int = 15) -> bool:
    """Espera a que el servidor local responda antes de iniciar el chat."""
    for _ in range(reintentos):
        try:
            res = requests.get(url, timeout=1)
            if res.status_code in [200, 400, 404]:
                return True
        except requests.exceptions.RequestException:
            time.sleep(1)
    print(f"[ERROR] Tiempo de espera agotado para {nombre} ({url}).")
    return False

def iniciar_servicios(zim_path: str, model_path: str):
    """Levanta Kiwix-serve y Llama-server sin abrir ventanas adicionales."""
    # Flag de Windows para ocultar las consolas secundarias
    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

    print("[1/2] Iniciando servidor de conocimiento local (Kiwix)...")
    if not os.path.exists(zim_path):
        print(f"[ERROR CRÍTICO] No se encuentra el archivo ZIM en: {zim_path}")
        sys.exit(1)

    cmd_kiwix = [DEFAULT_KIWIX_BIN, "--port", "8080", zim_path]
    p_kiwix = subprocess.Popen(cmd_kiwix, creationflags=creation_flags)
    procesos_activos.append(p_kiwix)

    if not esperar_servicio("http://localhost:8080/", "Kiwix-serve"):
        sys.exit(1)

    print("[2/2] Cargando modelo neuronal en memoria (Qwen 1.5B)...")
    if not os.path.exists(model_path):
        print(f"[ERROR CRÍTICO] No se encuentra el modelo GGUF en: {model_path}")
        sys.exit(1)

    # Parámetros optimizados para bajo consumo de RAM y CPU en Windows 8
    cmd_llm = [
        DEFAULT_LLM_BIN,
        "-m", model_path,
        "--port", "11434",
        "-c", "2048",          # Contexto estricto para ahorrar RAM
        "-t", "2",             # Hilos físicos (ajustar según núcleos reales del Core i3)
        "--mlock"              # Evita que Windows envíe el modelo al archivo de paginación (disco)
    ]
    p_llm = subprocess.Popen(cmd_llm, creationflags=creation_flags)
    procesos_activos.append(p_llm)

    if not esperar_servicio("http://localhost:11434/v1/models", "Servidor LLM", reintentos=25):
        sys.exit(1)

if __name__ == "__main__":
    # Soporte para argumentos opcionales por consola
    parser = argparse.ArgumentParser(description="Asistente Offline Todo-en-Uno")
    parser.add_argument("--zim", default=DEFAULT_ZIM, help="Ruta opcional al archivo .zim")
    parser.add_argument("--modelo", default=DEFAULT_MODEL, help="Ruta opcional al modelo .gguf")
    args = parser.parse_args()

    os.system("cls" if os.name == "nt" else "clear")
    print("==========================================================")
    print("      INICIALIZANDO ENTORNO DE IA OFFLINE (WINDOWS 8)     ")
    print("==========================================================")

    iniciar_servicios(args.zim, args.modelo)

    os.system("cls" if os.name == "nt" else "clear")
    print("==========================================================")
    print("   ASISTENTE LOCAL LISTO | Escribe 'salir' para cerrar    ")
    print("==========================================================\n")

    while True:
        try:
            pregunta = input("Tú: ")
            if pregunta.lower() in ["salir", "exit", "quit"]:
                break
            if not pregunta.strip():
                continue

            print("Pensando...", end="\r")
            t_inicio = time.time()
            respuesta = agente_react_con_memoria(pregunta)
            t_total = time.time() - t_inicio

            print(f"IA ({t_total:.1f}s): {respuesta}\n" + "-" * 58)

        except KeyboardInterrupt:
            break