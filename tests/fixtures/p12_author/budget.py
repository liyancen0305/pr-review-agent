import json
from pathlib import Path


def store(path, budget, label):
    Path(path).write_text(json.dumps({"budget": budget, "label": label}))


def update_budget(path, budget):
    record = json.loads(Path(path).read_text())
    if budget < 0:
        raise ValueError("negative budget")
    store(path, budget, record["label"])


def update_label(path, label):
    record = json.loads(Path(path).read_text())
    if not label:
        raise ValueError("empty label")
    store(path, record["budget"], label)
