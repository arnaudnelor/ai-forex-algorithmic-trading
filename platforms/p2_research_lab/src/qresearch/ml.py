"""Machine-learning research framework with leakage controls.

Principles enforced in code:
- Features at t use data <= t only; the label is the FUTURE return over `horizon` bars.
- Purged walk-forward CV with an embargo of `horizon` bars between train and test, so
  overlapping labels cannot leak (Lopez de Prado 2018, ch. 7).
- Every model is compared against (a) a naive baseline and (b) the same rule WITHOUT the
  model, on OUT-OF-SAMPLE folds, AFTER transaction costs. A model is RETAINED only if it
  beats both with positive net Sharpe; otherwise the verdict is REJECT.

Models: linear, ridge-logistic, random forest, gradient boosting, XGBoost, LightGBM, SVM,
k-means regime clustering, Gaussian HMM regimes, tabular Q-learning (RL).
LSTM: implemented behind an optional PyTorch import; skipped (and reported) if torch is absent.
"""
from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd

from qcore.indicators import atr, efficiency_ratio, rsi, zscore
from qcore.metrics import sharpe_ratio

log = logging.getLogger(__name__)


# ------------------------------------------------------------------ features & labels
def make_features(df: pd.DataFrame) -> pd.DataFrame:
    c = df["close"]
    lr = np.log(c).diff()
    f = pd.DataFrame(index=df.index)
    for k in (1, 5, 20, 60):
        f[f"ret_{k}"] = np.log(c).diff(k)
    f["vol_20"] = lr.rolling(20).std()
    f["vol_ratio"] = lr.rolling(5).std() / lr.rolling(60).std()
    f["rsi_14"] = rsi(c, 14) / 100
    f["z_20"] = zscore(c, 20)
    f["er_20"] = efficiency_ratio(c, 20)
    f["atr_pct"] = atr(df, 14) / c
    f["range_pos"] = (c - df["low"].rolling(20).min()) / (df["high"].rolling(20).max() - df["low"].rolling(20).min())
    return f


def make_label(df: pd.DataFrame, horizon: int = 1) -> pd.Series:
    """Future log return from close t to close t+h (this IS the future - never a feature)."""
    return np.log(df["close"]).shift(-horizon) - np.log(df["close"])


@dataclass
class Fold:
    train: np.ndarray
    test: np.ndarray


def purged_walk_forward(n: int, n_folds: int = 5, min_train: int = 250, embargo: int = 1) -> list[Fold]:
    test_len = (n - min_train) // n_folds
    folds = []
    for k in range(n_folds):
        te_start = min_train + k * test_len
        te_end = n if k == n_folds - 1 else te_start + test_len
        tr_end = te_start - embargo  # purge: drop the last `embargo` train rows whose labels overlap the test
        folds.append(Fold(np.arange(0, tr_end), np.arange(te_start, te_end)))
    return folds


# ------------------------------------------------------------------ models
def _models(seed: int = 0) -> dict:
    from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
    from sklearn.linear_model import LinearRegression, LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import SVC

    m = {
        "linear_regression": ("reg", make_pipeline(StandardScaler(), LinearRegression())),
        "logistic_ridge": ("clf", make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=500))),
        "random_forest": ("clf", RandomForestClassifier(n_estimators=200, max_depth=4, min_samples_leaf=20, random_state=seed, n_jobs=-1)),
        "gradient_boosting": ("clf", GradientBoostingClassifier(n_estimators=150, max_depth=2, learning_rate=0.05, subsample=0.8, random_state=seed)),
        "svm_rbf": ("clf", make_pipeline(StandardScaler(), SVC(C=0.5, gamma="scale"))),
    }
    try:
        from xgboost import XGBClassifier

        m["xgboost"] = ("clf", XGBClassifier(n_estimators=200, max_depth=2, learning_rate=0.05, subsample=0.8, colsample_bytree=0.8,
                                             random_state=seed, verbosity=0, n_jobs=2))
    except ImportError:
        log.warning("xgboost not installed")
    try:
        from lightgbm import LGBMClassifier

        m["lightgbm"] = ("clf", LGBMClassifier(n_estimators=200, num_leaves=7, learning_rate=0.05, subsample=0.8, subsample_freq=1,
                                               min_child_samples=30, random_state=seed, verbose=-1, n_jobs=2))
    except ImportError:
        log.warning("lightgbm not installed")
    return m


