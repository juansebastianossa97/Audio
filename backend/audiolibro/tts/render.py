"""Shared PCM preparation for the voice lab and versioned book fragments."""
def render(provider, pieces, voice, speed, trailing_pause=False):
    import numpy as np
    from .providers import RATE
    samples = []
    for index, piece in enumerate(pieces):
        for audio in provider.speak(piece.text, voice, speed):
            if not len(audio) or not np.isfinite(audio).all():
                raise ValueError('El motor devolvió audio vacío o inválido.')
            audio = audio.copy()
            n = min(120, len(audio) // 2)
            audio[:n] *= np.linspace(0, 1, n)
            audio[-n:] *= np.linspace(1, 0, n)
            samples.append(audio)
        if index < len(pieces) - 1 or trailing_pause:
            samples.append(np.zeros(round(piece.pause * RATE), dtype=np.float32))
    audio = np.concatenate(samples)
    peak = float(np.max(np.abs(audio)))
    if peak < .00001:
        raise ValueError('El motor generó silencio.')
    rms = float(np.sqrt(np.mean(audio**2)))
    gain = min(2.0, .89 / peak, .1 / max(rms, 1e-8))
    return audio * gain, gain
