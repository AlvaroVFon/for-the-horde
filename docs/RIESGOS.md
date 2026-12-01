# Riesgos y límites

Esto no es un proyecto oficial de Blizzard ni de Horde Open. Es una herramienta
personal para automatizar clics en tu propio PC. Antes de usarla, lee esto.

## 1. Términos de uso de Blizzard

Automatizar clics puede incumplir los Términos de Uso de Blizzard. Aunque esta
app no toca archivos del juego, no inyecta código, no lee memoria y no instala
nada dentro de WoW, **el riesgo de aviso, suspensión o ban existe y es tuyo**.
La propia web hordeopen.com lo dice en su sección de riesgos.

Recomendación, también suya: lo más seguro es enterarte del aviso (Discord,
web) y crear el personaje a mano. Esta app es para cuando no puedes estar
delante del PC.

## 2. Qué hace exactamente

- Consulta `https://hordeopen.com/api/status` (datos públicos) cada ~20 s.
- Hace capturas de la ventana de WoW con `mss` y busca recortes que tú mismo
  calibraste (correlación cruzada normalizada).
- Mueve el ratón y pulsa teclas como lo haría una persona, con `SendInput`.
- Se para sola y suena una alarma al detectar que el personaje se creó.

## 3. Qué NO hace

- No modifica archivos del juego ni instala addons.
- No lee memoria del proceso, no inyecta DLLs, no engancha el cliente.
- No automatiza el juego en sí (combate, movimiento, farming): solo la pantalla
  de creación de personaje.
- No envía tus datos a ningún sitio: la config y la calibración se quedan en
  `data/` junto a la app.

## 4. Límites reales

- **Depende de tu resolución y escala de UI.** Si cambias el tamaño de la
  ventana o la escala de la interfaz, vuelve a calibrar.
- **Depende de la ventana en primer plano.** Mientras corre, no uses el PC para
  otra cosa: la app mueve el ratón de verdad.
- **El estado de hordeopen.com son reportes de jugadores** y puede ir con
  retraso. La app no "sabe" si la Horda está abierta: lo intenta y lee el
  mensaje del juego.
- **Throttling.** Si el juego responde "currently throttled", la app espera 45 s.
  Machacar el botón no acelera nada.
- **No hay garantía.** La Horda puede tardar semanas en abrirse y la app puede
  no pillarlo nunca.

## 5. Tu cuenta, tu decisión

Usa la app solo con tu cuenta de Battle.net, en tu PC, y bajo tu
responsabilidad. Ni Blizzard ni Horde Open ni el autor de esta herramienta se
hacen responsables de lo que pase con tu cuenta.