def evaluate_models(df: pd.DataFrame, cost_per_turn: float, horizon: int = 1, n_folds: int = 5, periods_per_year: float = 260,
                    models: list[str] | None = None, suspicious_sharpe: float = 1.5) -> pd.DataFrame:
    """OOS evaluation of each model as a long/short direction forecaster.

    cost_per_turn: cost as a fraction of notional per unit of position change (e.g. spread/price).
    Strategy: position_t = +1/-1 from the model prediction at t, held over (t, t+h].
    A net OOS Sharpe above `suspicious_sharpe` on daily FX is flagged SUSPICIOUS rather than retained:
    on the user's Yahoo data such results were traced to a vendor artifact (close = start-of-day snapshot).
    """
    X_all = make_features(df)
    y_all = make_label(df, horizon)
    data = pd.concat([X_all, y_all.rename("y")], axis=1).dropna()
    X, y = data.drop(columns="y"), data["y"]
    folds = purged_walk_forward(len(data), n_folds, min_train=min(500, len(data) // 2), embargo=horizon)
    mdl = _models()
    if models:
        mdl = {k: v for k, v in mdl.items() if k in models}
    results = {}
    oos_index = np.concatenate([f.test for f in folds])

    def net_returns(pos: pd.Series) -> pd.Series:
        gross = pos * y.iloc[oos_index]
        turns = pos.diff().abs().fillna(pos.abs())
        return gross - turns * cost_per_turn

    # baselines
    always_long = pd.Series(1.0, index=y.index[oos_index])
    momentum_rule = np.sign(X["ret_20"].iloc[oos_index]).replace(0, 1.0)
    results["baseline_long"] = net_returns(always_long)
    results["baseline_momentum_rule"] = net_returns(momentum_rule)
    for name, (kind, model) in mdl.items():
        preds = []
        for f in folds:
            Xtr, ytr, Xte = X.iloc[f.train], y.iloc[f.train], X.iloc[f.test]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                if kind == "reg":
                    model.fit(Xtr, ytr)
                    p = np.sign(model.predict(Xte))
                else:
                    model.fit(Xtr, (ytr > 0).astype(int))
                    p = np.where(model.predict(Xte) == 1, 1.0, -1.0)
            preds.append(pd.Series(p, index=Xte.index))
        results[name] = net_returns(pd.concat(preds))
    rows = []
    base = max(sharpe_ratio(results["baseline_long"], periods_per_year), sharpe_ratio(results["baseline_momentum_rule"], periods_per_year))
    for name, r in results.items():
        sh = sharpe_ratio(r, periods_per_year)
        hit = float((np.sign(r) > 0).mean())
        rows.append({"model": name, "oos_sharpe_net": round(sh, 3), "oos_total_net": float(r.sum()), "hit_rate": round(hit, 3),
                     "n_oos": len(r), "verdict": "BASELINE" if name.startswith("baseline") else
                     ("SUSPICIOUS_CHECK_LEAKAGE" if sh > suspicious_sharpe else "RETAIN" if sh > max(base, 0) + 0.2 else "REJECT")})
    return pd.DataFrame(rows).set_index("model").sort_values("oos_sharpe_net", ascending=False)


# ------------------------------------------------------------------ unsupervised regimes
def kmeans_regimes(df: pd.DataFrame, k: int = 3, seed: int = 0) -> pd.Series:
    """Clusters (vol, trend-efficiency) states. Fit is expanding-window refitted every 60 bars
    to avoid using future data for labelling past bars."""
    from sklearn.cluster import KMeans
    from sklearn.preprocessing import StandardScaler

    f = make_features(df)[["vol_20", "er_20", "ret_20"]].dropna()
    labels = pd.Series(np.nan, index=f.index)
    for end in range(250, len(f), 60):
        sc = StandardScaler().fit(f.iloc[:end])
        km = KMeans(k, n_init=5, random_state=seed).fit(sc.transform(f.iloc[:end]))
        # order clusters by volatility so labels are comparable across refits
        order = np.argsort(km.cluster_centers_[:, 0])
        remap = {int(o): i for i, o in enumerate(order)}
        nxt = f.iloc[end : end + 60]
        labels.loc[nxt.index] = [remap[int(c)] for c in km.predict(sc.transform(nxt))]
    return labels


def hmm_regimes(df: pd.DataFrame, n_states: int = 2, seed: int = 0) -> dict:
    """Gaussian HMM on returns. NOTE: smoothed state probabilities use the whole sample and are
    for DESCRIPTION only; for trading use the filtered (forward) probabilities."""
    from hmmlearn.hmm import GaussianHMM

    r = np.log(df["close"]).diff().dropna()
    X = (r.to_numpy() * 100).reshape(-1, 1)
    m = GaussianHMM(n_components=n_states, covariance_type="full", n_iter=200, random_state=seed).fit(X)
    order = np.argsort(np.sqrt([m.covars_[i][0][0] for i in range(n_states)]))
    states = pd.Series(m.predict(X), index=r.index).map({int(o): i for i, o in enumerate(order)})
    return {"states": states, "means_pct": [float(m.means_[o][0]) for o in order],
            "vols_pct": [float(np.sqrt(m.covars_[o][0][0])) for o in order], "transmat": m.transmat_[np.ix_(order, order)].tolist()}


# ------------------------------------------------------------------ reinforcement learning
def q_learning_trader(df: pd.DataFrame, cost_per_turn: float, train_frac: float = 0.7, episodes: int = 30, alpha: float = 0.1,
                      gamma: float = 0.9, eps: float = 0.1, seed: int = 0) -> dict:
    """Tabular Q-learning: state = (sign of 5-bar return, vol tercile, current position);
    actions = {short, flat, long}; reward = next-bar net return. Trained on the first
    `train_frac` of data, evaluated greedily OOS. A didactic RL baseline - not expected to beat costs."""
    rng = np.random.default_rng(seed)
    f = make_features(df)
    y = make_label(df, 1)
    d = pd.concat([f[["ret_5", "vol_20"]], y.rename("y")], axis=1).dropna()
    s_ret = (np.sign(d["ret_5"]) + 1).astype(int).to_numpy()  # 0,1,2
    vq = d["vol_20"].rank(pct=True).to_numpy()
    s_vol = np.minimum((vq * 3).astype(int), 2)
    yy = d["y"].to_numpy()
    n_tr = int(len(d) * train_frac)
    Q = np.zeros((3, 3, 3, 3))  # ret, vol, pos, action
    acts = np.array([-1.0, 0.0, 1.0])
    for _ in range(episodes):
        pos = 1
        for t in range(n_tr - 1):
            s = (s_ret[t], s_vol[t], pos)
            a = rng.integers(3) if rng.random() < eps else int(np.argmax(Q[s]))
            r = acts[a] * yy[t] - abs(acts[a] - acts[pos]) * cost_per_turn
            s2 = (s_ret[t + 1], s_vol[t + 1], a)
            Q[s + (a,)] += alpha * (r + gamma * Q[s2].max() - Q[s + (a,)])
            pos = a
    pos, rets = 1, []
    for t in range(n_tr, len(d)):
        a = int(np.argmax(Q[(s_ret[t], s_vol[t], pos)]))
        rets.append(acts[a] * yy[t] - abs(acts[a] - acts[pos]) * cost_per_turn)
        pos = a
    r = pd.Series(rets, index=d.index[n_tr:])
    return {"oos_sharpe_net": sharpe_ratio(r, 260), "oos_total_net": float(r.sum()), "n_oos": len(r),
            "verdict": "RETAIN" if sharpe_ratio(r, 260) > 0.5 else "REJECT"}


# ------------------------------------------------------------------ LSTM (optional)
def lstm_available() -> bool:
    try:
        import torch  # noqa: F401

        return True
    except ImportError:
        return False


def evaluate_lstm(df: pd.DataFrame, cost_per_turn: float, seq_len: int = 20, epochs: int = 15, seed: int = 0) -> dict:
    """Small LSTM direction classifier, same purged split and cost logic. Requires torch."""
    if not lstm_available():
        return {"status": "NOT_RUN", "reason": "PyTorch not installed (pip install torch). Implementation present but untested here."}
    import torch
    from torch import nn

    torch.manual_seed(seed)
    f = make_features(df)
    y = make_label(df, 1)
    d = pd.concat([f, y.rename("y")], axis=1).dropna()
    X = ((d.drop(columns="y") - d.drop(columns="y").expanding().mean()) / d.drop(columns="y").expanding().std()).fillna(0).to_numpy(np.float32)
    Y = (d["y"].to_numpy() > 0).astype(np.float32)
    seqs = np.stack([X[i - seq_len : i] for i in range(seq_len, len(X))])
    Ys, yret = Y[seq_len:], d["y"].to_numpy()[seq_len:]
    n_tr = int(len(seqs) * 0.7)

    class Net(nn.Module):
        def __init__(self, k):
            super().__init__()
            self.lstm = nn.LSTM(k, 16, batch_first=True)
            self.head = nn.Linear(16, 1)

        def forward(self, x):
            o, _ = self.lstm(x)
            return self.head(o[:, -1]).squeeze(-1)

    net = Net(X.shape[1])
    opt = torch.optim.Adam(net.parameters(), 1e-3)
    lossf = nn.BCEWithLogitsLoss()
    xt, yt = torch.tensor(seqs[: n_tr - 1]), torch.tensor(Ys[: n_tr - 1])
    for _ in range(epochs):
        for b in range(0, len(xt), 64):
            opt.zero_grad()
            loss = lossf(net(xt[b : b + 64]), yt[b : b + 64])
            loss.backward()
            opt.step()
    with torch.no_grad():
        p = net(torch.tensor(seqs[n_tr:])).numpy()
    pos = np.where(p > 0, 1.0, -1.0)
    r = pos * yret[n_tr:] - np.abs(np.diff(np.r_[pos[0], pos])) * cost_per_turn
    sh = sharpe_ratio(r, 260)
    return {"status": "RUN", "oos_sharpe_net": sh, "n_oos": len(r), "verdict": "RETAIN" if sh > 0.5 else "REJECT"}
