# Narración de libros y seguimiento de escucha

Todo está integrado en `~/Developer/AudioLibro`, en **un único FastAPI**. No se cambia la app móvil ni la copia de Escritorio. En esta copia antes solo existía la interfaz del laboratorio: ahora se añade biblioteca y reproductor a esa misma aplicación, compartiendo servidor, API, estilos y motores.

## Iniciar y probar

```sh
cd ~/Developer/AudioLibro
./iniciar-audiolibro.command
```

Abre http://127.0.0.1:8001/web/. El laboratorio sigue en http://127.0.0.1:8001/voices/. El lanzador anterior `iniciar-voces.command` también inicia ahora el servidor completo; no ejecutes los dos simultáneamente.

1. Crea un libro e importa PDF o fotografías. El PDF con texto se extrae directamente; las imágenes pasan por OCR. Puedes dividir fotos dobles.
2. Abre **Páginas y texto aprobado**, revisa cada página y pulsa **Aprobar texto**. La generación exige que todas las páginas tengan texto aprobado.
3. En **Voz y versiones de narración**, elige motor, voz y velocidad. Nuevos libros: **Kokoro / Dora / 1,05×**. Paulina mejorada sigue disponible.
4. Pulsa **Generar libro con esta voz**. Se generan fragmentos en orden de página y oración. Puedes ver su estado y reintentar solo uno o todos los pendientes. Los fragmentos listos se reutilizan.
5. Pulsa **Escuchar libro**. Avanza automáticamente al siguiente fragmento y muestra la página actual. Hay pausa, búsqueda dentro del fragmento, ±10 s y anterior/siguiente. No salta un fragmento que aún no esté listo.
6. Pausa a mitad de una frase, recarga y pulsa **Continuar escuchando — Página X**. Recupera el fragmento y el segundo guardados. **Desde el comienzo** permite reiniciar voluntariamente.
7. Para exportar, abre **Capítulos y descarga M4A**. Descarga el libro completo o un rango. Puedes guardar rangos con nombre como capítulos.
8. Cambia de voz y genera otra versión. La anterior y su progreso quedan disponibles en **Narraciones guardadas**. Una voz diferente retoma el fragmento de texto correspondiente desde el inicio: no reutiliza sus segundos antiguos.

## Persistencia y migración

Se usa `backend/data/library.sqlite3`. Antes de la primera migración se hace una copia SQLite consistente en `backend/data/library.before-narrations.sqlite3`, sin sobrescribirla en reinicios posteriores. Tablas nuevas y aditivas:

- `narrations`: versión, libro, configuración, huella del texto/orden/aprobación y fecha.
- `narration_items`: secuencia estable de fragmentos, página original y número de página en esa versión, texto y referencia al audio.
- `audio_clips`: archivo, configuración, duración real, estado, error y métricas por fragmento.
- `book_narration`: versión activa y últimos ajustes de generación de cada libro.
- `listening_progress`: progreso **por libro y versión**, fragmento, página, segundo decimal, fecha UTC y estado `in_progress`/`finished`.
- `listening_sessions`: sesión activa y secuencia para descartar actualizaciones antiguas.
- `book_chapters`: nombres y rangos definidos por identificadores de páginas.

Los archivos nuevos se guardan en `backend/data/audio/narrations/`; registros de trabajos en `backend/data/jobs/`; exportaciones en `backend/data/exports/`. Todo se excluye de Git mediante la regla existente `backend/data/`.

Los registros originales de libros, imágenes, textos, audios y exportaciones no se reescriben al migrar. Audios antiguos se incorporan como una versión `legacy`, sin inventar la voz o velocidad que no constan en sus metadatos. Si solo algunas páginas tenían audio, la versión se muestra como parcial y no publica un porcentaje total.

## Guardado y restauración

El navegador usa `audio.currentTime` (segundos, no solo página) y envía progreso aproximadamente cada cinco segundos mientras reproduce. También guarda en pausa, búsqueda, fin/cambio de fragmento y salida/cambio de libro. En `visibilitychange`/`pagehide` intenta un envío adicional mediante `sendBeacon` (o `fetch keepalive`). No depende de localStorage ni exclusivamente del cierre de la pestaña.

Cada petición lleva un token de sesión y un contador creciente. Una nueva sesión de escucha para el mismo libro invalida la anterior. Peticiones retrasadas con una secuencia antigua no hacen retroceder el progreso; una búsqueda manual hacia atrás sí es válida si es la actualización más reciente. La aplicación pausa el reproductor antiguo si otra pestaña toma el control. La API valida libro, narración, fragmento y duración.

El porcentaje es **posición en la duración total**, no una prueba de que hayas escuchado cada segundo. Usa duraciones PCM reales. No se muestra mientras falten fragmentos, haya archivos perdidos o el texto/orden del libro haya cambiado respecto a la narración. `finished` solo se admite al alcanzar el final del último fragmento de una narración completa y vigente.

Cambiar de voz crea archivos y versión distintos. El progreso original se conserva. La referencia lógica usa página, texto del fragmento y número de aparición de ese texto. Si se conserva exactamente el mismo archivo se mantienen los segundos. Si cambia el audio, se restaura al inicio del fragmento lógico; si también cambió el texto, se busca el fragmento más cercano dentro de la misma página. Si la página desapareció y no hay correspondencia fiable, se ofrece empezar desde el comienzo y se conserva el registro anterior.

## API reutilizable por un futuro cliente móvil

