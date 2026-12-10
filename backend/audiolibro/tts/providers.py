"""Streaming provider boundary, deliberately separate from book engine selection."""
from pathlib import Path
from typing import Protocol
import subprocess
import tempfile

VOICES = {'ef_dora': 'Dora · español', 'em_alex': 'Alex · español', 'em_santa': 'Santa · español'}
PAULINA = 'Paulina (Enhanced)'
RATE = 24000

class Provider(Protocol):
    def speak(self, text: str, voice: str, speed: float): ...

class MacProvider:
    def speak(self, text, voice, speed):
        import soundfile as sf
        with tempfile.TemporaryDirectory(prefix='paulina-') as folder:
            path = Path(folder) / 'speech.wav'
            subprocess.run(['say', '-v', voice, '-r', str(round(170 * speed)), '-o', str(path),
                            '--file-format=WAVE', '--data-format=LEI16@24000'],
                           input=text, text=True, check=True, capture_output=True, timeout=180)
            data, rate = sf.read(path, dtype='float32')
            if rate != RATE:
                raise ValueError('La voz de macOS devolvió una frecuencia inesperada.')
            yield data

class KokoroProvider:
    def __init__(self, model_path: Path):
        import mlx.core as mx
        from mlx_audio.tts.utils import load_model
        if not mx.metal.is_available():
            raise RuntimeError('Kokoro MLX necesita un Mac Apple Silicon con Metal disponible.')
        mx.set_memory_limit(3 * 1024**3)
        mx.set_cache_limit(128 * 1024**2)
        self.model = load_model(str(model_path))
        self.pipeline = self.model._get_pipeline('e')

    def bounded(self, text):
        # Check actual phonemes, not just characters: numbers can expand substantially.
        phonemes, _ = self.pipeline.g2p(text)
        if not phonemes:
            raise ValueError('El fragmento no contiene texto pronunciable.')
        if len(phonemes) <= 450:
            yield text
            return
        words = text.split()
        if len(words) < 2:
            raise ValueError('Un término produce demasiados fonemas. Escríbelo con palabras.')
        mid = len(words) // 2
        yield from self.bounded(' '.join(words[:mid]))
        yield from self.bounded(' '.join(words[mid:]))

    def speak(self, text, voice, speed):
        import numpy as np
        for fragment in self.bounded(text):
            results = self.model.generate(text=fragment, voice=voice, speed=speed, lang_code='e')
            for result in results:
                if result.sample_rate != RATE:
                    raise ValueError('Frecuencia de Kokoro inesperada.')
                yield np.asarray(result.audio, dtype=np.float32).reshape(-1)
