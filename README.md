# AudioLibro: versión web local

Para biblioteca, narración con **Dora a 1,05×**, progreso de escucha y laboratorio de voces:

```sh
cd ~/Developer/AudioLibro
./iniciar-audiolibro.command
```

Abre http://127.0.0.1:8001/web/. Consulta [NARRACION-Y-PROGRESO.md](NARRACION-Y-PROGRESO.md) para el flujo actual, migración, API y límites; [VOCES.md](VOCES.md) conserva la instalación de Kokoro y la comparación de voces.

---

# AudioLibro

Primera versión personal para iPhone + Mac en la misma Wi-Fi, sin cuentas ni API de pago. Fotos → OCR → revisión y aprobación explícita → voz local → reproducción. La app guarda capturas pendientes y el marcador de escucha en el iPhone; el Mac conserva la biblioteca completa.

## Estructura

- `app/`: Expo SDK 57, React Native, TypeScript. `App.tsx` contiene las pantallas; `src/api.ts` el cliente HTTP; `src/components/reader.tsx` el reproductor y marcador.
- `backend/audiolibro/main.py`: FastAPI, API, SQLite y cola de un trabajador.
- `backend/audiolibro/engines.py`: OCR, fragmentación e interfaz `SpeechEngine` para sustituir el proveedor de voz.
- `backend/data/`: SQLite, imágenes originales y páginas divididas, audio WAV. Se crea automáticamente y no se versiona.
- `backend/tests/`: pruebas de aprobación, persistencia, orden, reintento, errores e idempotencia.

## Instalación en macOS

Requiere Node 22.13 o superior, Python 3.12 y Homebrew. Instala Expo Go en el iPhone, compatible con SDK 57. No hace falta Xcode para Expo Go.

```bash
cd /Users/juansebastianossa_1/Desktop/AudioLibro
brew install tesseract tesseract-lang
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.lock.txt
tesseract --list-langs
say -v '?' | rg 'es_'
cd app
npm ci
```

La lista de Tesseract debe incluir `spa`. La voz predeterminada es **Mónica**. Si no aparece, descarga una voz española en Ajustes del Sistema → Accesibilidad → contenido leído/lectura y habla → voz del sistema (el nombre varía por macOS), o utiliza una voz española que aparezca en `say -v '?'`.

## Iniciar el backend (Terminal 1)

```bash
cd /Users/juansebastianossa_1/Desktop/AudioLibro/backend
source .venv/bin/activate
export AUDIOLIBRO_VOICE='Mónica'
python -m uvicorn audiolibro.main:app --host 0.0.0.0 --port 8000
```

Usa **un solo proceso**, sin `--workers` múltiples. El servidor en Terminal tiene acceso a la voz de macOS. No necesita mantener abierta una sesión de Codex. Mac encendido y sin suspensión mientras procesa o transmite audio. El servidor escucha en la red local, sin autenticación: úsalo en una red de confianza y no abras el puerto en el router.

Los datos están en `backend/data`, independientemente del directorio de arranque. Para otra ubicación persistente: `export AUDIOLIBRO_DATA='/ruta/absoluta/biblioteca'` antes de iniciar. Para respaldo, detén el servidor y copia esa carpeta completa. No la borres al actualizar código.

## IP del Mac y Expo (Terminal 2)

```bash
ipconfig getifaddr en0
```

Si no devuelve la IP de Wi-Fi, consulta Ajustes del Sistema → Wi-Fi → Detalles → Dirección IP, o `networksetup -listallhardwareports` para identificar la interfaz y usa `ipconfig getifaddr NOMBRE_INTERFAZ`.

```bash
cd /Users/juansebastianossa_1/Desktop/AudioLibro/app
npx expo start --lan
```

1. Conecta Mac e iPhone a la misma Wi-Fi (evita una red de invitados con aislamiento entre dispositivos).
2. Escanea el QR de Expo con la cámara del iPhone y abre Expo Go.
3. Permite acceso a red local y cámara cuando se solicite.
4. En **Ajustes** de AudioLibro, escribe `http://IP_DEL_MAC:8000`, por ejemplo `http://192.168.1.25:8000`, y pulsa **Guardar y comprobar**.
5. Puedes abrir `http://IP_DEL_MAC:8000/health` en Safari del iPhone: debe mostrar `ok`, `ocr_spanish` y `say` como `true`. Documentación interactiva: la misma dirección con `/docs`.