- `GET /reading/books`: biblioteca con estado de escucha y porcentaje.
- `GET /books/{book}/reading`: versión activa, manifiesto ordenado, ajustes, versiones y progreso.
- `POST /books/{book}/narrations`: `{engine, voice, speed}`; valores omitidos = Kokoro, Dora, 1.05.
- `GET /narrations/{id}`: fragmentos con estado, duración y URL.
- `POST /narrations/{id}/retry?fragment_id=...`: reintento individual; sin parámetro, todos los pendientes/fallidos.
- `PUT /books/{book}/narration`: `{narration_id}` para seleccionar una versión conservada.
- `POST /books/{book}/listening-session`: `{narration_id}`; devuelve `token` y progreso restaurable.
- `GET /books/{book}/progress?narration_id=...`: consulta; versión activa si se omite el parámetro.
- `PUT` o `POST /books/{book}/progress`: `{narration_id, fragment_id, seconds, status, token, sequence}`. POST permite `sendBeacon`. El servidor deriva la página del manifiesto, no confía en un número enviado por el cliente.
- `POST /narrations/{id}/export`: `{}` para libro completo o `{first: 1, last: 3}` para rango.
- `GET/POST /books/{book}/chapters`: capítulos con `title`, `start_page`, `end_page` (IDs de páginas).

Los endpoints originales de PDF, OCR, aprobación y exportaciones siguen disponibles. El endpoint antiguo de audio por página sigue siendo compatible; la nueva web utiliza los manifiestos versionados para evitar mezclar voces.

## Motores y recursos

El laboratorio y los libros comparten `tts/text.py` y `tts/render.py`: segmentación, preparación conservadora, pausas, fundidos breves y normalización. Cada fragmento es PCM mono a 24 kHz. Las pausas forman parte de los archivos, incluidas sus duraciones. La reproducción web añade el pequeño tiempo de carga del siguiente archivo; la exportación M4A concatena PCM sin esa espera de red.

Los libros cargan un modelo por lote de hasta 80 fragmentos. Un bloqueo compartido con el laboratorio evita dos modelos activos al mismo tiempo. Cada fragmento correcto se confirma individualmente en SQLite: un fallo posterior o reinicio no exige repetir los que ya están listos. El trabajador sale al acabar el lote, liberando Metal. Las descargas siguen desactivadas durante síntesis.

## Límites

- macOS Apple Silicon, modelo instalado y Paulina mejorada descargada para usarla. No hay autenticación ni sincronización móvil/nube.
- Si cierras abruptamente el navegador o el Mac pierde energía, puede perderse lo escuchado desde el último guardado confirmado (normalmente hasta unos cinco segundos con conexión). El envío al cerrar no es una garantía; sin backend disponible no hay persistencia nueva hasta reconectar.
- La restauración entre voces es a nivel de fragmento, no alineación palabra a palabra. Los segundos solo se conservan al reutilizar exactamente el mismo audio.
- Los capítulos son rangos manuales; no se detecta automáticamente el índice del PDF ni se insertan marcadores de capítulos dentro del contenedor M4A.
- El progreso corresponde al reproductor web; escuchar el M4A descargado en otra aplicación no actualiza SQLite.
- La importación PDF conserva el límite previo de 50 MB / 300 páginas.
- Ejecuta una sola instancia de este backend para esta biblioteca, sin múltiples workers de Uvicorn.

## Verificación

```sh
cd ~/Developer/AudioLibro/backend
.venv-kokoro/bin/python -m pytest -q
```

La prueba real opcional siguiente necesita el servidor iniciado; crea un **nuevo libro de prueba** de tres páginas, aprueba ese texto de prueba, genera Dora y exporta M4A. No borra archivos:

```sh
cd ~/Developer/AudioLibro
backend/.venv-kokoro/bin/python backend/scripts/verify_narration_live.py
```

La evidencia se guarda en `backend/data/verification/live-result.json`.

Referencias de comportamiento del navegador: [currentTime](https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/currentTime) y [sendBeacon y eventos de ciclo de vida](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/sendBeacon).


### Resultados de esta verificación

- **23 pruebas Python + 3 pruebas del guardado JavaScript**, todas correctas; dependencias sin conflictos.
- PDF real de prueba de 3 páginas: **16 fragmentos, 58,31 s de audio Dora a 1,05×**, generados en aproximadamente **6,17 s** en este Mac.
- M4A completo generado y decodificado con `afconvert`: duración 58,31 s.
- Navegador: reproducción automática pasó de página 1 a página 3; se guardó durante la escucha y al pausar. Recargar recuperó el fragmento y los segundos.
- Reinicio real de Python: SQLite conservó exactamente **1,893884 s** del fragmento de página 3; al continuar, el navegador empezó desde esa posición.
- Paulina generó otra versión completa del mismo libro y retomó a 0 s en el fragmento correspondiente. Volver a Dora recuperó su progreso original. Paulina terminó y conservó estado `finished` independiente.
- Segundo libro real con progreso de 0,5 s: el primero no cambió.
- Repetir generación Dora: mismo identificador y todas las fechas de modificación de WAV intactas.
- Comparación contra copia previa: todos los registros de libros/páginas/exportaciones anteriores permanecen iguales. Se añadieron dos libros claramente identificados como pruebas; no se borró ningún libro.

Archivos de evidencia locales (ignorados por Git): `backend/data/verification/live-result.json`, `before-restart.json`, `voice-and-independence.json` y PDF de prueba. Las cifras describen esta prueba corta, no garantizan tiempos para libros largos.
