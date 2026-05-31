"""
解析Discord跟单信号，支持多交易员、多种操作关键词

已知格式：
  买入 `HOOD`       | 仓位：12.7% → 23.6%  | 成交价：91.6
  卖出 `ORCL`       | 仓位：30.3% → 19.9%  | 成交价：219.6
  新增买入 `HOOD`   | 仓位：0.0%  → 30.1%  | 成交价：92.3
  清仓卖出 `NBIS`   | 仓位：28.9% → 0.0%   | 成交价：无
  减仓卖出 `XXX`    | 仓位：20.0% → 10.0%  | 成交价：50.0
"""

import re
import logging
from dataclasses import dataclass, field
from typing import Optional
from enum import Enum

log = logging.getLogger("parser")


class Action(str, Enum):
    BUY        = "BUY"        # 加仓 / 新增买入
    SELL       = "SELL"       # 减仓卖出
    CLOSE      = "CLOSE"      # 清仓卖出（target_pct == 0）


@dataclass
class TradeSignal:
    symbol:     str
    action:     Action
    prev_pct:   float           # 变动前仓位占比 %
    target_pct: float           # 变动后仓位占比 %
    ref_price:  Optional[float] # 参考价；None = 用市价单


@dataclass
class PortfolioSignal:
    trader:         str                   # 交易员名称，如 "猫猫王"
    timestamp:      str
    monthly_return: Optional[float]
    total_return:   Optional[float]
    trades:         list[TradeSignal]     = field(default_factory=list)
    holdings:       dict[str, dict]       = field(default_factory=dict)
    portfolio_value: float                = 0.0   # 由外部注入（IBKR账户净值）


class SignalParser:

    # ── 交易员名称：[猫猫王] / [18倍佬]
    _TRADER_RE = re.compile(r"\[(.+?)\]仓位变动")

    # ── 时间戳
    _TS_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")

    # ── 收益
    _MONTHLY_RE = re.compile(r"月收益：([+-]?[\d.]+)%")
    _TOTAL_RE   = re.compile(r"总收益：([+-]?[\d.]+)%")

    # ── 交易行
    #   关键词：买入 / 新增买入 / 卖出 / 减仓卖出 / 清仓卖出
    #   成交价：数字 或 "无"
    _TRADE_RE = re.compile(
        r"(新增买入|清仓卖出|减仓卖出|买入|卖出)"   # group1: 操作
        r"\s+`([A-Z]+)`"                            # group2: symbol
        r"\s*\|\s*仓位：([\d.]+)%\s*→\s*([\d.]+)%" # group3,4: prev→target
        r"\s*\|\s*成交价：([\d.]+|无)"              # group5: price or "无"
    )

    # ── 持仓明细行
    _HOLDING_RE = re.compile(
        r"\d+\.\s+`([A-Z]+)`"
        r"\s*\|\s*占比：([\d.]+)%"
        r"\s*\|\s*成本：([\d.]+)"
        r"\s*\|\s*盈亏：([+-]?[\d.]+)%"
    )

    # ── 关键词 → Action 映射
    _ACTION_MAP = {
        "买入":     Action.BUY,
        "新增买入": Action.BUY,
        "卖出":     Action.SELL,
        "减仓卖出": Action.SELL,
        "清仓卖出": Action.CLOSE,
    }

    def parse(self, text: str) -> Optional[PortfolioSignal]:
        """解析一条完整的仓位变动消息，返回 PortfolioSignal 或 None"""
        if "仓位变动" not in text:
            return None

        # 交易员
        trader_m = self._TRADER_RE.search(text)
        trader = trader_m.group(1) if trader_m else "unknown"

        # 时间戳
        ts_m = self._TS_RE.search(text)
        timestamp = ts_m.group(0) if ts_m else ""

        # 收益率
        m_ret = self._MONTHLY_RE.search(text)
        t_ret = self._TOTAL_RE.search(text)

        sig = PortfolioSignal(
            trader=trader,
            timestamp=timestamp,
            monthly_return=float(m_ret.group(1)) if m_ret else None,
            total_return=float(t_ret.group(1)) if t_ret else None,
        )

        # 交易信号
        for m in self._TRADE_RE.finditer(text):
            kw, symbol, prev, target, price_str = m.groups()

            action = self._ACTION_MAP.get(kw, Action.BUY)

            # 二次判断：target=0 强制设为 CLOSE
            target_f = float(target)
            if target_f == 0.0 and action != Action.CLOSE:
                action = Action.CLOSE

            ref_price = None if price_str == "无" else float(price_str)

            sig.trades.append(TradeSignal(
                symbol=symbol,
                action=action,
                prev_pct=float(prev),
                target_pct=target_f,
                ref_price=ref_price,
            ))

        # 持仓快照
        for m in self._HOLDING_RE.finditer(text):
            symbol, pct, cost, pnl = m.groups()
            sig.holdings[symbol] = {
                "pct":     float(pct),
                "cost":    float(cost),
                "pnl_pct": float(pnl),
            }

        if not sig.trades:
            log.debug("消息中未找到交易信号")
            return None

        log.info(
            f"[{trader}] {timestamp} | "
            f"{len(sig.trades)} 笔交易, {len(sig.holdings)} 个持仓"
        )
        return sig
