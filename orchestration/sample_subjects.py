"""Install versioned demo courses without downloading or preparing sources."""
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from agents.curriculum_batches import atomic_json


@contextmanager
def _installation_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / '.sample-install.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def install_samples(artifact_dir, curriculum_dir, *, sample_dir=None):
    """Publish bundled samples once; never overwrite an existing subject/job.

    Snapshots and exports are in place before the active pointer is published.
    A shared lock serializes first launches across app processes.
    """
    if sample_dir is None:
        sample_dir = Path(__file__).resolve().parents[1] / 'data/sample_subjects'
    sample_dir = Path(sample_dir)
    if not sample_dir.exists():
        return
    artifact_dir, curriculum_dir = Path(artifact_dir), Path(curriculum_dir)
    with _installation_lock(artifact_dir):
        for sample in sorted(sample_dir.iterdir()):
            if not sample.is_dir() or not (sample / 'active.json').is_file():
                continue
            root = artifact_dir / sample.name
            # Preserve user work, including incomplete preparation of a sample ID.
            if root.exists():
                continue
            pointer = json.loads((sample / 'active.json').read_text())
            with TemporaryDirectory(prefix='.sample-', dir=artifact_dir) as temporary:
                staged = Path(temporary) / sample.name
                shutil.copytree(sample, staged)
                snapshot = staged / 'snapshots' / pointer['artifact_id']
                curriculum = json.loads((snapshot / 'curriculum.json').read_text())
                atomic_json(curriculum_dir / sample.name / f'v{pointer["version"]}.json', curriculum)
                staged.rename(root)
