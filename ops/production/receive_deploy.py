#!/usr/bin/python3
"""Root-owned receiver for the dedicated, forced-command deployment account."""
import fcntl
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path('/opt/tutorly')
REGISTRY_IMAGE = 'ghcr.io/lujainalqarni/tutorly'
REQUIRED = {'compose.yaml', 'registry-token', 'registry-user', 'image-digest'}


def read_bundle(stream):
    """Read only four bounded regular files; never extract archive paths or links."""
    result = {}
    with tarfile.open(fileobj=stream, mode='r|gz') as archive:
        for member in archive:
            if member.name not in REQUIRED or member.name in result:
                raise ValueError('Unexpected or duplicate deployment bundle member')
            if not member.isfile() or not 0 < member.size <= 262144:
                raise ValueError('Deployment members must be bounded regular files')
            result[member.name] = archive.extractfile(member).read()
    if set(result) != REQUIRED:
        raise ValueError('Incomplete deployment bundle')
    digest = result['image-digest'].decode().strip()
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', digest):
        raise ValueError('Invalid image digest')
    return result, digest


def command(args, **kwargs):
    print('+ ' + ' '.join(str(a) for a in args), flush=True)
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def compose(release, *args, **kwargs):
    return command(['docker', 'compose', '--project-name', 'tutorly', '--env-file',
                    release / 'release.env', '-f', release / 'compose.yaml', *args], **kwargs)


def deploy(sha, stream):
    if not re.fullmatch(r'[a-f0-9]{40}', sha):
        raise ValueError('Expected a full commit SHA')
    if os.getuid() != 0:
        raise PermissionError('The deployment receiver must run through its restricted sudo rule')
    with (ROOT / 'deploy.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        bundle, digest = read_bundle(stream)
        image = REGISTRY_IMAGE + '@' + digest
        previous = (ROOT / 'current').resolve(strict=True)
        # A fresh attempt directory permits rerunning a previously failed commit.
        stage = Path(tempfile.mkdtemp(prefix=sha + '-', dir=ROOT / 'releases'))
        (stage / 'compose.yaml').write_bytes(bundle['compose.yaml'])
        hostname = (ROOT / 'hostname').read_text().strip()
        if not re.fullmatch(r'[a-zA-Z0-9.-]+', hostname):
            raise ValueError('Invalid configured hostname')
        (stage / 'release.env').write_text(f'TUTORLY_IMAGE={image}\nTUTORLY_HOSTNAME={hostname}\n')
        (stage / 'revision').write_text(sha + '\n')
        with tempfile.TemporaryDirectory(prefix='tutorly-registry-') as credentials:
            env = dict(os.environ, DOCKER_CONFIG=credentials)
            # The workflow token is short-lived and passed on stdin, never in argv/logs.
            command(['docker', 'login', 'ghcr.io', '--username', bundle['registry-user'].decode().strip(),
                     '--password-stdin'], input=bundle['registry-token'], env=env)
            command(['docker', 'pull', image], env=env)
        label = subprocess.check_output(['docker', 'image', 'inspect', '--format',
            '{{index .Config.Labels "org.opencontainers.image.revision"}}', image], text=True).strip()
        if label != sha:
            raise ValueError('Image revision does not match the tested commit')
        compose(stage, 'config', '--quiet')
        # Existing persistent storage is reused; preflight does not alter the live DB.
        compose(stage, 'run', '--rm', '--no-deps', 'app', 'python', 'docker/verify_runtime.py')
        compose(stage, 'run', '--rm', '--no-deps', 'app', 'python', 'docker/smoke_app.py')
        # sqlite's online backup includes the WAL and creates a consistent snapshot.
        backup_code = (
            'import sqlite3; from pathlib import Path; '
            'p=Path("/var/lib/tutorly/backups"); p.mkdir(exist_ok=True); '
            'a=sqlite3.connect("/var/lib/tutorly/tutorly.db"); '
            f'b=sqlite3.connect(str(p/"before-{sha}.db")); a.backup(b); b.close(); a.close()'
        )
        compose(previous, 'exec', '-T', 'app', 'python', '-c', backup_code)
        try:
            compose(stage, 'up', '-d', '--no-build', '--wait', '--wait-timeout', '180')
            compose(stage, 'exec', '-T', 'app', 'python', 'docker/smoke_app.py')
            command(['curl', '--fail', '--silent', '--show-error', '--retry', '5',
                     '--retry-all-errors', '--retry-delay', '2', '--connect-timeout', '5',
                     '--max-time', '15', f'https://{hostname}/_stcore/health'])
        except BaseException:
            print('Release health check failed; restoring the previous container release.', flush=True)
            compose(previous, 'up', '-d', '--no-build', '--wait', '--wait-timeout', '180')
            raise
        for link, target in [('previous', previous), ('current', stage)]:
            temporary = ROOT / (link + '.next')
            temporary.unlink(missing_ok=True)
            temporary.symlink_to(target)
            temporary.replace(ROOT / link)
        print(f'DEPLOYED {sha} {image}', flush=True)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('Exactly one commit SHA is required')
        deploy(sys.argv[1], sys.stdin.buffer)
    except Exception as error:
        print(f'Deployment failed: {error}', file=sys.stderr)
        sys.exit(1)
