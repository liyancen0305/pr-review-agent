from create import create
from update import update
from store import read
def test_update():
    path = 'persisted.json'
    create(path, 12)
    try:
        update(path, -1)
    except ValueError:
        pass
    else:
        assert False, 'ValueError not raised for negative budget'
    assert read(path)['budget'] == 12
