#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

python_bin=${ODA_DOLULUK_PYTHON:-python3.12}
venv=${ODA_DOLULUK_VENV:-.venv}
torch_index=${ODA_DOLULUK_TORCH_INDEX:-https://download.pytorch.org/whl/cpu}

if [[ ! -x "$venv/bin/python" ]]; then
  "$python_bin" -m venv "$venv"
fi

manifest=$(sha256sum server/requirements.txt server/requirements-torch.txt)
manifest+=$'\n'"$torch_index"
stamp="$venv/.oda-doluluk-dependencies"
if [[ ! -f "$stamp" || "$(cat "$stamp")" != "$manifest" ]]; then
  "$venv/bin/python" -m pip install --index-url "$torch_index" -r server/requirements-torch.txt
  "$venv/bin/python" -m pip install -r server/requirements.txt
  printf '%s\n' "$manifest" > "$stamp"
fi

exec "$venv/bin/python" -m server.app "$@"
