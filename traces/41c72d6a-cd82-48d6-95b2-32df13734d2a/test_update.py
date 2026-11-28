import pytest
from create import create
from update import update
from store import read

def test_update_rejects_negative():
    path = "persisted.json"
    create(path, 12)
    try:
        with pytest.raises(ValueError, match="negative budget"):
            update(path, -3)
    finally:
        assert read(path) == {"budget": 12}, "update must preserve persisted budget"
