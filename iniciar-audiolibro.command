#!/bin/zsh
set -e
cd "$(dirname "$0")/backend"
if [[ ! -x .venv-kokoro/bin/python ]]; then
  echo 'Primero sigue la instalación de VOCES.md.'
  exit 1
fi
printf 'Abre http://127.0.0.1:8001 en tu navegador. Ctrl+C para detener.\n'
exec .venv-kokoro/bin/python -m uvicorn audiolibro.main:app --host 0.0.0.0 --port 8001
