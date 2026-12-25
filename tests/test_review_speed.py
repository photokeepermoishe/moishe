import numpy as np
from pk import review


def _slow(items, bits):
    n = len(items); parent = list(range(n))
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a
    for i in range(n):
        for j in range(i + 1, n):
            if bin(items[i][1] ^ items[j][1]).count("1") <= bits:
                parent[find(i)] = find(j)
    g = {}
    for i in range(n):
        g.setdefault(find(i), []).append(items[i][0])
    return sorted(sorted(x) for x in g.values() if len(x) > 1)


def test_bucketed_near_groups_match_brute_force():
    rng = np.random.default_rng(5)
    base = [int(x) for x in rng.integers(0, 2**63, 40, dtype=np.uint64)]
    items = []
    for k in range(300):
        h = base[k % 40]
        for b in rng.choice(64, size=int(rng.integers(0, 9)), replace=False):
            h ^= (1 << int(b))
        items.append((k, h))
    items += [(1000 + i, 0) for i in range(5)]  # identical hashes (all-black pictures)
    got = sorted(sorted(g) for g in review.near_groups(items))
    assert got == _slow(items, review.NEAR_DUP_BITS)
