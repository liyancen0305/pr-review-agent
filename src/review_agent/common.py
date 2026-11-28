import hashlib
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else canonical(value)).hexdigest()


def tree_digest(root):
    root = Path(root)
    return digest(
        {
            str(p.relative_to(root)): digest(p.read_bytes())
            for p in sorted(root.rglob("*"))
            if p.is_file()
            and not any(s.startswith(".") or s == "__pycache__" for s in p.relative_to(root).parts)
        }
    )
