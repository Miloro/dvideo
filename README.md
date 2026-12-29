# Guardaclip

Descarga videos o solo el audio de YouTube, Facebook, Instagram y X. Usa [yt-dlp](https://github.com/yt-dlp/yt-dlp).

## Descargar
En [Releases](https://github.com/Miloro/dvideo/releases/latest): descomprime el archivo de tu sistema y abre `Guardaclip`. No necesita Python.

## Descargar solo un fragmento
Después de buscar el video, arrastra las puntas de la línea de tiempo o escribe el inicio y el fin (por ejemplo `1:23`). No aparece en listas ni en directos.

## Linux
- Abrir: `./instalar_y_abrir.sh`
- Crear versión portable: `.venv/bin/pip install pyinstaller && .venv/bin/python build.py`, queda en `dist/Guardaclip/`

## Windows
1. Instala Python 3.11 o superior desde python.org.
2. Copia esta carpeta y ejecuta `crear_exe_windows.bat`.
3. Copia la carpeta completa `dist\Guardaclip` a donde quieras; esa ya no necesita Python.

El `.exe` hay que crearlo en Windows: PyInstaller no compila para otro sistema.

## Publicar una versión
1. Cambia `VERSION` en `videodescarga/version.py`, por ejemplo a `1.1.0`, y súbelo a `main`.
2. Espera a que la ejecución de Actions quede en verde.
3. En Releases, «Draft a new release»: crea la etiqueta `v1.1.0` sobre `main`, escribe las novedades, marca «Pre-release» y publica, sin adjuntar archivos. También sirve subir la etiqueta con git.

GitHub crea la app para Windows y Linux, la prueba y, si todo sale bien, adjunta los archivos y la marca como última versión (ver `.github/workflows/compilar.yml`). No hace falta tener Windows.

## Actualizaciones
Al abrirse, la app consulta la última versión en Releases y, si hay una más nueva, ofrece instalarla. La versión portable se actualiza y se reabre sola; si se ejecuta desde el código, lleva a la página de descarga.

## Contenido que pide iniciar sesión
Entra al sitio en tu navegador y elígelo en Ajustes, «Usar sesión de». En Windows, Firefox suele ser el más fiable.

## Si un sitio deja de funcionar
Los sitios cambian seguido y yt-dlp se actualiza para seguirlos:

    .venv/bin/pip install -U -r requirements.txt

Si usas la versión portable, hay que publicar una versión nueva o volver a crearla.

## Pruebas
    .venv/bin/python -m unittest discover -s tests

Para probar la versión portable ya creada: `.venv/bin/python tests/probar_portable.py`
