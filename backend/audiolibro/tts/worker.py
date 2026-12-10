"""One model per subprocess; exiting releases all Metal/Python allocations."""
import json
import os
from pathlib import Path
import resource
import sys
import time


def run(folder: Path):
    import numpy as np
    import soundfile as sf
    from .providers import MacProvider, KokoroProvider, RATE
    from .text import passages
    from ..export import combine
    started = time.monotonic()
    request = json.loads((folder / 'request.json').read_text())
    provider = (KokoroProvider(Path(request['model_path'])) if request['engine'] == 'kokoro'
                else MacProvider())
    pieces = passages(request['text'])
    from .render import render
    audio, gain = render(provider, pieces, request['voice'], request['speed'])
    wav = folder / 'sample.wav'
    sf.write(wav, audio, RATE, subtype='PCM_16')
    # combine uses destination.with_suffix('.wav') as scratch: never pass sample.m4a.
    combine([wav], folder / 'audio.m4a')
    metrics = {'generation_seconds': round(time.monotonic() - started, 2),
               'duration_seconds': round(len(audio) / RATE, 2),
               'peak_rss_mb': round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024**2, 1),
               'sample_rate': RATE, 'segments': len(pieces), 'normalization_gain': round(gain, 3)}
    if request['engine'] == 'kokoro':
        import mlx.core as mx
        metrics['metal_peak_mb'] = round(mx.get_peak_memory() / 1024**2, 1)
    (folder / 'metrics.json').write_text(json.dumps(metrics))

if __name__ == '__main__':
    from .execution import exclusive_model
    with exclusive_model():
        run(Path(sys.argv[1]))
