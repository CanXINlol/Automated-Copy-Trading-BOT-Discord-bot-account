"""
IBKR 下单模块（基于 ib_insync）
支持：市价单 / 限价单（带滑点容忍）、清仓、按比例换算股数
"""

import logging
import math
from typing import Optional
from dataclasses import dataclass

from ib_insync import IB, Stock, MarketOrder, LimitOrder, util

from signal_parser import TradeSignal, Action

log = logging.getLogger("ibkr")


@dataclass
class IBKRConfig:
    host: str  = "127.0.0.1"
    port: int  = 7497          # TWS paper=7497, live=7496 | Gateway paper=4002, live=4001
    client_id: int = 10
    account:   str = ""        # 留空则自动取第一个账户
    # 限价单滑点容忍（相对参考价的比例）
    limit_slip_pct: float = 0.003   # 0.3%
    # 最大单笔下单占账户净值比例（额外保险）
    max_single_order_pct: float = 0.40


class IBKRTrader:
    def __init__(self, cfg: IBKRConfig):
        self.cfg = cfg
        self.ib  = IB()
        self._account = cfg.account

    # ─────────────────────────── 连接 ───────────────────────────

    async def connect(self):
        await self.ib.connectAsync(
            self.cfg.host, self.cfg.port, clientId=self.cfg.client_id
        )
        if not self._account:
            self._account = self.ib.managedAccounts()[0]
        log.info(f"已连接 IBKR，账户: {self._account}")

    async def disconnect(self):
        self.ib.disconnect()

    # ─────────────────────────── 账户信息 ───────────────────────

    async def get_net_liquidation(self) -> float:
        """返回账户净清算价值（USD）"""
        vals = self.ib.accountValues(self._account)
        for v in vals:
            if v.tag == "NetLiquidation" and v.currency == "USD":
                return float(v.value)
        raise RuntimeError("无法获取账户净值")

    async def get_position(self, symbol: str) -> int:
        """返回当前持有股数（空仓返回 0）"""
        for pos in self.ib.positions(self._account):
            if pos.contract.symbol == symbol:
                return int(pos.position)
        return 0

    # ─────────────────────────── 下单核心 ───────────────────────

    async def execute(self, trade: TradeSignal, portfolio_value: float) -> Optional[int]:
        """
        按照信号执行一笔交易。
        portfolio_value: 跟单账户净值（用于换算成股数）
        返回 orderId 或 None（清仓且已无仓位）
        """
        symbol = trade.symbol
        contract = Stock(symbol, "SMART", "USD")
        await self.ib.qualifyContractsAsync(contract)

        nav = portfolio_value  # 账户净值

        # ── 计算目标持仓金额 / 股数
        target_value  = nav * trade.target_pct / 100.0
        current_value = nav * trade.prev_pct   / 100.0
        delta_value   = target_value - current_value   # 正=买, 负=卖

        # 参考价（None 时用实时最新价）
        ref_price = trade.ref_price or await self._get_last_price(contract)
        if not ref_price or ref_price <= 0:
            raise ValueError(f"{symbol}: 无法获取参考价")

        qty = int(math.floor(abs(delta_value) / ref_price))

        if qty == 0:
            log.warning(f"{symbol}: 计算股数为 0，跳过")
            return None

        # ── 安全检查：单笔不超过 max_single_order_pct
        order_value = qty * ref_price
        if order_value / nav > self.cfg.max_single_order_pct:
            safe_qty = int(math.floor(nav * self.cfg.max_single_order_pct / ref_price))
            log.warning(
                f"{symbol}: 原始股数 {qty} 超过安全上限，截断至 {safe_qty}"
            )
            qty = safe_qty

        # ── 清仓：直接按实际持仓股数卖
        if trade.action == Action.CLOSE:
            actual_qty = await self.get_position(symbol)
            if actual_qty <= 0:
                log.info(f"{symbol}: 已无持仓，跳过清仓")
                return None
            qty = actual_qty

        # ── 构造订单
        side = "BUY" if delta_value > 0 else "SELL"
        if trade.action == Action.CLOSE:
            side = "SELL"

        order = self._make_order(side, qty, ref_price, trade.ref_price is None)

        log.info(
            f"下单: {side} {qty} {symbol} @ "
            f"{'MKT' if isinstance(order, MarketOrder) else f'LMT {order.lmtPrice:.2f}'}"
        )

        trade_obj = self.ib.placeOrder(contract, order)
        await self.ib.sleep(1)          # 等待确认
        log.info(f"{symbol} 订单状态: {trade_obj.orderStatus.status}")
        return trade_obj.order.orderId

    # ─────────────────────────── 辅助方法 ───────────────────────

    def _make_order(
        self, side: str, qty: int, ref_price: float, use_market: bool
    ):
        """
        use_market=True  → 市价单（信号中成交价为"无"时）
        use_market=False → 限价单（加一点滑点保证成交）
        """
        if use_market:
            return MarketOrder(side, qty)

        slip = ref_price * self.cfg.limit_slip_pct
        if side == "BUY":
            lmt = round(ref_price + slip, 2)
        else:
            lmt = round(ref_price - slip, 2)
        return LimitOrder(side, qty, lmt)

    async def _get_last_price(self, contract) -> Optional[float]:
        """获取实时最新价"""
        ticker = self.ib.reqMktData(contract, "", False, False)
        await self.ib.sleep(2)
        price = ticker.last or ticker.close
        self.ib.cancelMktData(contract)
        return price