Si falla: comprueba IP actual, ambos procesos, permiso de red local de Expo Go y firewall de macOS (permitir Python/Terminal). `localhost` en el iPhone apunta al teléfono. Si cambia la IP del Mac, actualiza Ajustes. Los marcadores y capturas se guardan por dirección de servidor y libro; usa una reserva DHCP si quieres mantener una IP estable.

## Probar con tres páginas reales

1. Crea un libro con título y autor opcional. Fotografía la primera página con luz uniforme, cámara paralela y sin dedos sobre el texto. Recorta en el editor nativo, revisa la vista previa y pulsa **Agregar a la lista**. Puedes volver a tomarla o descartarla.
2. Agrega las otras dos páginas, usando también **Elegir foto y recortar**. Antes de enviar, mueve una captura hacia arriba y elimina una captura sobrante para comprobar los controles. La cola sobrevive al cierre de la app.
3. Alternativa de doble página: toma una sola foto de dos páginas con el pliegue centrado y marca **La foto contiene dos páginas**. El Mac guarda el original y crea izquierda y derecha, en ese orden. No detecta el pliegue automáticamente; si está descentrado, captura cada página por separado.
4. Pulsa **Enviar fotos al Mac** y luego **Reconocer páginas pendientes**. Observa pendiente → procesando → texto listo. Puedes reordenar las páginas guardadas con las flechas.
5. Abre **Revisar / escribir texto**, coteja con la foto y corrige acentos, encabezados y números que no quieras escuchar. **Guardar borrador** no autoriza voz; **Guardar y aprobar texto** sí. No se genera audio automáticamente.
6. Genera la primera página individualmente. Selecciona las otras dos y genera el conjunto. Espera **Audio listo**. Los errores se muestran en cada página; reintenta OCR o audio solamente en la afectada. Puedes escribir manualmente si el OCR falla.
7. Reproduce, pausa y prueba ±15 s y fragmento anterior/siguiente. Se concatenan los fragmentos disponibles en el orden de las páginas. El marcador conserva página, fragmento y tiempo aproximadamente cada 3 segundos en ese iPhone; vuelve a abrir el libro para retomarlo.
8. Cierra y abre la app; reinicia el backend. Los textos y audios deben seguir disponibles. **Generar audio** sobre texto ya generado reutiliza los archivos existentes. Editar/desaprobar texto invalida el audio asociado y exige aprobación de nuevo.
9. Para probar recuperación: detén el backend durante un trabajo, vuelve a iniciarlo y reintenta la página marcada como error. Para probar red, detén el backend antes de enviar: las capturas quedan pendientes; tras reconectar vuelve a enviar. El identificador persistente de cada captura evita duplicados.

## Decisiones y límites

**OCR:** Tesseract 5 con modelo `spa`, gratuito y local, apropiado para texto impreso y fácil de instalar con Homebrew. Pillow aplica orientación EXIF, escala de grises, contraste, ampliación de imágenes pequeñas y nitidez; Tesseract segmenta los bloques. Se unen palabras cortadas por guion al final de línea. No corrige perspectiva, curvatura de libros ni inclinación fuerte; captura bien alineada y revisión humana siguen siendo necesarias. Referencia: https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html.

**Voz:** `say` de macOS con Mónica, PCM WAV mono/local, sin claves. Es comprensible pero puede sonar robótica, con pausas poco naturales entre fragmentos y pronunciación imperfecta de nombres. La instalación inicial de voces puede necesitar internet; después la síntesis es local. `SpeechEngine.synthesize(text, destination)` permite sustituirla sin cambiar la API móvil. Fragmentos de unas 900 letras, preferentemente por oraciones, guardados en orden. Un fallo reintenta esa página completa, no todo el libro. WAV ocupa más espacio que AAC.

**Almacenamiento:** imágenes, texto y archivos de voz son persistentes; los trabajos activos se marcan como error al reiniciar para reintento explícito. Los archivos antiguos de páginas eliminadas o audios invalidados se conservan en disco en esta versión; falta una herramienta de limpieza. El número de página representa el orden dentro del libro, no detecta el número impreso. No hay cifrado, cuentas, sincronización multiusuario ni edición concurrente.

