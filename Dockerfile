# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
    TOKENIZERS_PARALLELISM=false HF_HOME=/home/tutorly/.cache/huggingface \
    TUTORLY_DB=/var/lib/tutorly/tutorly.db TUTORLY_DB_PATH=/var/lib/tutorly/tutorly.db

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 tutorly && useradd --uid 10001 --gid tutorly --create-home tutorly

WORKDIR /app
COPY docker/requirements.txt /tmp/requirements.txt
# Use CPU wheels on both ARM64 and x86 Linux; PyPI torch can pull CUDA libraries.
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.15.0+cpu \
    && pip install --no-cache-dir -r /tmp/requirements.txt \
    && pip check

ENV LLAMA_INDEX_CACHE_DIR=/home/tutorly/.cache/huggingface/llama_index \
    TIKTOKEN_CACHE_DIR=/home/tutorly/.cache/huggingface/tiktoken

COPY --chown=tutorly:tutorly . /app/
# Exported from the current checkout by make frontend.
COPY --chown=tutorly:tutorly .docker/frontend/app.py /app/app.py
COPY --chown=tutorly:tutorly .docker/frontend/config.toml /app/.streamlit/config.toml
RUN mkdir -p /var/lib/tutorly /app/data/prepared_subjects /app/data/curricula \
      /app/data/rag_stores /home/tutorly/.cache/huggingface/llama_index \
      /home/tutorly/.cache/huggingface/tiktoken \
    && chown -R tutorly:tutorly /var/lib/tutorly /app/data /home/tutorly/.cache

USER tutorly
EXPOSE 8501
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=6 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"
CMD ["python", "-m", "streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", "--browser.gatherUsageStats=false"]
