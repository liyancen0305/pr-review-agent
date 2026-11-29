from store import save, read
def update(path, budget):
    current_budget = read(path).get('budget', 0)
    if budget < 0:
        raise ValueError('negative budget')
    save(path, budget)