**App:** módulos instalados mediante `expo install` para SDK 57; `expo-audio` en lugar del obsoleto `expo-av`, recorte nativo con `expo-image-picker`, controles con `@expo/ui`. Expo Doctor detectó y se añadió el peer `expo-asset`. No fue necesario cambiar de motor por incompatibilidad. Expo Router proporciona la ruta raíz; los pasos del flujo se mantienen como estado de esa pantalla. La versión prioriza libros pequeños: las listas de páginas aún no están virtualizadas. El marcador se guarda en el teléfono, no en el Mac. El reproductor recorre únicamente páginas con audio disponible. Audio en primer plano; continuidad con pantalla bloqueada/segundo plano no está garantizada en esta versión. Ahora permite preparar un M4A completo y descargarlo al iPhone: consulta la sección Descargas. Para procesar contenido nuevo todavía necesitas el Mac.

**Fuera de Wi-Fi:** las descargas permiten escuchar audio ya generado. Para procesar libros nuevos fuera de la red faltaría conectividad privada segura al Mac, autenticación, TLS y una política de acceso. No publiques este servidor tal como está en internet. No se ha configurado nube, despliegue ni App Store.

## Verificaciones

```bash
cd /Users/juansebastianossa_1/Desktop/AudioLibro/backend
.venv/bin/python -m pytest -q
cd ../app
npx tsc --noEmit
npx expo lint
npx expo-doctor
npx expo export --platform ios
```

Pruebas automatizadas del backend con motores controlados: flujo, bloqueo sin aprobación, doble página, reintentos, persistencia, recuperación tras interrupción, imágenes inválidas y orden. Prueba adicional ejecutada con Tesseract real sobre imagen sintética en español y `say` real sobre WAV no vacío. Eso no sustituye la prueba de tres fotografías reales en el iPhone: cámara, recorte nativo, permisos LAN y reproducción física requieren esa comprobación manual.

Resultado de esta entrega: 4 pruebas automatizadas aprobadas, TypeScript sin errores, bundle iOS exportado y Expo Doctor 21/21. Para repetir la prueba integrada con motores reales: desde `backend`, ejecuta `PYTHONPATH=. .venv/bin/python tests/smoke_local.py`. Usa una biblioteca temporal aislada y no modifica tus libros.

La prueba integrada de tres páginas sintéticas también pasó: OCR real, bloqueo previo a aprobación, generación de WAV no vacío, descarga por HTTP y recuperación de las tres páginas tras reinicio. Lint pasó sin errores. Python muestra una advertencia de deprecación del adaptador de pruebas httpx/Starlette; no impide las pruebas ni afecta el servidor. npm informó avisos moderados en dependencias transitivas de la plantilla; no se aplicó `audit fix --force` para evitar romper la compatibilidad de Expo.

## Importar un PDF

Dentro de un libro, pulsa **Importar PDF desde Archivos** y elige el documento. Se agrega al final del libro; puedes combinar PDF y fotos y reordenar sus páginas. No hace falta convertirlo a imágenes previamente.

- El Mac conserva el PDF original en `backend/data/pdfs/` y crea una vista previa por página.
- Extrae directamente el texto digital. Si una página no tiene texto extraíble, la renderiza y aplica Tesseract en español automáticamente.
- Las páginas muestran **Procesando**, **Texto listo** o **Error** individualmente. Revisa y aprueba su texto antes de generar audio con los controles existentes. Puedes repetir OCR en una página con una capa de texto defectuosa.
- Reenviar el mismo archivo al mismo libro recupera la importación existente sin duplicar páginas (identificación por contenido). Si falla la conexión durante el envío, selecciona de nuevo el mismo PDF; si falla una página, reintenta su OCR.
- Límites iniciales: 50 MB, 300 páginas, sin contraseña. Una página del PDF corresponde a una página de AudioLibro; los pliegos de dos páginas dentro de un PDF no se dividen automáticamente. PDFs con columnas o una capa de texto parcial pueden necesitar correcciones; la presencia de algún texto digital evita el OCR automático, pero se puede repetir manualmente.
- Procesamiento local con PyMuPDF (AGPL), sin servicios de pago; ten presente su licencia si posteriormente distribuyes el backend como producto.

Después de actualizar, reinicia ambos procesos. Las dependencias nuevas se instalan con:

```bash
cd /Users/juansebastianossa_1/Desktop/AudioLibro
backend/.venv/bin/pip install -r backend/requirements.lock.txt
cd app
npm ci
```

Prueba sugerida: importa un PDF de tres páginas, revisa el orden y corrige una frase, aprueba el texto y genera audio. Importa también un PDF escaneado para comprobar el OCR. Vuelve a seleccionar el primer archivo: no debe duplicarse. Las pruebas automatizadas adicionales cubren PDF mixto, original persistente, vistas previas, aprobación, duplicados, contraseña, archivo inválido y reintento de una sola página.


