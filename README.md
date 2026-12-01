# For The Horde

Asistente de escritorio para **crear un personaje de la Horda en WoW: Forever
(EU PvP)** cuando el lock de facción se abre. Vigila el estado en
[hordeopen.com](https://hordeopen.com), y cuando hay ventana intenta crear el
personaje por ti: clica facción, raza, clase, escribe nombre y apellido
aleatorios y pulsa «Crear personaje» hasta que entra. Entonces para sola y
suena la alarma.

> 👉 **¿No eres técnico?** Lee **[LEEME.md](LEEME.md)**: la misma información
> explicada paso a paso, sin tecnicismos.

## Descargar (sin instalar nada)

**[ForTheHorde-windows.zip](https://github.com/AlvaroVFon/for-the-horde/releases/latest)**
— Windows 10/11, ~23 MB. Descomprimir, doble clic en `ForTheHorde.exe` y seguir
el `LEEME.md` que va dentro.

El `.exe` lo compila GitHub Actions en cada push (tests incluidos), así que no
hace falta instalar Python para usarlo.

> ⚠️ **Riesgo real.** Automatizar clics puede ir contra los Términos de Uso de
> Blizzard y conllevar sanciones en tu cuenta. Esta app **no** toca archivos del
> juego, no inyecta código y no lee memoria, pero el riesgo existe. Úsala solo
> con tu cuenta y bajo tu responsabilidad. Lee [docs/RIESGOS.md](docs/RIESGOS.md).

---

## Qué hace

- **Estado en vivo** de hordeopen.com (`eu-pvp`, `eu-rppvp`, `us-pvp`,
  `us-rppvp`): abierto/cerrado, probabilidad, última apertura y reportes.
- **Bucle de intentos** con intervalos sensatos: ~30 s cuando está cerrado,
  ~6 s cuando la web marca abierto, 45 s si el juego responde *throttled*.
- **Calibración por clics**: le muestras una vez dónde están los botones con F2.
  Funciona con cualquier resolución porque guarda posiciones relativas y
  recortes, y luego los busca por correlación de imagen.
- **Lectura del resultado**: distingue bloqueo, throttling, nombre ocupado,
  personaje de la Alianza y éxito.
- **Alarma** cuando el personaje entra, y parada automática.
- **Botón de pánico**: F8 para parar (también sirve mover el ratón a la esquina
  superior izquierda).
- Todo local: config, capturas de referencia y logs se quedan en `data/`.

## Requisitos

- **Windows 10 u 11.**
- **Python 3.11+** desde [python.org](https://www.python.org/downloads/windows/)
  (el instalador oficial incluye Tkinter). Marca *Add python.exe to PATH*.
- WoW abierto en **modo ventana** o **ventana completa** (no pantalla completa
  exclusiva: en exclusiva no se puede capturar ni clicar).
- **Sin personajes de la Alianza** en ese ruleset (en PvP una cuenta solo puede
  tener una facción). Si tienes alguno, bórralo antes (los de nivel 10+ se
  pueden restaurar).

## Instalación (sin compilar nada)

1. Descarga o clona esta carpeta en el PC.
2. Doble clic en **`run.bat`**. La primera vez crea `.venv` e instala NumPy y
   mss; después arranca la app directamente.
3. Listo. La configuración se guarda en `data/config.json`.

## Primer uso: calibrar (5 minutos)

La app no puede adivinar los botones de tu interfaz, así que se los enseñas una
vez:

1. Abre WoW y déjalo en la **lista de personajes**.
2. En la app, pulsa **«Calibrar…»**.
3. Sigue los pasos: coloca el ratón sobre cada elemento y pulsa **F2**. La
   ventana del asistente se oculta sola para no tapar el juego y guarda un
   recorte de esa zona.
   - Primero, algo de la **lista de personajes** (p. ej. «Entrar al mundo»).
   - Luego entras a **crear personaje**: Horda, raza, clase, botón
     **«Personalizar»**, (apariencia), campos de nombre (nombre y apellido) y
     botón de crear.
   - Al final, provoca el **error de bloqueo** intentando crear y apunta el
     mensaje («This faction is currently unavailable» o similar). Si el aviso
     tiene un botón **«Aceptar»**, apúntalo también: la app lo pulsará para
     cerrar el error y reintentar en bucle.
4. Los pasos opcionales (apariencia, aceptar del aviso de bloqueo,
   confirmación, throttling, nombre ocupado, Alianza) se saltan con **Esc**. Cuantos más apuntes, mejor interpreta la app
   lo que pasa, pero con los obligatorios ya funciona.

Consejo: pon la ventana del asistente arrimada a una esquina y no cambies el
tamaño ni la escala de UI de WoW después de calibrar.

Cuando termines, pulsa **«Comprobar»**: hace una captura real, dice qué puntos
encuentra y guarda `data/ultima-captura.png` para que veas exactamente lo que ve
la app. Comprueba solo la pantalla en la que estés en ese momento (lista de
personajes o creación); los avisos de error no salen salvo cuando el juego los
muestra. Si algo de la pantalla actual sale «NO encontrado», recalibra ese punto.

El juego debe estar en **ventana completa (maximizada)**, no en pantalla
completa exclusiva: así no cambia la resolución al darle el foco.

## Uso diario

1. Abre WoW en la pantalla de creación de personaje con la **Horda ya
   seleccionada** (la app volverá a clicar Horda de todos modos).
2. En la app pulsa **«Iniciar»** (F9).
3. Hay una cuenta atrás de 3 s y empieza. No uses el PC mientras corre: mueve el
   ratón de verdad.
4. Si entra, para sola, suena la alarma y te avisa. Entra al juego y comprueba
   que el personaje está ahí; a partir de ese momento ya puedes crear tu
   personaje definitivo con calma.

**Parar:** botón «Parar», tecla **F8**, o mueve el ratón a la esquina superior
izquierda (failsafe).

## Cómo decide

| Situación | Qué hace |
|---|---|
| La web marca `open` | Reintenta cada ~6 s (con ±20 % de variación) |
| La web marca `locked` | Reintenta cada ~30 s |
| El juego dice *throttled* | Espera 45 s |
| El nombre ya existe | Prueba otro nombre |
| Personaje de la Alianza | Para y te avisa (hay que borrarlo) |
| No reconoce la pantalla | **Para** y te avisa en vez de clicar a ciegas |
| Detecta creación | Para, alarma y mensaje |

Los intervalos, el límite de intentos y las listas de nombres y apellidos se
cambian en **Ajustes**.

## Compilar un .exe

```bat
run.bat            :: la primera vez, para crear el entorno
build_exe.bat      :: genera dist\ForTheHorde.exe
```

El `.exe` es autocontenido (no necesita Python instalado). Windows puede avisar
de que no está firmado: *Más información → Ejecutar de todas formas*. La carpeta
`data\` se crea junto al `.exe`.

## Publicar una release

Hay dos workflows en `.github/workflows/`:

- **`build-windows.yml`** — en cada push a `main` (o a mano): instala, pasa los
  tests y deja el `.exe` como artefacto. Sirve de red de seguridad.
- **`release.yml`** — **manual**. Actions → *release* → *Run workflow*.

Para publicar una versión:

1. Sube el número en `for_the_horde/__init__.py` (`__version__ = "x.y.z"`) y
   haz commit a `main`.
2. Actions → *release* → *Run workflow*. Deja `version` vacío para usar la del
   código (o escríbela; si no coincide, el workflow falla a propósito).
3. El workflow pasa los tests, compila `ForTheHorde.exe`, empaqueta el zip con
   el `LEEME.md`, crea el tag `vX.Y.Z` y publica la release con las notas
   generadas y la cabecera de avisos de `docs/release-header.md`.

Opciones del dispatch: `draft` (borrador, no visible) y `prerelease`.

## Estructura

```
for_the_horde/
  api.py           cliente de hordeopen.com/api/status
  automation.py    motor de intentos (Python puro, testeable)
  calibration.py   asistente F2 para apuntar los botones
  config.py        config + calibración persistida
  gameio.py        ventana, captura (mss) y clics (SendInput)
  vision.py        búsqueda de plantillas con NumPy (NCC por FFT)
  ui.py            ventana principal (Tkinter)
  __main__.py      punto de entrada
tests/             tests de visión, API, config, captura y motor
docs/RIESGOS.md    avisos legales y límites
data/              (se crea sola) config.json, calibration.json, patches/, logs/
```

### Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Los tests no necesitan Windows: el motor se prueba con un juego falso y
pantallas sintéticas.

## Problemas frecuentes

**«No encuentro la ventana de WoW».**
Abre el juego en modo ventana/ventana completa, no minimizado, y con el título
de la ventana visible.

**«No encuentro en pantalla el elemento X».**
Cambió el tamaño de la ventana, la escala de UI o el idioma del cliente.
Recalibra (o al menos vuelve a capturar ese punto).

**Todo se ve muy pequeño o descentrado (pantallas 4K / 150 %).**
La app se declara *DPI aware* al arrancar para que las coordenadas coincidan con
las capturas. Si aun así ves desplazamientos, prueba a poner la escala de
Windows al 100 % y recalibrar. También puedes arrancar con
`set FOR_THE_HORDE_DPI_AWARE=0` antes de `run.bat` (a costa de mezclar
coordenadas en algunos equipos).

**El juego dice «throttled».**
No insistas: la app ya espera 45 s. Bajar de ahí solo empeora.

**No suena / no me entero.**
Sube el volumen y revisa que el aviso del sistema no esté silenciado. La alarma
usa `winsound` (pitidos del sistema), no un archivo de audio.

## Créditos

- Datos de estado: **[Horde Open](https://hordeopen.com)** — proyecto fan de
  Stíny Lordaeronu. Uso de su API citando la fuente, como piden.
- Esta app es independiente, no está afiliada a Blizzard ni a Horde Open.
  World of Warcraft es una marca de Blizzard Entertainment.
