"""Small numeric helpers (stdlib only, so the model ports line by line to the backend's Java)."""
import math


def phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def phi_inv(p: float) -> float:
    lo, hi = -10.0, 10.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if phi(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def sigm(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def std(xs):
    xs = list(xs)
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def ewma(xs, half_life: float):
    """Exponentially weighted mean, most recent last."""
    if not xs:
        return None
    w = [0.5 ** ((len(xs) - 1 - i) / half_life) for i in range(len(xs))]
    return sum(a * b for a, b in zip(w, xs)) / sum(w)


def solve(A, b):
    """Gauss elimination with partial pivoting (same as BasketModel.solve in the backend)."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[piv] = M[piv], M[c]
        if abs(M[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c and M[r][c] != 0:
                f = M[r][c] / M[c][c]
                M[r] = [x - f * y for x, y in zip(M[r], M[c])]
    return [M[i][n] / M[i][i] if abs(M[i][i]) > 1e-12 else 0.0 for i in range(n)]


def ridge(rows, k: int, alpha, prior=None):
    """Weighted ridge least squares toward a prior.

    rows: (x: {col: value}, y, w); minimises Σ w (y − x·β)² + Σ alpha_j (β_j − prior_j)².
    alpha / prior: per-column lists (alpha 0 = unpenalised).
    """
    prior = prior or [0.0] * k
    A = [[0.0] * k for _ in range(k)]
    b = [0.0] * k
    for x, y, w in rows:
        items = list(x.items())
        for i, xi in items:
            b[i] += w * xi * y
            for j, xj in items:
                A[i][j] += w * xi * xj
    for j in range(k):
        A[j][j] += alpha[j]
        b[j] += alpha[j] * prior[j]
    return solve(A, b)


def brier(ps, ys):
    return mean((p - y) ** 2 for p, y in zip(ps, ys))


def log_loss(ps, ys):
    return mean(-(y * math.log(min(max(p, 1e-9), 1 - 1e-9)) + (1 - y) * math.log(min(max(1 - p, 1e-9), 1 - 1e-9)))
                for p, y in zip(ps, ys))
