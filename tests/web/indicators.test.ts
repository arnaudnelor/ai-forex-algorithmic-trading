// Parity: the chart's TypeScript indicators must equal the Python research engine's values.
import { describe, expect, it } from "vitest";
import fx from "./fixtures/indicators_eurusd.json";
import { atr, bollinger, ema, macd, rsi, sma, vwap } from "../../platforms/p6_terminal/frontend/src/indicators";

const close = fx.close as number[], high = fx.high as number[], low = fx.low as number[];
function same(a: (number | null)[], b: (number | null)[], tol = 1e-9) {
  expect(a.length).toBe(b.length);
  let compared = 0;
  for (let i = 0; i < a.length; i++) {
    if (b[i] == null) { expect(a[i]).toBeNull(); continue; }
    expect(a[i]).not.toBeNull();
    expect(Math.abs((a[i] as number) - (b[i] as number))).toBeLessThan(tol * Math.max(1, Math.abs(b[i] as number)));
    compared++;
  }
  expect(compared).toBeGreaterThan(200);
}

describe("indicator parity with Python (real EURUSD data)", () => {
  it("SMA", () => same(sma(close, 20), fx.sma20));
  it("EMA", () => same(ema(close, 20), fx.ema20));
  it("RSI (Wilder)", () => same(rsi(close, 14), fx.rsi14, 1e-7));
  it("ATR (Wilder)", () => same(atr(high, low, close, 14), fx.atr14, 1e-9));
  it("Bollinger upper", () => same(bollinger(close, 20, 2).upper, fx.bb_upper));
  it("MACD", () => {
    const m = macd(close);
    same(m.line, fx.macd);
    same(m.signal, fx.macd_signal);
    same(m.hist, fx.macd_hist);
  });
  it("VWAP resets daily and needs volume", () => {
    const t = [0, 3600, 86400, 90000];
    const v = vwap(t, [2, 4, 10, 10], [0, 2, 8, 8], [1, 3, 9, 9], [1, 1, 1, null]);
    expect(v[1]).toBeCloseTo(2, 9); // ((1+3)/2)
    expect(v[2]).toBeCloseTo(9, 9); // new day
    expect(v[3]).toBeCloseTo(9, 9); // no volume -> carries session value
    expect(vwap([0], [1], [1], [1], [null])[0]).toBeNull();
  });
});
