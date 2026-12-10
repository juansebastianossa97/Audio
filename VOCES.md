> Actualización: Kokoro ya está integrado en los libros y la escucha tiene progreso persistente. El lanzador inicia un único servidor completo; biblioteca en `/web/`, laboratorio en `/voices/`. Consulta [NARRACION-Y-PROGRESO.md](NARRACION-Y-PROGRESO.md). Las secciones siguientes documentan la primera etapa del laboratorio y la instalación del modelo.

# Laboratorio local de voces

Trabajado exclusivamente en `~/Developer/AudioLibro`. Esta copia tiene el backend original y la app móvil; no contiene la web completa ni capítulos/rangos que existen en la otra copia de Escritorio. No se ha trasladado su biblioteca. La nueva página es un laboratorio independiente, también accesible en `/voices/` al ejecutar el backend de esta carpeta. No cambia el motor de los libros.

## Abrir ahora

```sh
cd ~/Developer/AudioLibro
./iniciar-voces.command
```

Abre http://127.0.0.1:8001. Se usa el puerto 8001 para no interferir con AudioLibro de Escritorio, que puede estar en 8000. Cierra con Control+C. No ejecutes dos laboratorios simultáneamente con la misma carpeta de muestras.

1. El ejemplo dura unos 24 segundos (aproximadamente 30). Puedes pegar hasta 1600 caracteres.
2. Selecciona Kokoro y Dora, Alex o Santa. Ajusta la velocidad entre 0,85× y 1,15×.
3. Pulsa **Comparar con Paulina** para generar exactamente el mismo texto con ambas voces. Se encolan, nunca cargan dos modelos a la vez.
4. Escucha usando los controles del navegador. Al reproducir una muestra, se pausa cualquier otra.
5. Descarga M4A para escuchar en el iPhone; WAV permite conservar PCM sin compresión. Recargar la página recupera las últimas 30 muestras; los archivos anteriores permanecen guardados.
6. La misma combinación de texto, voz, velocidad, revisión de modelo y versión del procesamiento reutiliza los archivos. Un error se puede reintentar sin afectar las otras muestras.

El botón **Generar esta voz** produce solo la voz seleccionada. Si está seleccionado macOS, **Comparar** utiliza la última voz Kokoro elegida (Dora inicialmente). El laboratorio no necesita aprobación de páginas porque trabaja con un texto introducido expresamente para probar; los libros conservan su requisito de aprobación.

## Instalación reproducible en otro Mac Apple Silicon

Requiere Python 3.12 y macOS con Metal. Esta integración usa MLX, no funciona sin adaptación en Intel, Windows o Linux.

```sh
cd ~/Developer/AudioLibro
python3.12 -m venv backend/.venv-kokoro
backend/.venv-kokoro/bin/python -m pip install -r backend/requirements-kokoro.lock.txt
backend/.venv-kokoro/bin/python backend/scripts/download_kokoro.py
./iniciar-voces.command
```

`requirements-kokoro.txt` contiene las dependencias directas; el lock fija las versiones efectivamente probadas. El entorno original `backend/.venv` y sus requisitos no se modifican. `misaki` utiliza `espeakng-loader`, que incluye la biblioteca eSpeak NG: no hace falta instalar Homebrew/eSpeak globalmente. Se necesita internet durante la instalación y descarga inicial. Durante la narración se fuerza `HF_HUB_OFFLINE=1` y `TRANSFORMERS_OFFLINE=1`; si falta un archivo, falla explícitamente en vez de descargarlo en segundo plano.

Paulina mejorada debe descargarse desde Ajustes del Sistema → Accesibilidad → Lectura y voz. Se utiliza explícitamente `say -v 'Paulina (Enhanced)'`, sin sustituirla silenciosamente por Paulina básica ni por la voz general del sistema. Para comprobarla:

```sh
say -v '?' | grep Paulina
```

Para usar el backend completo de esta copia con el laboratorio integrado:

```sh
cd ~/Developer/AudioLibro/backend
.venv-kokoro/bin/python -m uvicorn audiolibro.main:app --host 127.0.0.1 --port 8001
```

Abre http://127.0.0.1:8001/voices/. Usa este comando **o** el lanzador independiente; no ambos. El lanzador independiente no abre ni modifica la base de datos de libros.

## Decisiones y límites reales

