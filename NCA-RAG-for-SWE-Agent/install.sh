# Sourced by SWE-agent inside the container: never `exit`, never `set -e`.
TOOL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
RAG_PYTHON="/root/python3.11/bin/python3"
if [[ ! -x "$RAG_PYTHON" ]]; then
  RAG_PYTHON="python3"
fi
"$RAG_PYTHON" -m pip install --quiet -r "$TOOL_DIR/requirements.txt" || "$RAG_PYTHON" -m pip install --quiet --break-system-packages -r "$TOOL_DIR/requirements.txt"
if "$RAG_PYTHON" "$TOOL_DIR/src/combo.py" --needs-dense; then
  # SWE-ReX's /root/python3.11 is compiled without _ctypes, so fastembed (onnxruntime) cannot load
  # there. Dense combos get their own uv-managed Python 3.11 in /root/rag-venv; bin/rag_tool prefers it.
  "$RAG_PYTHON" -m pip install --quiet uv || "$RAG_PYTHON" -m pip install --quiet --break-system-packages uv
  UV_PYTHON_INSTALL_DIR=/root/rag-python UV_CACHE_DIR=/tmp/rag-uv-cache "$RAG_PYTHON" -m uv python install --quiet 3.11
  RAG_DENSE_BASE="$(ls -d /root/rag-python/cpython-3.11*/bin/python3.11 2>/dev/null | head -n 1)"
  if [[ -n "$RAG_DENSE_BASE" ]] \
    && UV_CACHE_DIR=/tmp/rag-uv-cache "$RAG_PYTHON" -m uv venv --quiet --python "$RAG_DENSE_BASE" /root/rag-venv \
    && UV_CACHE_DIR=/tmp/rag-uv-cache "$RAG_PYTHON" -m uv pip install --quiet --python /root/rag-venv/bin/python \
         -r "$TOOL_DIR/requirements.txt" -r "$TOOL_DIR/requirements-dense.txt"; then
    RAG_PYTHON="/root/rag-venv/bin/python"
  else
    echo "rag_tool dense env setup FAILED"
  fi
fi
"$RAG_PYTHON" "$TOOL_DIR/src/prewarm.py" || echo "rag_tool prewarm FAILED"
