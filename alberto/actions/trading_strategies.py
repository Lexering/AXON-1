"""
Las 15 estrategias del laboratorio de trading de Alberto (solo compra o fuera: nunca en corto ni apalancado).

Cada estrategia recibe velas (DataFrame con open, high, low, close, volume) y devuelve, para cada vela,
1 = estar comprado o 0 = estar fuera. Todo se calcula en local con pandas: no hace falta ninguna API de pago.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


# ───────────── indicadores ─────────────
def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def macd(s: pd.Series, f: int = 12, sl: int = 26, sig: int = 9):
    line = ema(s, f) - ema(s, sl)
    return line, ema(line, sig)


def _hold(entry: pd.Series, exit_: pd.Series) -> pd.Series:
    """Convierte señales de entrada/salida en posición (1 desde la entrada hasta la salida)."""
    pos, cur = [], 0
    for e, x in zip(entry.fillna(False).to_numpy(), exit_.fillna(False).to_numpy()):
        if cur == 0 and e:
            cur = 1
        elif cur == 1 and x:
            cur = 0
        pos.append(cur)
    return pd.Series(pos, index=entry.index)


# ───────────── estrategias ─────────────
def sma_cross(df, fast=20, slow=50):
    c = df["close"]
    return (sma(c, fast) > sma(c, slow)).astype(int)


def ema_cross(df, fast=12, slow=26):
    c = df["close"]
    return (ema(c, fast) > ema(c, slow)).astype(int)


def rsi_bounce(df, low=30, high=55):
    r = rsi(df["close"])
    return _hold(r < low, r > high)


def bollinger_revert(df, n=20, k=2.0):
    c = df["close"]
    m, sd = sma(c, n), c.rolling(n).std()
    return _hold(c < m - k * sd, c > m)


def bollinger_breakout(df, n=20, k=2.0):
    c = df["close"]
    m, sd = sma(c, n), c.rolling(n).std()
    return _hold(c > m + k * sd, c < m)


def donchian(df, n_in=20, n_out=10):
    hi = df["high"].rolling(n_in).max().shift(1)
    lo = df["low"].rolling(n_out).min().shift(1)
    return _hold(df["close"] > hi, df["close"] < lo)


def macd_signal(df):
    line, sig = macd(df["close"])
    return (line > sig).astype(int)


def momentum(df, n=24, thr=0.02):
    roc = df["close"].pct_change(n)
    return _hold(roc > thr, roc < 0)


def dip_buyer(df, drop=0.06, n=48, take=0.04):
    """Compra cuando cae un X % desde el máximo reciente y vende al recuperar un Y % sobre la compra."""
    c = df["close"].to_numpy()
    peak = df["high"].rolling(n, min_periods=1).max().to_numpy()
    pos, cur, entry = [], 0, 0.0
    for i in range(len(c)):
        if cur == 0 and c[i] <= peak[i] * (1 - drop):
            cur, entry = 1, c[i]
        elif cur == 1 and (c[i] >= entry * (1 + take) or c[i] <= entry * (1 - 2 * drop)):
            cur = 0
        pos.append(cur)
    return pd.Series(pos, index=df.index)


def supertrend(df, n=10, mult=3.0):
    a = atr(df, n)
    hl2 = (df["high"] + df["low"]) / 2
    up_b, dn_b = (hl2 - mult * a).to_numpy(), (hl2 + mult * a).to_numpy()
    c = df["close"].to_numpy()
    trend, fu, fd = [], np.nan, np.nan
    cur = 0
    for i in range(len(c)):
        if np.isnan(up_b[i]):
            trend.append(0)
            continue
        fu = up_b[i] if np.isnan(fu) or c[i - 1] < fu else max(up_b[i], fu)
        fd = dn_b[i] if np.isnan(fd) or c[i - 1] > fd else min(dn_b[i], fd)
        if c[i] > fd:
            cur = 1
        elif c[i] < fu:
            cur = 0
        trend.append(cur)
    return pd.Series(trend, index=df.index)


def trend_rsi(df):
    """Solo compra a favor de la tendencia grande (SMA 200) cuando hay un retroceso (RSI < 40)."""
    c = df["close"]
    up = c > sma(c, 200)
    r = rsi(c)
    return _hold(up & (r < 40), (~up) | (r > 65))


def stochastic(df, n=14, low=20, high=80):
    lo, hi = df["low"].rolling(n).min(), df["high"].rolling(n).max()
    k = 100 * (df["close"] - lo) / (hi - lo).replace(0, np.nan)
    d = k.rolling(3).mean()
    return _hold((k < low) & (k > d), (k > high) & (k < d))


def keltner_breakout(df, n=20, mult=1.5):
    m = ema(df["close"], n)
    a = atr(df, n)
    return _hold(df["close"] > m + mult * a, df["close"] < m)


def triple_ema(df):
    c = df["close"]
    e1, e2, e3 = ema(c, 9), ema(c, 21), ema(c, 55)
    return ((e1 > e2) & (e2 > e3)).astype(int)


STRATEGIES = {
    "sma_cross": (sma_cross, "Cruce de medias 20/50"),
    "ema_cross": (ema_cross, "Cruce de EMAs 12/26"),
    "rsi_bounce": (rsi_bounce, "Rebote RSI (compra <30, vende >55)"),
    "bollinger_revert": (bollinger_revert, "Bollinger: vuelta a la media"),
    "bollinger_breakout": (bollinger_breakout, "Bollinger: ruptura"),
    "donchian": (donchian, "Ruptura de canal Donchian (tortugas)"),
    "macd": (macd_signal, "MACD"),
    "momentum": (momentum, "Momentum"),
    "dip_buyer": (dip_buyer, "Compra en caídas"),
    "supertrend": (supertrend, "Supertrend"),
    "trend_rsi": (trend_rsi, "Tendencia SMA200 + retroceso RSI"),
    "stochastic": (stochastic, "Estocástico"),
    "keltner": (keltner_breakout, "Ruptura de Keltner"),
    "triple_ema": (triple_ema, "Triple EMA 9/21/55"),
}


def signal(strategy: str, df: pd.DataFrame) -> pd.Series:
    fn = STRATEGIES[strategy][0]
    return fn(df).astype(int)


def backtest(strategy: str, df: pd.DataFrame, fee: float = 0.001) -> dict:
    """Simula la estrategia sobre las velas: entra/sale al cierre de la vela siguiente a la señal."""
    pos = signal(strategy, df).shift(1).fillna(0)
    ret = df["close"].pct_change().fillna(0)
    changes = pos.diff().abs().fillna(0)
    strat = pos * ret - changes * fee
    equity = (1 + strat).cumprod()
    trades = int((pos.diff() == 1).sum())
    # ganadoras: rendimiento de cada operación cerrada
    wins, results, entry_eq = 0, [], None
    for p_prev, p, eq in zip(pos.shift(1).fillna(0), pos, equity):
        if p_prev == 0 and p == 1:
            entry_eq = eq
        elif p_prev == 1 and p == 0 and entry_eq:
            results.append(eq / entry_eq - 1)
            entry_eq = None
    wins = sum(1 for r in results if r > 0)
    dd = (equity / equity.cummax() - 1).min()
    bh = df["close"].iloc[-1] / df["close"].iloc[0] - 1
    return {"return_pct": round(float(equity.iloc[-1] - 1) * 100, 2), "buy_hold_pct": round(float(bh) * 100, 2),
            "trades": trades, "win_rate": round(100 * wins / len(results), 1) if results else None,
            "max_drawdown_pct": round(float(dd) * 100, 2), "bars": len(df)}
