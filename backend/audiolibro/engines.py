"""Local engines. Replace SpeechEngine to add another voice provider."""
import os
import re
import subprocess
from pathlib import Path
from typing import Protocol
from PIL import Image, ImageOps, ImageFilter
import pytesseract


def recognize(path: Path) -> str:
    with Image.open(path) as source:
        image = ImageOps.autocontrast(ImageOps.grayscale(ImageOps.exif_transpose(source)))
        if image.width < 1600:
            image = image.resize((1600, round(image.height * 1600 / image.width)))
        image = image.filter(ImageFilter.SHARPEN)
        text = pytesseract.image_to_string(image, lang='spa', config='--psm 3', timeout=120)
    text = re.sub(r'(\w)-\n(\w)', r'\1\2', text).strip()
    if not text:
        raise ValueError('No se detectó texto. Prueba una foto más clara o escribe el texto manualmente.')
    return text


def chunks(text: str, limit: int = 900) -> list[str]:
    # Word boundaries, preferring sentence endings; no text is discarded.
    words = text.split()
    result, current = [], ''
    for word in words:
        if current and len(current) + len(word) + 1 > limit:
            result.append(current)
            current = ''
        current = f'{current} {word}'.strip()
        if len(current) > limit // 2 and re.search(r'[.!?]$', current):
            result.append(current)
            current = ''
    if current:
        result.append(current)
    return result


class SpeechEngine(Protocol):
    def synthesize(self, text: str, destination: Path) -> None: ...


class MacSpeech:
    def synthesize(self, text: str, destination: Path) -> None:
        voice = os.getenv('AUDIOLIBRO_VOICE', 'Mónica')
        # stdin prevents text from being interpreted as command-line options.
        subprocess.run(['say', '-v', voice, '-r', '170', '-o', str(destination),
                        '--file-format=WAVE', '--data-format=LEI16@22050'],
                       input=text, text=True, capture_output=True, check=True, timeout=180)

        import wave
        with wave.open(str(destination)) as audio:
            if audio.getnframes() == 0:
                raise RuntimeError('macOS generó audio vacío. Ejecuta el backend desde Terminal y comprueba la voz instalada.')
