from kiwix_client import _normalizar_titulo_busqueda, sanitizar_busqueda

while True:
    print("\n--- Consulta de información ---")
    print("1. Normalizar título de búsqueda")
    print("2. Sanitizar búsqueda")
    opcion = input("Selecciona una opción: ")
    if opcion == "1":
        consulta = input("Introduce tu consulta: ")
        if not consulta:
            break
        consulta_normalizada = _normalizar_titulo_busqueda(consulta)
        print(f"Consulta normalizada: {consulta_normalizada}")
    elif opcion == "2":
        consulta = input("Introduce tu consulta: ")
        if not consulta:
            break
        consulta_sanitizada = sanitizar_busqueda(consulta)
        print(f"Consulta sanitizada: {consulta_sanitizada}")
    elif opcion.lower() in ["q"]:
        break

    else:
        print("Opción no válida.")
