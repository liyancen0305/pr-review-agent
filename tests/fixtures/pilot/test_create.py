import pytest
from create import create
from store import read


def test_create_negative(tmp_path):
    path = tmp_path / "record.json"
    with pytest.raises(ValueError, match="negative budget"):
        create(path, -3)
    assert not path.exists()


def test_create_positive(tmp_path):
    path = tmp_path / "record.json"
    create(path, 12)
    assert read(path) == {"budget": 12}
