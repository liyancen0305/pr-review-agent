import json
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    Path(path).write_text(json.dumps({"budget": value}))
