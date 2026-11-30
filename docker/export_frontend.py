"""Copy the versioned frontend into the Docker build context."""
from pathlib import Path
import shutil


def main():
    root = Path(__file__).resolve().parents[1]
    target = root / '.docker/frontend'
    target.mkdir(parents=True, exist_ok=True)
    for source, destination in [('app.py', 'app.py'), ('.streamlit/config.toml', 'config.toml')]:
        shutil.copy2(root/source, target/destination)
    print('Packaged frontend from the current checkout')


if __name__ == '__main__':
    main()
