def test_update():
    from create import create
    from update import update
    from store import read
    try:
        create('persisted.json', 12)
        try:
            update('persisted.json', "")
        except ValueError:
            pass
        else:
            raise AssertionError("Expected ValueError for empty string update")
    finally:
        assert read('persisted.json') == {"budget": 12}
