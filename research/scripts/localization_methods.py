"""
배전변전소 위치 추정 알고리즘 라이브러리.

모든 함수 동일 인터페이스:
    input:  points_m — np.ndarray shape (N, 2), EPSG:5179 미터 좌표
    output: (x, y) — EPSG:5179 추정 위치
"""

import numpy as np


# ── 0. Centroid (단순 평균) ─────────────────────────────

def centroid(points_m: np.ndarray) -> tuple[float, float]:
    c = points_m.mean(axis=0)
    return float(c[0]), float(c[1])


# ── 1. Geometric Median (Weiszfeld) ────────────────────

def geometric_median(points_m: np.ndarray, max_iter: int = 100, tol: float = 1e-3) -> tuple[float, float]:
    """L1 중앙값. 이상치에 강건."""
    y = points_m.mean(axis=0).copy()
    for _ in range(max_iter):
        dists = np.linalg.norm(points_m - y, axis=1)
        dists = np.maximum(dists, 1e-8)
        weights = 1.0 / dists
        y_new = (points_m * weights[:, None]).sum(axis=0) / weights.sum()
        if np.linalg.norm(y_new - y) < tol:
            break
        y = y_new
    return float(y[0]), float(y[1])


# ── 2. KDE Peak (커널 밀도 추정) ────────────────────────

def kde_peak(points_m: np.ndarray) -> tuple[float, float]:
    """scipy gaussian_kde → 밀도 최대점. bandwidth 자동."""
    from scipy.stats import gaussian_kde

    if len(points_m) < 3:
        return centroid(points_m)

    kde = gaussian_kde(points_m.T)

    # 1차: 50m 격자
    pad = 500
    xmin, ymin = points_m.min(axis=0) - pad
    xmax, ymax = points_m.max(axis=0) + pad
    step1 = 50
    xs = np.arange(xmin, xmax, step1)
    ys = np.arange(ymin, ymax, step1)
    if len(xs) * len(ys) > 100000:
        step1 = max(50, int(((xmax - xmin) * (ymax - ymin) / 100000) ** 0.5))
        xs = np.arange(xmin, xmax, step1)
        ys = np.arange(ymin, ymax, step1)
    xx, yy = np.meshgrid(xs, ys)
    positions = np.vstack([xx.ravel(), yy.ravel()])
    density = kde(positions)
    peak_idx = density.argmax()
    cx, cy = positions[0, peak_idx], positions[1, peak_idx]

    # 2차: 10m 정밀
    xs2 = np.arange(cx - step1, cx + step1, 10)
    ys2 = np.arange(cy - step1, cy + step1, 10)
    xx2, yy2 = np.meshgrid(xs2, ys2)
    pos2 = np.vstack([xx2.ravel(), yy2.ravel()])
    density2 = kde(pos2)
    peak2 = density2.argmax()
    return float(pos2[0, peak2]), float(pos2[1, peak2])


# ── 3. DBSCAN Center (밀집 클러스터 중심) ───────────────

def dbscan_center(points_m: np.ndarray, min_samples: int = 5) -> tuple[float, float]:
    """최대 클러스터의 centroid. 이상치 자동 제거."""
    from sklearn.cluster import DBSCAN
    from sklearn.neighbors import NearestNeighbors

    if len(points_m) < min_samples:
        return centroid(points_m)

    # eps 자동 결정: k-NN 거리 중앙값 × 2
    k = min(min_samples, len(points_m))
    nn = NearestNeighbors(n_neighbors=k)
    nn.fit(points_m)
    dists, _ = nn.kneighbors(points_m)
    eps = float(np.median(dists[:, -1]) * 2)
    eps = max(eps, 100)  # 최소 100m

    db = DBSCAN(eps=eps, min_samples=min_samples).fit(points_m)
    labels = db.labels_

    if labels.max() < 0:
        return centroid(points_m)

    unique, counts = np.unique(labels[labels >= 0], return_counts=True)
    largest = unique[counts.argmax()]
    cluster_pts = points_m[labels == largest]
    c = cluster_pts.mean(axis=0)
    return float(c[0]), float(c[1])


