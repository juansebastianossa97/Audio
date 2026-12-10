# AudioLibro: biblioteca offline en iPhone

Proyecto: `~/Developer/AudioLibro`. No se hizo push.

## Flujo

1. En la web del Mac importas PDF o fotografías, revisas/apruebas el texto y generas la narración. Se conserva Dora a 1.05x.
2. En el iPhone abres Ajustes e introduces `http://IP_DEL_MAC:8001`.
3. En Biblioteca → En tu Mac descargas la narración activa. El Mac prepara/reutiliza un M4A y entrega un manifiesto con duración y marcas reales de páginas/fragmentos/capítulos.
4. El iPhone descarga a un archivo parcial, verifica tamaño y MD5, y mueve el archivo completo a Documents. No reproduce una URL del Mac.
5. Escuchas desde la biblioteca local: pausa, ±15 segundos, barra de posición y capítulos cuando existen. Al mover la barra, pulsa «Ir a…» para confirmar el salto.
6. Se guarda el segundo con decimales cada cinco segundos, al pausar, cambiar de libro o salir del reproductor. Al abrir nuevamente la app, pulsa Escuchar para continuar. Una terminación abrupta puede perder hasta el intervalo desde el último guardado; no se promete escritura después de que iOS mate el proceso.
7. Al reconectar, el progreso pendiente se sincroniza por revisión de la narración. Un retroceso voluntario es válido. Si Mac e iPhone cambiaron desde la misma revisión, la biblioteca permite elegir Usar iPhone o Usar Mac, conservando ambas posiciones en el registro de conflictos.
8. Eliminar descarga borra solamente el M4A local. Conserva progreso y manifiesto, y no envía ninguna eliminación al Mac.

Las herramientas móviles anteriores siguen en Ajustes → Abrir herramientas anteriores. Sus descargas no se borran ni se les inventan marcas de página. Para el nuevo reproductor, vuelve a descargar una narración desde la nueva biblioteca.

## Arrancar el Mac

```bash
cd ~/Developer/AudioLibro
./iniciar-audiolibro.command
```

Abre `http://127.0.0.1:8001/web/` para generar libros y `/voices/` para el laboratorio. El lanzador ahora escucha en `0.0.0.0:8001`, para aceptar conexiones en tu Wi-Fi. No es un servicio con autenticación y no debes exponerlo a internet.

Para averiguar la IP Wi-Fi:

```bash
ipconfig getifaddr en0
```

Si no devuelve nada, busca la dirección IP en Ajustes del Sistema → Wi-Fi → Detalles → TCP/IP. En el iPhone usa esa dirección, no `localhost`. Autoriza la conexión de red local de AudioLibro y, si macOS lo solicita, las conexiones entrantes de Python.

## Ejecutar iOS

```bash
cd ~/Developer/AudioLibro/app
npm ci
npx expo start
```

Expo Go sirve para iteración de interfaz si es compatible con SDK 57, pero **no es la entrega para salir de casa y abrir la app sin el Mac**. Para eso instala un build con JavaScript incluido y la configuración nativa de audio:

```bash
cd ~/Developer/AudioLibro/app
npx expo run:ios --configuration Release --device
```

Conecta el iPhone por cable, activa Modo de desarrollador y selecciona el dispositivo. Xcode necesita un equipo de firma configurado para instalar en un iPhone físico. No requiere publicación en App Store; la duración del aprovisionamiento depende de la cuenta de firma usada. El simulador puede compilarse sin firma de dispositivo.

La configuración `expo-audio` activa reproducción en segundo plano y desactiva grabación. El reproductor vive por encima de las pantallas y usa controles de pantalla bloqueada. Desinstalar la app sí elimina sus datos internos: cerrar/reiniciar no equivale a desinstalar.

## Archivos y datos

- `backend/audiolibro/offline.py`: identidad estable del Mac, manifiestos, checksums, revisiones, recibos idempotentes y resolución explícita de conflictos.
- `backend/audiolibro/main.py`: registra migración y rutas offline; mantiene las rutas anteriores.
- `app/src/offline/model.ts`: validación del manifiesto, conversión segundo → página/capítulo y combinación segura de respuestas.
- `app/src/offline/storage.ts`: metadatos AsyncStorage, archivos Documents y cola de guardado.
- `app/src/offline/network.ts`: preparación/descarga/verificación, reintentos y sincronización.
- `app/src/offline/player.tsx`: reproductor raíz `expo-audio`, archivo local, restauración y guardado.
- `app/src/offline/screens.tsx`: biblioteca, filtros, ajustes y controles de reproducción.
- `app/src/app/`: rutas Expo Router; `tools.tsx` mantiene la interfaz anterior.

