"""
IBKR Copy Trading System — 主入口
Discord selfbot 监听 → 解析 → 风控 → IBKR下单
"""

import asyncio
import logging
import yaml
from pathlib import Path

from discord_selfbot import DiscordSelfBot
from signal_parser   import SignalParser
from ibkr_trader     import IBKRTrader, IBKRConfig
from risk_manager    import RiskManager, RiskConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler("../logs/copytrade.log"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("main")


def load_config(path: str = "../config/config.yaml") -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


async def main():
    cfg = load_config()

    # ── 初始化模块 ────────────────────────────────────────────
    parser   = SignalParser()

    ibkr_cfg = IBKRConfig(**{
        k: v for k, v in cfg.get("ibkr", {}).items()
        if k in IBKRConfig.__dataclass_fields__
    })
    risk_cfg = RiskConfig(**{
        k: v for k, v in cfg.get("risk", {}).items()
        if k in RiskConfig.__dataclass_fields__
    })

    trader   = IBKRTrader(ibkr_cfg)
    risk_mgr = RiskManager(risk_cfg)

    # ── 连接 IBKR ────────────────────────────────────────────
    log.info("连接 IBKR TWS/Gateway...")
    await trader.connect()
    log.info("IBKR 连接成功")

    # ── 信号回调 ──────────────────────────────────────────────
    async def on_signal(raw: str):
        log.info(f"原始信号:\n{raw}\n")

        signal = parser.parse(raw)
        if not signal:
            log.warning("解析失败，跳过")
            return

        approved, reason = await risk_mgr.check(signal, trader)
        if not approved:
            log.warning(f"风控拒绝: {reason}")
            return

        for trade in signal.trades:
            try:
                oid = await trader.execute(trade, signal.portfolio_value)
                log.info(f"✅ 下单成功 {trade.symbol} order={oid}")
            except Exception as e:
                log.error(f"❌ 下单失败 {trade.symbol}: {e}")

    # ── 启动 selfbot 监听 ─────────────────────────────────────
    discord_cfg = cfg["discord"]
    bot = DiscordSelfBot(
        token       = discord_cfg["token"],        # 你的账号 Token
        channel_ids = [int(x) for x in discord_cfg["channel_ids"]],
        callback    = on_signal,
    )

    log.info("启动 Discord 监听...")
    await bot.start()


if __name__ == "__main__":
    asyncio.run(main())
