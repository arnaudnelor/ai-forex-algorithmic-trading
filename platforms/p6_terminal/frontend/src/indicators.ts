// Technical indicators for the chart. Definitions match the Python core (qcore.indicators) so the
// terminal and the research engine agree: verified by tests against values computed in Python.
export type Num = number | null;

export function sma(x: number[], n: number): Num[] {
  const out: Num[] = new Array(x.length).fill(null);
  let s = 0;
  for (let i = 0; i < x.length; i++) {
    s += x[i];
    if (i >= n) s -= x[i - n];
    if (i >= n - 1) out[i] = s / n;
  }
  return out;
}

/** pandas ewm(span=n, adjust=False, min_periods=n): seeded with the first value. */
export function ema(x: number[], n: number, minPeriods = n): Num[] {
  const a = 2 / (n + 1);
  const out: Num[] = new Array(x.length).fill(null);
  let e = NaN;
  for (let i = 0; i < x.length; i++) {
    e = i === 0 ? x[0] : a * x[i] + (1 - a) * e;
    if (i >= minPeriods - 1) out[i] = e;
  }
  return out;
}

/** Wilder smoothing = ewm(alpha=1/n, adjust=False, min_periods=n). */
function wilder(x: number[], n: number, startIdx = 0): Num[] {
  const out: Num[] = new Array(x.length).fill(null);
  let e = NaN;
  let count = 0;
  for (let i = startIdx; i < x.length; i++) {
    e = count === 0 ? x[i] : e + (x[i] - e) / n;
    count++;
    if (count >= n) out[i] = e;
  }
  return out;
}

export function rsi(close: number[], n = 14): Num[] {
  const up: number[] = [0], dn: number[] = [0];
  for (let i = 1; i < close.length; i++) {
    const d = close[i] - close[i - 1];
    up.push(Math.max(d, 0));
    dn.push(Math.max(-d, 0));
  }
  const au = wilder(up, n, 1), ad = wilder(dn, n, 1);
  return close.map((_, i) => {
    const u = au[i], d = ad[i];
    if (u == null || d == null) return null;
    if (d === 0) return 50; // matches qcore: undefined RS -> neutral 50
    return 100 - 100 / (1 + u / d);
  });
}

export function macd(close: number[], fast = 12, slow = 26, signal = 9) {
  const f = ema(close, fast, 1), s = ema(close, slow, 1);
  const line = close.map((_, i) => (f[i] as number) - (s[i] as number));
  const sig = ema(line, signal, 1);
  return { line, signal: sig as number[], hist: line.map((v, i) => v - (sig[i] as number)) };
}

export function bollinger(close: number[], n = 20, k = 2) {
  const mid = sma(close, n);
  const upper: Num[] = [], lower: Num[] = [];
  for (let i = 0; i < close.length; i++) {
    if (mid[i] == null) {
      upper.push(null);
      lower.push(null);
      continue;
    }
    let v = 0;
    for (let j = i - n + 1; j <= i; j++) v += (close[j] - (mid[i] as number)) ** 2;
    const sd = Math.sqrt(v / n); // population sd (ddof=0), as in qcore.bollinger_z
    upper.push((mid[i] as number) + k * sd);
    lower.push((mid[i] as number) - k * sd);
  }
  return { mid, upper, lower };
}

export function atr(high: number[], low: number[], close: number[], n = 14): Num[] {
  const tr = high.map((h, i) => (i === 0 ? h - low[i] : Math.max(h - low[i], Math.abs(h - close[i - 1]), Math.abs(low[i] - close[i - 1]))));
  return wilder(tr, n);
}

/** Session VWAP, reset every UTC day. Requires volume; returns nulls when volume is missing. */
export function vwap(time: number[], high: number[], low: number[], close: number[], volume: (number | null)[]): Num[] {
  const out: Num[] = [];
  let day = -1, pv = 0, vv = 0;
  for (let i = 0; i < close.length; i++) {
    const d = Math.floor(time[i] / 86400);
    if (d !== day) {
      day = d;
      pv = 0;
      vv = 0;
    }
    const v = volume[i];
    if (v == null || v <= 0) {
      out.push(vv > 0 ? pv / vv : null);
      continue;
    }
    pv += ((high[i] + low[i] + close[i]) / 3) * v;
    vv += v;
    out.push(pv / vv);
  }
  return out;
}
