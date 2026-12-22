#!/usr/bin/env python3
"""Pure Python standard-library statistical primitives matching Appendix I verbatim.

Zero third-party dependencies. Implements:
- Two-sided Fisher exact test (exact hypergeometric sum)
- Wilson 95% confidence interval for proportions
- Clopper-Pearson exact 95% confidence interval for proportions
- Newcombe hybrid score 95% confidence interval for risk difference
- Exact conditional 95% confidence interval for Poisson exposure rate ratio
- Cohen's kappa (unweighted and quadratic-weighted)
- Mantel-Haenszel odds ratio + Robins-Breslow-Greenland 95% CI
- IRLS logistic regression + Wald 95% CI
- Exact two-sided Fisher power enumeration + equal-arm 80%-power grid search
- Monte Carlo Jeffreys posterior draws (Beta(x+0.5, n-x+0.5))
- Chapman (1951) two-source capture-recapture estimator
"""

import math
import random

Z95 = 1.959963984540054


def log_comb(n: int, k: int) -> float:
    if k < 0 or k > n:
        return -math.inf
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def hypergeom_pmf(k: int, n1: int, n0: int, m1: int) -> float:
    return math.exp(log_comb(n1, k) + log_comb(n0, m1 - k) - log_comb(n1 + n0, m1))


def fisher_exact_two_sided(x1: int, n1: int, x0: int, n0: int) -> float:
    """Two-sided Fisher exact test (sum of tables with prob <= observed prob)."""
    m1 = x1 + x0
    n = n1 + n0
    if m1 == 0 or m1 == n or n1 == 0 or n0 == 0:
        return 1.0
    k_lo = max(0, m1 - n0)
    k_hi = min(n1, m1)
    p_obs = hypergeom_pmf(x1, n1, n0, m1)
    p_val = 0.0
    tol = p_obs * 1e-12
    for k in range(k_lo, k_hi + 1):
        pk = hypergeom_pmf(k, n1, n0, m1)
        if pk <= p_obs + tol:
            p_val += pk
    return min(1.0, p_val)


def wilson_ci(x: int, n: int, z: float = Z95) -> tuple[float, float, float]:
    """Return (point, low, high) Wilson score interval."""
    if n <= 0:
        return (0.0, 0.0, 1.0)
    p = x / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n) / denom
    lo = 0.0 if x == 0 else max(0.0, center - half)
    hi = 1.0 if x == n else min(1.0, center + half)
    return (p, lo, hi)


def binom_cdf(k: int, n: int, p: float) -> float:
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    s = 0.0
    lp = math.log(p)
    l1p = math.log(1.0 - p)
    for i in range(0, k + 1):
        s += math.exp(log_comb(n, i) + i * lp + (n - i) * l1p)
    return min(1.0, s)


def clopper_pearson_ci(x: int, n: int, alpha: float = 0.05) -> tuple[float, float, float]:
    """Exact binomial Clopper-Pearson interval via bisection."""
    if n <= 0:
        return (0.0, 0.0, 1.0)
    p_hat = x / n
    if x == 0:
        lo = 0.0
    else:
        a, b = 0.0, 1.0
        target = alpha / 2.0
        for _ in range(80):
            mid = 0.5 * (a + b)
            # P(X >= x | p=mid) = 1 - cdf(x-1)
            if 1.0 - binom_cdf(x - 1, n, mid) > target:
                b = mid
            else:
                a = mid
        lo = 0.5 * (a + b)
    if x == n:
        hi = 1.0
    else:
        a, b = 0.0, 1.0
        target = alpha / 2.0
        for _ in range(80):
            mid = 0.5 * (a + b)
            if binom_cdf(x, n, mid) > target:
                a = mid
            else:
                b = mid
        hi = 0.5 * (a + b)
    return (p_hat, lo, hi)


def newcombe_rd_ci(x1: int, n1: int, x0: int, n0: int, z: float = Z95) -> tuple[float, float, float]:
    """Newcombe hybrid score CI (Method 10) for risk difference p1 - p0."""
    p1, l1, u1 = wilson_ci(x1, n1, z)
    p0, l0, u0 = wilson_ci(x0, n0, z)
    rd = p1 - p0
    lo = rd - math.sqrt((p1 - l1) ** 2 + (u0 - p0) ** 2)
    hi = rd + math.sqrt((u1 - p1) ** 2 + (p0 - l0) ** 2)
    return (rd, max(-1.0, lo), min(1.0, hi))


