"""Verificação de saúde do contêiner: GET /saude/ com um Host aceito pelo ALLOWED_HOSTS."""

import os
import sys
import urllib.request

host = (os.environ.get("ALLOWED_HOSTS", "localhost").split(",")[0] or "localhost").strip()
pedido = urllib.request.Request(
    "http://127.0.0.1:8000/saude/",
    headers={"Host": host, "X-Forwarded-Proto": "https"},
)
try:
    with urllib.request.urlopen(pedido, timeout=4) as resposta:
        sys.exit(0 if resposta.status == 200 else 1)
except Exception:
    sys.exit(1)
