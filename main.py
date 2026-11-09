"""
MÓDULO: main.py
DESCRIPCIÓN: Punto de entrada principal para interactuar con el agente por consola.
"""

import time
from agent import agente_react_con_memoria

if __name__ == "__main__":
    print("=== ASISTENTE LOCAL MODULAR (Windows 8 + Kiwix + Qwen 1.5B) ===")
    print("Escribe 'salir' para terminar.\n")
    
    while True:
        try:
            pregunta = input("Usuario: ")
            if pregunta.lower() in ["salir", "exit", "quit"]:
                break
            if not pregunta.strip():
                continue
                
            t_inicio = time.time()
            respuesta = agente_react_con_memoria(pregunta)
            t_total = time.time() - t_inicio
            
            print(f"\nRespuesta:\n{respuesta}")
            print(f"(Tiempo de respuesta: {t_total:.2f}s)\n" + "-"*40)
            
        except KeyboardInterrupt:
            print("\nSaliendo del sistema...")
            break