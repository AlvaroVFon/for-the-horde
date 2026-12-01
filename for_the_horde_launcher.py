"""Arranque para PyInstaller.

Importa el paquete (con imports relativos) en vez de ejecutar `__main__.py`
como script suelto, que rompería los imports relativos.
"""

from for_the_horde.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
