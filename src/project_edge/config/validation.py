"""Typed, validated configuration models."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PortfolioConfig(_Strict):
    initial_capital: float = Field(gt=0)
    max_positions: int = Field(gt=0)
    risk_per_trade: float = Field(gt=0, lt=1)
    max_aggregate_risk: float = Field(gt=0, lt=1)
    max_stock_weight: float = Field(gt=0, le=1)
    max_sector_weight: float = Field(gt=0, le=1)


class StrategyConfig(_Strict):
    ema_period: int = Field(gt=1)
    ema_slope_lookback: int = Field(gt=0)
    atr_period: int = Field(gt=1)
    breakout_lookback: int = Field(gt=0)
    initial_stop_atr: float = Field(gt=0)
    trailing_stop_atr: float = Field(gt=0)
    max_entry_gap_atr: float = Field(ge=0)
    max_holding_sessions: int = Field(gt=0)
    min_median_traded_value: float = Field(ge=0)
    liquidity_lookback: int = Field(gt=0)
    max_participation: float = Field(gt=0, le=1)
    order_expiry_sessions: int = Field(ge=1)
    regime_filter: bool = False

    @property
    def warmup_sessions(self) -> int:
        return max(self.ema_period + self.ema_slope_lookback, self.breakout_lookback + 1,
                   self.atr_period + 1, self.liquidity_lookback)


class ExecutionConfig(_Strict):
    slippage_bps: float = Field(ge=0)
    cost_multiplier: float = Field(gt=0)
    cost_profile: str


class Partition(_Strict):
    name: str
    start: date
    end: date | None = None


class WalkForward(_Strict):
    train_months: int = Field(gt=0)
    test_months: int = Field(gt=0)
    step_months: int = Field(gt=0)


class PeriodsConfig(_Strict):
    evaluation_start: date
    evaluation_end: date | None = None
    partitions: list[Partition]
    walk_forward: WalkForward

    @model_validator(mode="after")
    def _chronological(self) -> PeriodsConfig:
        prev_end = None
        for p in self.partitions:
            if p.end is not None and p.end < p.start:
                raise ValueError(f"partition {p.name} ends before it starts")
            if prev_end is not None and p.start <= prev_end:
                raise ValueError(f"partition {p.name} overlaps the previous partition")
            prev_end = p.end
        return self


class AnalyticsConfig(_Strict):
    risk_free_rate: float
    periods_per_year: int = Field(gt=0)


class MarketHours(_Strict):
    timezone: str
    start: str
    end: str
    weekdays: list[int]


class ProjectConfig(_Strict):
    universe_index: str
    benchmark_tri: str
    regime_index: str
    portfolio: PortfolioConfig
    strategy: StrategyConfig
    execution: ExecutionConfig
    periods: PeriodsConfig
    analytics: AnalyticsConfig
    market_hours: MarketHours


class ExperimentFile(_Strict):
    experiment_id: str
    hypothesis: str
    overrides: dict = Field(default_factory=dict)


# EDGE-001 has fixed parameters (spec §0 rule 10, §12). Only the regime filter differs between A and B.
EDGE_001_ALLOWED_OVERRIDES = {("strategy", "regime_filter")}


class ExperimentConfig(_Strict):
    experiment_id: str
    hypothesis: str
    universe_index: str
    benchmark_tri: str
    regime_index: str
    portfolio: PortfolioConfig
    strategy: StrategyConfig
    execution: ExecutionConfig
    periods: PeriodsConfig
    analytics: AnalyticsConfig