En el Mac, `backend/data/library.sqlite3` conserva libros y progreso; `exports/` contiene M4A y manifiestos JSON. Las tablas nuevas son aditivas: `offline_identity`, `progress_revisions`, `sync_receipts`, `sync_conflicts`, `package_checksums`. Los cambios de la web también incrementan la revisión mediante triggers. No se comparan relojes de los dispositivos ni se elige automáticamente el segundo más avanzado.

En el iPhone, los M4A y JSON viven bajo Documents/audiolibro-offline. AsyncStorage conserva identificadores, nombres relativos de archivo, estado, tamaño, checksum y progreso. No se guardan rutas absolutas que puedan cambiar al actualizar el contenedor iOS. Los reintentos usan identificadores de operación persistidos para no aplicar dos veces un cambio cuya respuesta se perdió.

## Verificación

Resultados automatizados: 26 pruebas Python, 3 pruebas del reproductor web y 6 pruebas del modelo/almacenamiento/descarga móvil aprobadas. TypeScript y lint sin errores.

Pruebas ejecutables:

```bash
cd ~/Developer/AudioLibro/backend
.venv/bin/python -m pytest -q
node --test tests/test_player.mjs
cd ../app
node tests-offline.cjs
npx tsc --noEmit
npx expo lint
```

Se verificó una descarga HTTP real de 470222 bytes, 58.31 segundos, tres páginas y 16 fragmentos; evidencia en `backend/data/verification/offline-download.m4a` y `offline-manifest.json`. Los tests de almacenamiento usan adaptadores simulados: comprueban lógica de persistencia y borrado, no sustituyen la prueba física de iOS.

`expo install --check` señaló parches disponibles de Expo 57 y varios módulos. Se añadió únicamente `expo-build-properties`, necesario para activar `ios.enableSceneSupport`: el arranque de la plantilla anterior fallaba con iOS 27/Xcode 27. Se usa la opción oficial para SDK 57, sin modificar a mano archivos nativos generados. La compilación nativa verifica la combinación instalada; una actualización conjunta de parches puede hacerse como tarea separada si hace falta.

### Prueba física pendiente

1. Instala Release, conecta el Mac y descarga el libro de tres páginas; espera «Escuchar».
2. Reproduce, avanza hasta otra página y pausa en un segundo reconocible. Cierra completamente y abre; comprueba que continúa ahí.
3. Activa modo avión con Wi-Fi apagado. Abre nuevamente y reproduce; usa ±15 segundos, barra y capítulos si los hay.
4. Reinicia el iPhone en modo avión; abre la app y confirma descarga y progreso.
5. Bloquea la pantalla, espera al menos un minuto y comprueba audio y controles. Desbloquea y revisa el segundo guardado.
6. Vuelve al Wi-Fi y pulsa Sincronizar; comprueba el progreso en la web. Para probar conflicto, avanza también en la web antes de reconectar y verifica que se ofrecen ambas posiciones.
7. Elimina la descarga en el iPhone y comprueba que el libro/M4A del Mac permanece. Vuelve a descargar y verifica el progreso conservado.

Estos pasos requieren el iPhone físico; no deben darse por aprobados solo porque pasan TypeScript, pytest o un simulador.

### Compatibilidad de iOS 27

El primer build compiló, pero UIKit detuvo su arranque porque faltaba el ciclo de escenas. Se activó `ios.enableSceneSupport` con `expo-build-properties`, siguiendo la [guía oficial de Expo para SDK 57](https://github.com/expo/fyi/blob/main/ios-scene-lifecycle.md#staying-on-sdk-57-with-xcode-27). También se declaró `scheme: audiolibro`, requerido por Expo Router en el build instalado. Tras cambiar configuración nativa, ejecuta `npx expo prebuild --platform ios --no-clean` antes de compilar.

La auditoría npm también informó 22 avisos en el árbol existente, incluidos dependencias de herramientas y Expo Router. No se aplicó `npm audit fix --force`: la corrección propuesta para Router requiere un cambio mayor a SDK 58. Es un pendiente de mantenimiento separado; no se expone Metro a internet.

### Resultado del build local

Build Release iOS compilado correctamente con Xcode 27.2. Instalado y arrancado por `simctl` en iPhone 18 Pro / iOS 27.0. El proceso permaneció activo, sin excepciones JavaScript en el registro de arranque, e inicializó Documents/audiolibro-offline. Se corrigieron dos fallos reales de arranque: ciclo de escenas y esquema de navegación. La ventana del simulador no fue accesible mediante la herramienta de interacción de este entorno, por lo que no se certifica el recorrido visual ni la reproducción nativa completa. La descarga HTTP real y los tests de lógica no sustituyen la lista de pruebas físicas anterior.
