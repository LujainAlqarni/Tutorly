"""Package the existing frontend verbatim without editing application files."""
from pathlib import Path
import subprocess


def main():
    root = Path(__file__).resolve().parents[1]
    ref = (root / 'docker/frontend.ref').read_text().strip()
    if subprocess.run(['git', 'cat-file', '-e', ref], cwd=root, capture_output=True).returncode:
        raise SystemExit('Frontend commit unavailable. Run git fetch origin feature/streamlit-frontend first.')
    target = root / '.docker/frontend'
    target.mkdir(parents=True, exist_ok=True)
    for source, destination in [('app.py', 'app.py'), ('.streamlit/config.toml', 'config.toml')]:
        result = subprocess.run(['git', 'show', f'{ref}:{source}'], cwd=root, capture_output=True, check=True)
        (target / destination).write_bytes(result.stdout)
    print(f'Packaged unchanged frontend at {ref[:12]}')


if __name__ == '__main__':
    main()
