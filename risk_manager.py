"""
风险控制模块
在每笔交易执行前做多维度检查
"""

import logging
from dataclasses import dataclass
from typing import Tuple

from signal_parser import PortfolioSignal, TradeSignal, Action

log = logging.getLogger("risk")


@dataclass
class RiskConfig:
    # 是否启用
    enabled: bool = True

    # 允许跟单的交易员白名单（空=全部允许）
    allowed_traders: list = None

    # 账户净值最大单笔下单比例（0~1）
    max_position_pct: float = 0.35

    # 单日最大亏损触发熔断（相对账户净值）
    daily_loss_limit_pct: float = 0.05   # 5%

    # 信号价格与实时价差超过此比例则拒绝（防陈旧信号）
    max_price_drift_pct: float = 0.03    # 3%

    # 同一 symbol 连续信号最小间隔（秒）
    min_signal_interval_sec: int = 30


class RiskManager:
    def __init__(self, cfg: RiskConfig):
        self.cfg = cfg
        self._last_signal_ts: dict[str, float] = {}   # symbol → epoch
        self._daily_pnl: float = 0.0

    async def check(
        self,
        signal: PortfolioSignal,
        trader,          # IBKRTrader instance（用于查账户/持仓）
    ) -> Tuple[bool, str]:
        """
        返回 (approved: bool, reason: str)
        """
        if not self.cfg.enabled:
            return True, "风控已禁用"

        # 1. 交易员白名单
        if self.cfg.allowed_traders:
            if signal.trader not in self.cfg.allowed_traders:
                return False, f"交易员 [{signal.trader}] 不在白名单"

        # 2. 日亏损熔断
        nav = await trader.get_net_liquidation()
        if self._daily_pnl / nav < -self.cfg.daily_loss_limit_pct:
            return False, f"日亏损熔断: {self._daily_pnl/nav*100:.1f}%"

        # 3. 逐笔检查
        for trade in signal.trades:
            ok, reason = await self._check_trade(trade, nav, trader)
            if not ok:
                return False, f"{trade.symbol}: {reason}"

        return True, "通过"

    async def _check_trade(
        self, trade: TradeSignal, nav: float, trader
    ) -> Tuple[bool, str]:

        # 仓位上限
        if trade.target_pct / 100.0 > self.cfg.max_position_pct:
            return False, (
                f"目标仓位 {trade.target_pct}% 超过上限 "
                f"{self.cfg.max_position_pct*100:.0f}%"
            )

        # 价格漂移检测（仅在有参考价时）
        if trade.ref_price:
            try:
                from ib_insync import Stock
                contract = Stock(trade.symbol, "SMART", "USD")
                await trader.ib.qualifyContractsAsync(contract)
                live_price = await trader._get_last_price(contract)
                if live_price:
                    drift = abs(live_price - trade.ref_price) / trade.ref_price
                    if drift > self.cfg.max_price_drift_pct:
                        return False, (
                            f"价格漂移 {drift*100:.1f}% 超过 "
                            f"{self.cfg.max_price_drift_pct*100:.0f}%，"
                            f"信号价={trade.ref_price} 实时={live_price:.2f}"
                        )
            except Exception as e:
                log.warning(f"价格漂移检测失败（忽略）: {e}")

        return True, "ok"

    def record_pnl(self, pnl_delta: float):
        """由外部在成交后更新当日盈亏"""
        self._daily_pnl += pnl_delta

    def reset_daily(self):
        """每天0点重置"""
        self._daily_pnl = 0.0
        log.info("日亏损计数已重置")