- Motor oficial: [hexgrad/Kokoro](https://github.com/hexgrad/kokoro). La implementación Python original usa PyTorch. Se eligió [MLX Audio](https://github.com/Blaizzy/mlx-audio/blob/main/docs/models/tts/kokoro.md) para ejecución nativa con Metal en Apple Silicon, validada en este Mac; no fue necesario recurrir a ONNX/CPU ni instalar PyTorch para narrar.
- Modelo: `mlx-community/Kokoro-82M-bf16`, revisión fijada `a71e4d38b236d968966a2002c4c895dbd12b1c3c`. Se conserva el nombre publicado; el espacio indicado es el tamaño real de los archivos, no una estimación basada en el nombre.
- [Voces españolas documentadas](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md): `ef_dora` (femenina), `em_alex` y `em_santa` (masculinas). Se usan con idioma `e` y fonemización española `es`. No se ofrecen voces inglesas como si fueran españolas.
- Texto: Unicode y espacios limpios, unión de palabras partidas por guion al final de línea, expansión conservadora de Sr./Sra./Dr./Dra./Ud. No se reescriben frases. Revisa abreviaturas, cifras complejas, nombres propios, otros idiomas y errores de OCR: no hay un corrector semántico ni garantía de pronunciación perfecta.
- Segmentos por oración (máximo 240 caracteres), con verificación adicional de **450 fonemas** para impedir el truncamiento de Kokoro. Pausas añadidas: 60 ms entre fragmentos, 250 ms entre párrafos y 420 ms tras títulos. Títulos: bloques aislados de hasta 65 caracteres sin puntuación final; es una heurística. Un salto simple se une como línea de PDF; usa una línea vacía para separar párrafos.
- Normalización RMS de la muestra completa, subida máxima de 6 dB, pico limitado a −1 dBFS; pequeños fundidos de 5 ms evitan clics sin solapar palabras. No es masterización profesional de sonoridad LUFS. La velocidad se pide al motor, sin estirar el audio después.
- Un único trabajador y un modelo por subproceso. Al terminar se libera el proceso y su memoria Metal. Esto añade una carga inicial por muestra, pero evita retener memoria cuando no se usa. Caché MLX limitada a 128 MiB y asignación MLX a 3 GiB; esto no limita por sí solo toda la memoria de Python/macOS.
- `peak_rss_mb` mide el pico del proceso trabajador, **no** el total del sistema ni los procesos hijos de macOS. `metal_peak_mb` mide asignaciones MLX. Memoria unificada: no sumes ambas cifras como si fueran regiones independientes. Tiempo total incluye arranque del subproceso y exportación AAC.
- Modelo y muestras no entran en Git. La caché impide duplicados idénticos, pero pruebas diferentes ocupan espacio; no se eliminan automáticamente archivos del usuario.
- La naturalidad final se decide escuchando. Es posible que haya acento, prosodia desigual, nombres o números mal pronunciados. Estas pruebas cortas no validan todavía narraciones de libros completos.
- El laboratorio guarda motor/voz/revisión/velocidad/texto y métricas por muestra. No ofrece mezcla de motores en una exportación. Los libros y sus audios antiguos mantienen su comportamiento original. Una futura integración con libros tendrá que versionar los fragmentos y exportaciones por voz; **aún no se cambia el motor de libros**.

## Archivos y datos

| Ruta relativa a esta carpeta | Responsabilidad |
| --- | --- |
| `backend/audiolibro/voice_lab.py` | API, cola serial, estados persistentes, caché, exclusión entre instancias y descarga |
| `backend/audiolibro/tts/providers.py` | Interfaz de proveedor, macOS y Kokoro MLX |
| `backend/audiolibro/tts/text.py` | Preparación conservadora y segmentación |
| `backend/audiolibro/tts/worker.py` | Subproceso, pausas, normalización, WAV/M4A y métricas |
| `backend/audiolibro/voice_web/` | Página HTML/CSS/JS sin compilación ni servicios externos |
| `backend/audiolibro/main.py` | Solo añade el montaje `/voices`; lógica de libros conservada |
| `backend/scripts/download_kokoro.py` | Descarga fijada y limitada al modelo y tres voces españolas |
| `backend/models/kokoro/` | Pesos, configuración y voces locales (ignorados por Git) |
| `backend/voice-data/<hash>/` | Texto/ajustes, metadatos, progreso, registro, WAV y M4A duraderos |
| `iniciar-voces.command` | Inicio independiente en localhost:8001 |

## Verificaciones

```sh
cd ~/Developer/AudioLibro/backend
.venv-kokoro/bin/python -m pytest -q
.venv-kokoro/bin/python -m pip check
```

Las pruebas cubren aprobación, PDF, orden, caché y errores del backend original, exportación AAC real y decodificación con `afconvert`; además validación de voz/velocidad, conservación del texto, separación de caché por voz/velocidad/texto, archivos perdidos, reintento y recuperación de muestras interrumpidas. No son pruebas de calidad perceptiva.

### Mediciones reales en este Mac

Mismo texto de 361 caracteres, 7 segmentos, velocidad 1,00×, sin red durante síntesis:

| Voz | Audio | Tiempo total | Pico proceso | Pico MLX/Metal |
| --- | ---: | ---: | ---: | ---: |
| Paulina mejorada | 24,53 s | 5,96 s | 38,2 MiB | — |
| Dora (primera ejecución) | 23,61 s | 6,08 s | 443,0 MiB | 1347,7 MiB |
| Alex | 24,16 s | 2,49 s | 447,5 MiB | 1366,7 MiB |
| Santa | 24,21 s | 2,34 s | 443,9 MiB | 1392,2 MiB |

Una segunda muestra de Dora a 0,95× tardó 2,50 s. La primera ejecución incluye calentamiento del entorno; los tiempos no son promesas para cualquier texto. Modelo más las tres voces: **313,46 MiB** (328,69 MB decimales), aparte del entorno Python. Se comprobó la decodificación AAC de las seis muestras reales y su duración frente al WAV. En el navegador se generó una comparación nueva y se verificó reproducción y pausa mutua. **15 pruebas pasaron** tanto en el entorno nuevo como en el entorno original; PyMuPDF emite avisos de deprecación SWIG sin fallos; el entorno original también avisa de la futura migración de TestClient a httpx2.