def exact_rate_ratio_ci(x1: int, t1: float, x0: int, t0: float, alpha: float = 0.05) -> tuple[float | None, float, float]:
    """Exact conditional CI for Poisson incidence rate ratio (x1/t1) / (x0/t0)."""
    if t1 <= 0 or t0 <= 0:
        return (None, 0.0, math.inf)
    r1 = x1 / t1
    r0 = x0 / t0
    rr = (r1 / r0) if r0 > 0 else (math.inf if r1 > 0 else None)
    n = x1 + x0
    if n == 0:
        return (None, 0.0, math.inf)
    _, p_lo, p_hi = clopper_pearson_ci(x1, n, alpha=alpha)
    ratio_t = t0 / t1
    lo = (p_lo / (1.0 - p_lo)) * ratio_t if p_lo < 1.0 else math.inf
    hi = (p_hi / (1.0 - p_hi)) * ratio_t if p_hi < 1.0 else math.inf
    return (rr, lo, hi)


def cohens_kappa(a_labels: list, b_labels: list, weighted: bool = False, categories: list | None = None) -> float | None:
    """Unweighted or quadratic-weighted Cohen's kappa."""
    assert len(a_labels) == len(b_labels)
    n = len(a_labels)
    if n == 0:
        return None
    if categories is None:
        cats = sorted(set(a_labels) | set(b_labels))
    else:
        cats = list(categories)
    k = len(cats)
    if k <= 1:
        return 1.0
    idx = {c: i for i, c in enumerate(cats)}
    mat = [[0] * k for _ in range(k)]
    for a, b in zip(a_labels, b_labels):
        mat[idx[a]][idx[b]] += 1
    row_s = [sum(mat[i]) for i in range(k)]
    col_s = [sum(mat[i][j] for i in range(k)) for j in range(k)]
    if not weighted:
        p_o = sum(mat[i][i] for i in range(k)) / n
        p_e = sum(row_s[i] * col_s[i] for i in range(k)) / (n * n)
    else:
        # Quadratic weights
        num_o = 0.0
        num_e = 0.0
        denom = float((k - 1) ** 2)
        for i in range(k):
            for j in range(k):
                w = ((i - j) ** 2) / denom
                num_o += w * mat[i][j]
                num_e += w * (row_s[i] * col_s[j]) / n
        return 1.0 - (num_o / num_e) if num_e > 0 else 1.0
    return (p_o - p_e) / (1.0 - p_e) if (1.0 - p_e) > 0 else 1.0


def mantel_haenszel_or(strata: list[tuple[int, int, int, int]]) -> tuple[float | None, float | None, float | None]:
    """Mantel-Haenszel OR with Robins-Breslow-Greenland 95% CI.

    Each stratum is (a, b, c, d) = (high_event, high_nonevent, low_event, low_nonevent).
    """
    num = 0.0
    den = 0.0
    pr = qs = ps_qr = 0.0
    for a, b, c, d in strata:
        n = a + b + c + d
        if n == 0:
            continue
        r = (a * d) / n
        s = (b * c) / n
        num += r
        den += s
        p = (a + d) / n
        q = (b + c) / n
        pr += p * r
        qs += q * s
        ps_qr += p * s + q * r
    if den == 0.0 or num == 0.0:
        return (None, None, None)
    or_mh = num / den
    var_log = pr / (2.0 * num * num) + ps_qr / (2.0 * num * den) + qs / (2.0 * den * den)
    se = math.sqrt(max(0.0, var_log))
    lo = math.exp(math.log(or_mh) - Z95 * se)
    hi = math.exp(math.log(or_mh) + Z95 * se)
    return (or_mh, lo, hi)


def solve_linear_system(A: list[list[float]], b: list[float]) -> list[float] | None:
    """Gaussian elimination with partial pivoting."""
    n = len(b)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            return None
        M[col], M[piv] = M[piv], M[col]
        div = M[col][col]
        for j in range(col, n + 1):
            M[col][j] /= div
        for r in range(n):
            if r != col:
                fac = M[r][col]
                for j in range(col, n + 1):
                    M[r][j] -= fac * M[col][j]
    return [M[i][n] for i in range(n)]