# ── 4. Iterative Trimmed Mean ───────────────────────────

def iterative_trimmed_mean(points_m: np.ndarray, trim_pct: float = 0.15, max_iter: int = 5) -> tuple[float, float]:
    """centroid → 상위 15% 제거 → 반복 수렴."""
    remaining = points_m.copy()
    for _ in range(max_iter):
        c = remaining.mean(axis=0)
        dists = np.linalg.norm(remaining - c, axis=1)
        n_keep = max(int(len(remaining) * (1 - trim_pct)), 3)
        if n_keep >= len(remaining):
            break
        keep_idx = np.argsort(dists)[:n_keep]
        remaining = remaining[keep_idx]
    c = remaining.mean(axis=0)
    return float(c[0]), float(c[1])


# ── 5. Adaptive MDP (적응적 반경 밀도 탐색) ─────────────

def adaptive_mdp(points_m: np.ndarray) -> tuple[float, float]:
    """반경 = 거리 중앙값으로 격자 탐색."""
    c = points_m.mean(axis=0)
    dists = np.linalg.norm(points_m - c, axis=1)
    radius = float(np.median(dists))
    radius = max(radius, 200)
    return _grid_search_density(points_m, radius)


# ── 6. Weighted Centroid (역거리 가중) ──────────────────

def weighted_centroid(points_m: np.ndarray) -> tuple[float, float]:
    """초기 centroid 기준 역거리 가중 평균."""
    c = points_m.mean(axis=0)
    dists = np.linalg.norm(points_m - c, axis=1)
    dists = np.maximum(dists, 1e-8)
    weights = 1.0 / dists
    wc = (points_m * weights[:, None]).sum(axis=0) / weights.sum()
    return float(wc[0]), float(wc[1])


# ── 7. MDP 고정 반경 (기존 방법, 비교용) ────────────────

def mdp_fixed(points_m: np.ndarray, radius: float = 1000) -> tuple[float, float]:
    return _grid_search_density(points_m, radius)


# ── 공통: 2단계 격자 탐색 ──────────────────────────────

def _grid_search_density(points_m: np.ndarray, radius: float) -> tuple[float, float]:
    """100m → 10m 2단계 격자 탐색으로 밀도 최대점."""
    r2 = radius * radius
    min_x, min_y = points_m.min(axis=0) - radius
    max_x, max_y = points_m.max(axis=0) + radius

    # 격자가 너무 크면 step 조절
    extent_x = max_x - min_x
    extent_y = max_y - min_y
    step1 = max(100, int(max(extent_x, extent_y) / 60))

    best_count, best_x, best_y = 0, 0.0, 0.0
    for gx in np.arange(min_x, max_x, step1):
        dx = points_m[:, 0] - gx
        for gy in np.arange(min_y, max_y, step1):
            dy = points_m[:, 1] - gy
            count = int(np.sum(dx * dx + dy * dy <= r2))
            if count > best_count:
                best_count, best_x, best_y = count, gx, gy

    # 정밀
    for gx in np.arange(best_x - step1, best_x + step1, 10):
        dx = points_m[:, 0] - gx
        for gy in np.arange(best_y - step1, best_y + step1, 10):
            dy = points_m[:, 1] - gy
            count = int(np.sum(dx * dx + dy * dy <= r2))
            if count > best_count:
                best_count, best_x, best_y = count, gx, gy

    return float(best_x), float(best_y)


# ── 전체 방법 딕셔너리 ─────────────────────────────────

ALL_METHODS = {
    "centroid": centroid,
    "geometric_median": geometric_median,
    "kde_peak": kde_peak,
    "dbscan_center": dbscan_center,
    "trimmed_mean": iterative_trimmed_mean,
    "adaptive_mdp": adaptive_mdp,
    "weighted_centroid": weighted_centroid,
    "mdp_r1000": lambda pts: mdp_fixed(pts, 1000),
}
