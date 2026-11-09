"""
ARCHIVO: test_debug.py
DESCRIPCIÓN: Permite probar funciones específicas de forma aislada sin levantar todo el agente.
"""

from kiwix_client import ejecutar_recuperacion_kiwix

print("=== PROBANDO BUSCADOR KIWIX DE FORMA AISLADA ===")
resultado = ejecutar_recuperacion_kiwix("Simon bolivar")
print("\nResultado obtenido:")
print(resultado)