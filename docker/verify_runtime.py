"""Read-only container checks plus removable probes in persistent directories."""
import hashlib
import json
import os
from pathlib import Path
import tempfile


def main():
    if os.getuid() == 0:
        raise SystemExit('Expected a non-root runtime user')
    app = Path('/app')
    assert not (app / '.env').exists(), 'Secrets must be injected, not baked into the image'
    assert not (app / '.git').exists()
    expected = app / '.docker/frontend/app.py'
    assert (app / 'app.py').read_bytes() == expected.read_bytes(), 'Frontend differs from checkout export'
    assert os.environ['TUTORLY_DB'] == os.environ['TUTORLY_DB_PATH'] == '/var/lib/tutorly/tutorly.db'
    for directory in ['/var/lib/tutorly', '/app/data/prepared_subjects',
                      '/app/data/curricula', '/app/data/rag_stores', os.environ['HF_HOME'],
                      os.environ['LLAMA_INDEX_CACHE_DIR'], os.environ['TIKTOKEN_CACHE_DIR']]:
        Path(directory).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=directory) as probe:
            probe.write(b'volume-write-check'); probe.flush(); os.fsync(probe.fileno())
    # Native library imports must succeed inside Linux, independent of host wheels.
    import faiss
    import torch
    import streamlit
    print(json.dumps({'status': 'passed', 'uid': os.getuid(), 'torch': torch.__version__,
                      'faiss': faiss.__version__, 'streamlit': streamlit.__version__,
                      'frontend_sha256': hashlib.sha256(expected.read_bytes()).hexdigest(),
                      'shared_writable_storage': True, 'no_baked_credentials': True}))


if __name__ == '__main__':
    main()
