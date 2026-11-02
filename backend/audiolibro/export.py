"""Combine existing speech without synthesizing it again; macOS built-in AAC encoder."""
import subprocess
import wave
from pathlib import Path


def combine(paths: list[Path], destination: Path):
    wav_path = destination.with_suffix('.wav')
    partial = destination.with_suffix('.partial.m4a')
    try:
        with wave.open(str(wav_path), 'wb') as output:
            expected = None
            for path in paths:
                with wave.open(str(path), 'rb') as source:
                    params = (source.getnchannels(), source.getsampwidth(), source.getframerate())
                    if not source.getnframes():
                        raise ValueError('Un fragmento está vacío. Regenera el audio de esa página.')
                    if expected is None:
                        expected = params
                        output.setnchannels(params[0]); output.setsampwidth(params[1]); output.setframerate(params[2])
                    elif params != expected:
                        raise ValueError('Los fragmentos tienen formatos diferentes.')
                    while data := source.readframes(65536):
                        output.writeframesraw(data)
        subprocess.run(['afconvert', str(wav_path), str(partial), '-f', 'm4af', '-d', 'aac ', '-b', '64000'],
                       check=True, capture_output=True, timeout=3600)
        if not partial.exists() or partial.stat().st_size < 100:
            raise ValueError('No se pudo crear el M4A.')
        partial.replace(destination)
    finally:
        wav_path.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
