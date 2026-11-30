"""Browser-triggered preparation in a separate process, fenced by a file lock."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from agents.curriculum_batches import atomic_json


def _stamp(state, **extra):
    return dict(state=state, updated_at=datetime.now(timezone.utc).isoformat(), **extra)


def preparation_status(preparer, subject):
    """Combine durable preparation progress with the launch/process lifecycle."""
    import fcntl
    root = preparer._root(subject)
    root.mkdir(parents=True, exist_ok=True)
    with (root/'browser-job.lock').open('a+b') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            busy = False
        except BlockingIOError:
            busy = True
        info = preparer.status(subject)
        job_path = root/'browser-job.json'
        job = json.loads(job_path.read_text()) if job_path.exists() else {}
        if busy and info['state'] != 'preparing':
            return dict(info, state='queued', error_code=None)
        if not busy and job.get('state') in ('queued', 'running') and info['state'] != 'ready':
            return dict(info, state='failed', error_code='PREPARATION_INTERRUPTED')
        if not busy and job.get('state') == 'failed' and info['state'] not in ('ready', 'failed'):
            return dict(info, state='failed', error_code=job['error_code'])
        return info


def start_preparation(preparer, subject):
    """Start once; a passed descriptor keeps the launch lock held in the child."""
    import fcntl
    root = preparer._root(subject)  # Validates subject against the catalog.
    root.mkdir(parents=True, exist_ok=True)
    with (root/'browser-job.lock').open('a+b') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 'running'
        info = preparer.status(subject)
        if info['state'] == 'preparing':
            return 'running'  # Includes preparation started through the CLI.
        if info['state'] == 'ready':
            return 'ready'
        if not any((os.getenv(key) or '').strip() for key in ('GEMINI_API_KEY', 'OPENROUTER_API_KEY')):
            raise ValueError('Configure a Gemini or OpenRouter API key before preparing a subject.')
        config = dict(curriculum_dir=str(preparer.directory.resolve()), artifact_dir=str(preparer.artifacts.resolve()),
                      batch_chars=preparer.builder.batch_chars, request_bytes=preparer.builder.request_bytes,
                      curriculum_policy=preparer.builder.policy.model_dump())
        job = root/'browser-job.json'
        atomic_json(job, _stamp('queued'))
        try:
            subprocess.Popen([sys.executable, '-m', 'orchestration.preparation_jobs', subject,
                              '--config', json.dumps(config), '--lock-fd', str(lock.fileno())],
                             cwd=Path(__file__).resolve().parents[1], pass_fds=(lock.fileno(),),
                             start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            atomic_json(job, _stamp('failed', error_code='PREPARATION_START_FAILED'))
            raise ValueError('Preparation could not start. Please try again.') from None
        return 'queued'


def main():
    import argparse
    from .preparation import SubjectPreparer, SubjectPreparationError
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('subject')
    parser.add_argument('--config', required=True)
    parser.add_argument('--lock-fd', type=int, required=True)
    args = parser.parse_args()
    os.fstat(args.lock_fd)  # The inherited lock stays alive until this process exits.
    preparer = SubjectPreparer(**json.loads(args.config))
    job = preparer._root(args.subject)/'browser-job.json'
    atomic_json(job, _stamp('running'))
    try:
        preparer.prepare(args.subject)
        atomic_json(job, _stamp('succeeded'))
    except Exception as error:
        code = error.code if isinstance(error, SubjectPreparationError) else 'PREPARATION_FAILED'
        atomic_json(job, _stamp('failed', error_code=code))
    finally:
        os.close(args.lock_fd)


if __name__ == '__main__':
    main()
