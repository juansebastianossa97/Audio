"""Bounded batch worker. Each successful clip is committed independently to SQLite."""
import json
import sqlite3
import sys
import time
from pathlib import Path
from .execution import exclusive_model


def run(root, request):
    import soundfile as sf
    from .providers import KokoroProvider, MacProvider, RATE
    from .render import render
    from .text import Passage
    config = request['config']
    provider = (KokoroProvider(Path(config['model_path'])) if config['engine'] == 'kokoro' else MacProvider())
    con = sqlite3.connect(root / 'library.sqlite3', timeout=30)
    try:
        for clip in request['clips']:
            row = con.execute('SELECT status,path FROM audio_clips WHERE id=?', (clip['id'],)).fetchone()
            if row and row[0] == 'ready' and (root / row[1]).exists():
                continue
            started = time.monotonic()
            try:
                data, gain = render(provider, [Passage(clip['text'], clip['pause'])],
                                    config['voice'], config['speed'], trailing_pause=clip['pause'] > 0)
                path = root / clip['path']
                path.parent.mkdir(parents=True, exist_ok=True)
                temp = path.with_suffix('.partial.wav')
                sf.write(temp, data, RATE, subtype='PCM_16')
                temp.replace(path)
                con.execute("UPDATE audio_clips SET status='ready',duration=?,error=NULL,metrics=? WHERE id=?",
                            (len(data)/RATE, json.dumps({'seconds':time.monotonic()-started,'gain':gain}), clip['id']))
            except Exception as exc:
                con.execute("UPDATE audio_clips SET status='error',error=? WHERE id=?", (str(exc)[-1500:],clip['id']))
            con.commit()
    finally:
        con.close()

if __name__ == '__main__':
    root, manifest = Path(sys.argv[1]), Path(sys.argv[2])
    with exclusive_model():
        run(root, json.loads(manifest.read_text()))
