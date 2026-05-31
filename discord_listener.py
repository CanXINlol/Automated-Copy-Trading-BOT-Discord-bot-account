"""
Discord 监听模块
监听指定频道的消息，触发回调
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Callable, Awaitable

import discord

log = logging.getLogger("discord")


@dataclass
class DiscordConfig:
    token:       str          # Bot token
    channel_ids: list[int]    # 监听的频道 ID 列表


class DiscordListener(discord.Client):
    def __init__(self, cfg: DiscordConfig, callback: Callable[[str], Awaitable[None]]):
        intents = discord.Intents.default()
        intents.message_content = True   # 需要在 Discord Dev Portal 开启
        super().__init__(intents=intents)

        self.cfg      = cfg
        self.callback = callback

    # ── Discord 事件 ──────────────────────────────────────────

    async def on_ready(self):
        log.info(f"Discord Bot 已登录: {self.user}")
        log.info(f"监听频道 ID: {self.cfg.channel_ids}")

    async def on_message(self, message: discord.Message):
        # 只处理目标频道
        if message.channel.id not in self.cfg.channel_ids:
            return
        # 忽略 Bot 自身消息
        if message.author == self.user:
            return

        content = message.content.strip()
        if not content:
            return

        log.debug(f"收到消息 [{message.channel.name}] {message.author}: {content[:60]}...")

        try:
            await self.callback(content)
        except Exception as e:
            log.error(f"信号处理异常: {e}", exc_info=True)

    # ── 启动 ──────────────────────────────────────────────────

    async def start(self, *args, **kwargs):
        await super().start(self.cfg.token)
