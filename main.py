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
from config import LLAMA_PORT, MODEL_NAME

# --- EXTRAEMOS LA RUTA BASE DEL SCRIPT PARA CONFIGURACIONES RELATIVAS ---

def obtener_ruta_base() -> str:
    if getattr(sys, 'frozen', False) or "__compiled__" in globals():
        # sys.argv[0] siempre contiene la ruta exacta del .exe que el usuario ejecutó
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    
    return os.path.dirname(os.path.abspath(__file__))

# --- CONFIGURACIÓN FIJA POR DEFECTO ---
BASE_DIR = obtener_ruta_base()
DEFAULT_KIWIX_BIN = os.path.join(BASE_DIR, "bin", "kiwix-serve.exe")
DEFAULT_LLM_BIN = os.path.join(BASE_DIR, "bin", "llama-server.exe")
DEFAULT_ZIM = os.path.join(BASE_DIR, "datos", "wikipedia.zim")
DEFAULT_MODEL = os.path.join(BASE_DIR, "modelos", "qwen.gguf")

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


def esperar_modelo_llm(proceso, model_name: str, reintentos: int = 25) -> bool:
    """Espera al servidor LLM y comprueba que anuncie el alias esperado."""
    url = f"http://localhost:{LLAMA_PORT}/v1/models"
    for _ in range(reintentos):
        if proceso.poll() is not None:
            print(
                f"[ERROR] llama-server terminó durante el inicio "
                f"(código {proceso.returncode})."
            )
            return False
        try:
            res = requests.get(url, timeout=1)
            if res.status_code == 200:
                try:
                    payload = res.json()
                except ValueError:
                    print("[ERROR] llama-server devolvió una respuesta JSON inválida.")
                    return False
                if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                    print("[ERROR] llama-server devolvió un formato de modelos inesperado.")
                    return False

                ids = [
                    modelo["id"]
                    for modelo in payload["data"]
                    if isinstance(modelo, dict) and isinstance(modelo.get("id"), str)
                ]
                if model_name in ids:
                    return True

                disponibles = ", ".join(ids) if ids else "(ninguno identificado)"
                print(
                    f"[ERROR] El servidor LLM responde, pero no anuncia "
                    f"'{model_name}'. Modelos disponibles: {disponibles}."
                )
                return False
        except requests.exceptions.RequestException:
            time.sleep(1)

    print(f"[ERROR] Tiempo de espera agotado para el servidor LLM ({url}).")
    return False


def iniciar_servicios(zim_path: str, model_path: str):
    """Levanta Kiwix-serve y Llama-server sin abrir ventanas adicionales."""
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

    cmd_llm = [
        DEFAULT_LLM_BIN,
        "-m", model_path,
        "--alias", MODEL_NAME,
        "--port", LLAMA_PORT,
        "-c", "4096",
        "-t", "2"
    ]
    p_llm = subprocess.Popen(cmd_llm, creationflags=creation_flags)
    procesos_activos.append(p_llm)

    if not esperar_modelo_llm(p_llm, MODEL_NAME, reintentos=25):
        sys.exit(1)


if __name__ == "__main__":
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