## Llevar el audiolibro en el iPhone (M4A)

1. Genera el audio de **todas** las páginas del libro, tras aprobar sus textos.
2. Dentro del libro, pulsa **1. Preparar archivo del libro completo**. El Mac une los fragmentos en orden y codifica un M4A con `afconvert`, incluido en macOS; no requiere instalar FFmpeg ni volver a generar la voz.
3. Espera a que aparezca **2. Descargar al iPhone** y púlsalo. Mantén la app abierta hasta ver **Descargado**. La descarga muestra porcentaje y permite cancelar; si falla, vuelve a intentarlo.
4. Pulsa **Guardar en Archivos / compartir M4A** y elige **Guardar en Archivos → En mi iPhone**. Abre esa copia desde Archivos o un reproductor compatible, incluso con el Mac apagado y sin Wi-Fi. Evita guardar solamente en iCloud si quieres asegurar disponibilidad sin internet.
5. Dentro de AudioLibro también puedes abrir **Descargas · escuchar sin conexión** desde la parte superior: la lista y los archivos se guardan localmente, sin consultar al backend. Permite pausa, ±15 segundos, marcador y eliminación de la copia local.

**Expo Go sigue siendo un entorno de desarrollo:** puede necesitar Metro para abrir el proyecto de nuevo. Para una escucha independiente de Metro, usa el M4A guardado en Archivos. La reproducción local dentro de AudioLibro funciona mientras el proyecto esté cargado; una app instalada autónoma sería el siguiente paso para garantizar su arranque sin Mac. No se ha publicado ni instalado una compilación independiente. El comportamiento con pantalla bloqueada depende del reproductor elegido; no se promete aún reproducción en segundo plano dentro de Expo Go.

Los archivos M4A permanecen en `backend/data/exports/`. Cada exportación representa una versión del libro: cambiar el texto/audio o el orden crea otra versión; una descarga anterior no se actualiza automáticamente. La preparación exige que no falte ninguna página. Un reinicio durante la conversión marca el trabajo como interrumpido y permite reintentarlo. Se conserva el audio anterior y no hay limpieza automática de versiones antiguas. Se exporta un archivo por libro, sin índice de capítulos integrado.

Los archivos locales están en el directorio de documentos de la app, no en caché. Desinstalar Expo Go/la app puede borrarlos: la copia guardada por ti en Archivos es independiente. Eliminar una descarga no borra el audio del Mac ni lo que exportaste a Archivos.

### Prueba sin conexión

Descarga un libro corto, guarda una copia en **En mi iPhone**, apaga el backend y activa modo avión. Comprueba reproducción desde Archivos; con AudioLibro ya cargado, abre Descargas y prueba reproducir/pausar, ±15 segundos y retomar el marcador. Cancela una descarga para confirmar que no aparece como completada; reconecta y repítela. Las pruebas automatizadas del backend verifican orden, rechazo de libros incompletos, reutilización, cambios de versión, reintentos y conversión M4A real. El selector de compartir y la reproducción física del iPhone requieren comprobación en el dispositivo.

Verificación de la descarga/exportación: **9 pruebas del backend aprobadas**, incluyendo codificación y decodificación M4A con las herramientas reales de macOS. TypeScript, lint y exportación del bundle iOS aprobados. La prueba de códecs debe ejecutarse desde Terminal normal, con acceso a los servicios de audio de macOS; dentro de un sandbox pueden aparecer como no disponibles. Sigue pendiente la prueba física de descarga, compartir y reproducción en modo avión en el iPhone. Al restaurar dependencias, npm reportó 26 avisos de seguridad transitivos (11 moderados y 15 altos); no se aplicaron cambios mayores automáticos a la versión de Expo.

## Comparar Paulina y Kokoro (web local)

La prueba de voces es opcional y no cambia la narración de los libros. Consulta [VOCES.md](VOCES.md) para instalación, arquitectura, límites y verificación. Con el entorno preparado, ejecuta `./iniciar-voces.command` y abre http://127.0.0.1:8001.

## Biblioteca offline en iPhone

La nueva biblioteca descarga M4A y manifiestos a Documents y conserva el progreso sin el Mac. Instalación, arquitectura, sincronización y pruebas: [IPHONE-OFFLINE.md](IPHONE-OFFLINE.md). Para abrir la app sin Metro se necesita un build iOS Release, no depender de Expo Go.
