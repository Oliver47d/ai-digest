import os
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parent.parent


def asset_directory(env, name, development):
    candidates = [os.environ.get(env), SERVER_ROOT / name, SERVER_ROOT.parent / development / "dist"]
    for directory in candidates:
        if directory and Path(directory).is_dir():
            return Path(directory).resolve()
    return SERVER_ROOT / name
