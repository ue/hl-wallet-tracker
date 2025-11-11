from __future__ import annotations

import asyncio
from typing import Any, Dict

from hyperliquid.info import Info

from .config import Network


class HyperliquidClient:
    """Async-friendly wrapper around the synchronous Hyperliquid Info client."""

    def __init__(self, network: Network) -> None:
        self.network = network
        self._info = Info(base_url=network.api_url, skip_ws=True)

    async def user_state(self, address: str) -> Any:
        return await asyncio.to_thread(self._info.user_state, address)

    async def user_fills(self, address: str) -> Any:
        return await asyncio.to_thread(self._info.user_fills, address)

    async def spot_user_state(self, address: str) -> Any:
        return await asyncio.to_thread(self._info.spot_user_state, address)

    async def all_mids(self) -> Dict[str, Any]:
        return await asyncio.to_thread(self._info.all_mids)

