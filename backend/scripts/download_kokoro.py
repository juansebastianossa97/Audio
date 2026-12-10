"""Only the pinned model and three Spanish voices. Run once with internet."""
import json
import os
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
os.environ['HF_HOME'] = str(ROOT / 'models' / '.hf')
from huggingface_hub import snapshot_download
REPO = 'mlx-community/Kokoro-82M-bf16'
REVISION = 'a71e4d38b236d968966a2002c4c895dbd12b1c3c'
p = Path(snapshot_download(REPO, revision=REVISION, local_dir=ROOT / 'models' / 'kokoro',
                          allow_patterns=['config.json', 'kokoro-v1_0.safetensors',
                          'voices/ef_dora.safetensors', 'voices/em_alex.safetensors',
                          'voices/em_santa.safetensors', 'README.md', 'LICENSE']))
(p / 'revision.json').write_text(json.dumps({'repository': REPO, 'revision': REVISION}))
print(f'Modelo listo en {p}')
