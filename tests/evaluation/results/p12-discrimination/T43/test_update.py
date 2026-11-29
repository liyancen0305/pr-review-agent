from create import create
from update import update
from store import read

def test_update():
    path = 'persisted.json'
    create(path, 12)
    assert update(path, 20) == 200
    assert read(path) == {"budget": 20}
