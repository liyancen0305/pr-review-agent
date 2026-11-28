from store import save


def create(path, budget):
    if budget < 0:
        raise ValueError("negative budget")
    save(path, budget)
