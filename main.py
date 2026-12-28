import sys


def self_test(url, folder):
    """Guardaclip --autoprueba URL CARPETA: descarga un MP3 sin abrir ventana.

    El resultado queda en CARPETA/autoprueba.txt, porque en Windows el
    ejecutable no tiene consola donde mostrarlo.
    """
    import traceback
    from pathlib import Path
    try:
        from videodescarga import engine
        text, code = repr(engine.download(url, folder, audio="MP3 128 kbps")), 0
    except Exception:
        text, code = traceback.format_exc(), 1
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "autoprueba.txt").write_text(text, encoding="utf-8")
    if sys.stdout:
        print(text.encode("ascii", "backslashreplace").decode(), flush=True)
    return code


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--autoprueba":
        sys.exit(self_test(sys.argv[2], sys.argv[3]))
    if sys.argv[1:] == ["--comprobar"]:
        # Lo usa el actualizador: si la versión nueva no carga, no se instala.
        from videodescarga import engine, ui
        engine.base_options()
        sys.exit(0)
    from videodescarga.ui import main
    main()