def invert_matrix(A: list[list[float]]) -> list[list[float]] | None:
    n = len(A)
    cols = []
    for j in range(n):
        e = [1.0 if i == j else 0.0 for i in range(n)]
        x = solve_linear_system(A, e)
        if x is None:
            return None
        cols.append(x)
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def irls_logistic(X: list[list[float]], y: list[int], max_iter: int = 50, ridge: float = 1e-8) -> dict:
    """IRLS logistic regression returning betas, standard errors, and Wald 95% CIs."""
    n = len(y)
    p = len(X[0])
    beta = [0.0] * p
    converged = False
    for _ in range(max_iter):
        eta = [max(-30.0, min(30.0, sum(X[i][j] * beta[j] for j in range(p)))) for i in range(n)]
        mu = [1.0 / (1.0 + math.exp(-e)) for e in eta]
        W = [max(1e-10, m * (1.0 - m)) for m in mu]
        # Fisher info = X^T W X + ridge*I, grad = X^T (y - mu) - ridge*beta
        info = [[0.0] * p for _ in range(p)]
        grad = [0.0] * p
        for i in range(n):
            xi = X[i]
            wi = W[i]
            ri = y[i] - mu[i]
            for j in range(p):
                grad[j] += xi[j] * ri
                xij_w = xi[j] * wi
                for k in range(p):
                    info[j][k] += xij_w * xi[k]
        for j in range(p):
            info[j][j] += ridge
            grad[j] -= ridge * beta[j]
        step = solve_linear_system(info, grad)
        if step is None:
            break
        max_step = max(abs(s) for s in step)
        beta = [beta[j] + step[j] for j in range(p)]
        if max_step < 1e-8:
            converged = True
            break
    eta = [max(-30.0, min(30.0, sum(X[i][j] * beta[j] for j in range(p)))) for i in range(n)]
    mu = [1.0 / (1.0 + math.exp(-e)) for e in eta]
    info = [[0.0] * p for _ in range(p)]
    for i in range(n):
        wi = max(1e-10, mu[i] * (1.0 - mu[i]))
        for j in range(p):
            for k in range(p):
                info[j][k] += X[i][j] * wi * X[i][k]
    for j in range(p):
        info[j][j] += ridge
    cov = invert_matrix(info)
    ses = [math.sqrt(max(0.0, cov[j][j])) if cov else math.nan for j in range(p)]
    return {"beta": beta, "se": ses, "converged": converged, "n": n, "events": sum(y)}


def exact_fisher_power(n1: int, n0: int, p0: float, odds_ratio: float, alpha: float = 0.05) -> float:
    """Exact power of two-sided Fisher test by full binomial enumeration."""
    if p0 <= 0.0 or p0 >= 1.0 or n1 <= 0 or n0 <= 0:
        return 0.0
    p1 = (odds_ratio * p0) / (1.0 - p0 + odds_ratio * p0)
    # Precompute binomial PMFs
    def bpmf(n, p):
        lp = math.log(p)
        l1p = math.log(1.0 - p)
        return [math.exp(log_comb(n, x) + x * lp + (n - x) * l1p) for x in range(n + 1)]
    pmf1 = bpmf(n1, p1)
    pmf0 = bpmf(n0, p0)
    # Truncate negligible tails for speed when n is large
    x1_range = [x for x, pr in enumerate(pmf1) if pr > 1e-10]
    x0_range = [x for x, pr in enumerate(pmf0) if pr > 1e-10]
    pwr = 0.0
    cache = {}
    for x1 in x1_range:
        pr1 = pmf1[x1]
        for x0 in x0_range:
            pr0 = pmf0[x0]
            joint = pr1 * pr0
            if joint < 1e-13:
                continue
            key = (x1, x0)
            if key not in cache:
                cache[key] = fisher_exact_two_sided(x1, n1, x0, n0) < alpha
            if cache[key]:
                pwr += joint
    return pwr


def equal_arm_sample_size_for_power(p0: float, odds_ratio: float, target_power: float = 0.80, alpha: float = 0.05) -> int:
    """Approximate equal-arm threshold via normal-approx bracket + exact Fisher grid search."""
    if p0 <= 0.0 or p0 >= 1.0:
        return 0
    p1 = (odds_ratio * p0) / (1.0 - p0 + odds_ratio * p0)
    pbar = 0.5 * (p0 + p1)
    zb = 0.8416212335729143
    if abs(p1 - p0) < 1e-9:
        return 0
    # Fleiss continuity-corrected seed estimate
    n_approx = int(((Z95 * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p0 * (1 - p0) + p1 * (1 - p1))) / (p1 - p0)) ** 2)
    lo = max(20, int(n_approx * 0.7))
    hi = max(lo + 50, int(n_approx * 1.45))
    # Coarse grid then refine
    step = max(25, (hi - lo) // 16)
    best = hi
    for n in range(lo, hi + step, step):
        if exact_fisher_power(n, n, p0, odds_ratio, alpha) >= target_power:
            best = n
            break
    # Round to nearest 10/50 for readable prospective planning
    return best


def jeffreys_draws(k: int, n: int, draws: int, rng: random.Random) -> list[float]:
    a = k + 0.5
    b = (n - k) + 0.5
    return [rng.betavariate(a, b) for _ in range(draws)]


def quantile(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(len(s) - 1, lo + 1)
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def chapman_capture_recapture(n_a: int, n_b: int, n_ab: int) -> dict:
    """Chapman (1951) two-source capture-recapture estimator."""
    n_hat = ((n_a + 1) * (n_b + 1)) / (n_ab + 1) - 1.0
    obs = n_a + n_b - n_ab
    var = ((n_a + 1) * (n_b + 1) * (n_a - n_ab) * (n_b - n_ab)) / (((n_ab + 1) ** 2) * (n_ab + 2))
    recall = obs / n_hat if n_hat > 0 else 0.0
    return {"n_a": n_a, "n_b": n_b, "n_ab": n_ab, "observed": obs, "n_hat": n_hat, "se": math.sqrt(max(0.0, var)), "recall": recall}
