"""Strategy registry: id -> class. Add a strategy by subclassing a template and registering it here."""
from .breakout import BreakoutTrading, VolatilityBreakout
from .reversion import MeanReversion, PairsTrading, StatisticalArbitrage, VWAPReversion
from .scalping import BollingerScalpReversion, LondonOpenBreakout, MomentumBurstScalp
from .trend import DualMomentum, MovingAverageCrossover, TimeSeriesMomentum, TrendFollowing

STRATEGIES = {
    cls.strategy_id: cls
    for cls in [
        MovingAverageCrossover, DualMomentum, MeanReversion, TrendFollowing, BreakoutTrading, VolatilityBreakout,
        StatisticalArbitrage, PairsTrading, TimeSeriesMomentum, VWAPReversion,
        LondonOpenBreakout, BollingerScalpReversion, MomentumBurstScalp,
    ]
}
CORE_TEN = ["ma_crossover", "dual_momentum", "mean_reversion", "trend_following", "breakout", "volatility_breakout",
            "stat_arb", "pairs_trading", "momentum", "vwap_reversion"]
SCALPING = ["scalp_london_breakout", "scalp_bollinger_reversion", "scalp_momentum_burst"]

__all__ = ["STRATEGIES", "CORE_TEN", "SCALPING"]
