"""Punto de entrada: `python -m horde_helper`."""

from __future__ import annotations

import argparse
import sys

from . import __app_name__, __version__
from . import paths


def _selftest() -> int:
    """Comprueba que la app puede ver la ventana, capturar y buscar rápido."""
    import time

    from .gameio import IS_WINDOWS, find_game_window, grab_full
    from .vision import find

    print(f"{__app_name__} {__version__} — diagnóstico")
    print(f"  Sistema: {'Windows' if IS_WINDOWS else sys.platform}")
    print(f"  Python: {sys.version.split()[0]}")
    print(f"  Datos: {paths.data_dir()}")

    window = find_game_window()
    if window is None:
        print("  Ventana de WoW: NO ENCONTRADA")
    else:
        print(f"  Ventana de WoW: «{window.title}» ({window.exe}) {window.rect.width}×{window.rect.height} en ({window.rect.left},{window.rect.top})")

    try:
        img, rect = grab_full()
    except Exception as exc:
        print(f"  Captura de pantalla: FALLA ({exc})")
        return 1
    print(f"  Captura: {img.shape[1]}×{img.shape[0]} desde ({rect.left},{rect.top})")

    # Medición de la búsqueda de plantillas en una zona realista.
    h, w = img.shape[:2]
    tpl = img[h // 4 : h // 4 + 60, w // 4 : w // 4 + 120]
    t0 = time.perf_counter()
    match = find(img, tpl, (0, 0, w // 2 + 200, h // 2 + 200), threshold=0.9)
    elapsed = (time.perf_counter() - t0) * 1000
    print(f"  Búsqueda de prueba: {elapsed:.1f} ms (coincidencia: {match is not None})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="horde_helper", description=f"{__app_name__} — asistente para el lock de la Horda.")
    parser.add_argument("--data-dir", help="Carpeta donde guardar config/calibración (por defecto ./data).")
    parser.add_argument("--dry-run", action="store_true", help="No toca el juego: solo simula los clics.")
    parser.add_argument("--ruleset", choices=["eu-pvp", "eu-rppvp", "us-pvp", "us-rppvp"], help="Ruleset a vigilar.")
    parser.add_argument("--check", action="store_true", help="Consulta el estado y sale (sin interfaz).")
    parser.add_argument("--selftest", action="store_true", help="Diagnóstico del entorno (ventana, captura, velocidad).")
    parser.add_argument("--version", action="version", version=f"{__app_name__} {__version__}")
    args = parser.parse_args(argv)

    base = paths.data_dir(args.data_dir)

    if args.check:
        from .api import ApiError, fetch_status

        try:
            status = fetch_status(args.ruleset or "eu-pvp")
        except ApiError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(f"{status.name}: {status.label}")
        print(f"  Última apertura: {status.last_open_text()}")
        if status.chance_score is not None:
            print(f"  Probabilidad: {status.chance_score}% ({status.chance_level})")
        print(f"  Reportes: {status.openers} abiertos / {status.lockers} cerrados")
        print(f"  {__version__}")
        return 0

    from .gameio import set_dpi_aware

    set_dpi_aware()

    if args.selftest:
        return _selftest()

    if args.ruleset:
        from .config import load_config, save_config

        cfg = load_config(base)
        cfg.ruleset = args.ruleset
        save_config(cfg, base)

    from .ui import App

    app = App(base, dry_run=args.dry_run)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
