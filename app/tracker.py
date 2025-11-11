from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Literal, Optional
from uuid import uuid4

from .config import Network, Settings, settings
from .hyperliquid_client import HyperliquidClient
from .models import (
    PriceAlertResponse,
    WalletEvent,
    WalletMarginSummary,
    WalletPosition,
    WalletResponse,
    WalletStatusResponse,
    _to_float,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class WalletState:
    address: str
    network: Network
    created_at: datetime
    max_events: int
    source: Literal["api", "bootstrap"] = "api"
    events: Deque[WalletEvent] = field(default_factory=deque)
    last_fill_hashes: Deque[str] = field(default_factory=deque)
    last_fill_hash_set: set[str] = field(default_factory=set)
    last_positions: Dict[str, float] = field(default_factory=dict)
    last_account_value: Optional[float] = None
    initialized: bool = False
    last_user_state: Optional[Dict[str, Any]] = None
    last_polled_at: Optional[datetime] = None

    def append_event(self, event: WalletEvent) -> None:
        if len(self.events) >= self.max_events:
            self.events.popleft()
        self.events.append(event)

    def remember_fill(self, fill_hash: str, max_tracked: int = 200) -> None:
        if fill_hash in self.last_fill_hash_set:
            return
        if len(self.last_fill_hashes) >= max_tracked:
            expired = self.last_fill_hashes.popleft()
            self.last_fill_hash_set.discard(expired)
        self.last_fill_hashes.append(fill_hash)
        self.last_fill_hash_set.add(fill_hash)

    def to_response(self) -> WalletResponse:
        return WalletResponse(address=self.address, network=self.network, created_at=self.created_at, source=self.source)


@dataclass(slots=True)
class PriceAlertState:
    alert_id: str
    coin: str
    target_price: float
    direction: Literal["above", "below"]
    network: Network
    created_at: datetime
    triggered: bool = False
    triggered_at: Optional[datetime] = None
    last_price: Optional[float] = None

    def to_response(self) -> PriceAlertResponse:
        return PriceAlertResponse(
            id=self.alert_id,
            coin=self.coin,
            target_price=self.target_price,
            direction=self.direction,
            network=self.network,
            created_at=self.created_at,
            triggered=self.triggered,
            triggered_at=self.triggered_at,
            last_price=self.last_price,
        )


class WalletTracker:
    def __init__(self, app_settings: Settings) -> None:
        self.settings = app_settings
        self.logger = logging.getLogger("wallet_tracker")
        self._wallets: Dict[str, WalletState] = {}
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task[None]] = None
        self._clients: Dict[Network, HyperliquidClient] = {}
        self._poll_event = asyncio.Event()
        self._price_alerts: Dict[str, PriceAlertState] = {}

    async def start(self) -> None:
        if self._task is None:
            self.logger.info("Starting wallet tracker poller with interval %.1fs", self.settings.poll_interval_seconds)
            self._task = asyncio.create_task(self._poll_loop(), name="wallet-tracker")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def register_wallet(self, address: str, network: Optional[Network], source: str = "api") -> WalletResponse:
        target_network = network or self.settings.default_network
        key = self._make_key(address, target_network)

        async with self._lock:
            state = self._wallets.get(key)
            if state is None:
                state = WalletState(
                    address=address,
                    network=target_network,
                    created_at=_utcnow(),
                    max_events=self.settings.max_event_history,
                    source=source,
                )
                self._wallets[key] = state
                self.logger.info("Registered wallet %s on %s", address, target_network.value)
            else:
                self.logger.debug("Wallet %s on %s already registered", address, target_network.value)

        self._poll_event.set()
        return state.to_response()

    async def deregister_wallet(self, address: str, network: Optional[Network]) -> bool:
        target_network = network or self.settings.default_network
        key = self._make_key(address, target_network)
        async with self._lock:
            if key in self._wallets:
                del self._wallets[key]
                self.logger.info("Removed wallet %s on %s", address, target_network.value)
                return True
        return False

    async def list_wallets(self) -> List[WalletResponse]:
        async with self._lock:
            return [state.to_response() for state in self._wallets.values()]

    async def get_events(self, address: str, network: Optional[Network]) -> List[WalletEvent]:
        target_network = network or self.settings.default_network
        key = self._make_key(address, target_network)
        async with self._lock:
            state = self._wallets.get(key)
            if state is None:
                return []
            return list(state.events)

    async def get_status(self, address: str, network: Optional[Network]) -> Optional[WalletStatusResponse]:
        target_network = network or self.settings.default_network
        key = self._make_key(address, target_network)
        async with self._lock:
            state = self._wallets.get(key)
            if state is None:
                return None
            return self._build_status(state)

    async def add_price_alert(
        self, coin: str, target_price: float, direction: Literal["above", "below"], network: Optional[Network]
    ) -> PriceAlertResponse:
        target_network = network or self.settings.default_network
        alert_id = str(uuid4())
        created_at = _utcnow()
        state = PriceAlertState(
            alert_id=alert_id,
            coin=coin.upper(),
            target_price=target_price,
            direction=direction,
            network=target_network,
            created_at=created_at,
        )
        async with self._lock:
            self._price_alerts[alert_id] = state
        self.logger.info(
            "Registered price alert %s %s %.4f on %s",
            state.coin,
            state.direction,
            state.target_price,
            target_network.value,
        )
        self._poll_event.set()
        return state.to_response()

    async def list_price_alerts(self) -> List[PriceAlertResponse]:
        async with self._lock:
            return [state.to_response() for state in self._price_alerts.values()]

    async def remove_price_alert(self, alert_id: str) -> bool:
        async with self._lock:
            state = self._price_alerts.pop(alert_id, None)
        if state is None:
            return False
        self.logger.info("Removed price alert %s (%s on %s)", alert_id, state.coin, state.network.value)
        return True

    async def _poll_loop(self) -> None:
        try:
            while True:
                await self._poll_event.wait()
                await self._poll_all()
                await asyncio.sleep(self.settings.poll_interval_seconds)
        except asyncio.CancelledError:
            self.logger.info("Wallet tracker poller cancelled")
            raise

    async def _poll_all(self) -> None:
        async with self._lock:
            wallets = list(self._wallets.values())
            has_active_alerts = any(not alert.triggered for alert in self._price_alerts.values())

        if not wallets and not has_active_alerts:
            self._poll_event.clear()
            return

        for state in wallets:
            try:
                client = self._get_client(state.network)
                await self._poll_wallet(client, state)
            except Exception as exc:  # pylint: disable=broad-exception-caught
                self.logger.exception("Failed to poll wallet %s: %s", state.address, exc)

        await self._poll_price_alerts()

    async def _poll_wallet(self, client: HyperliquidClient, state: WalletState) -> None:
        address = state.address
        polled_at = _utcnow()
        user_state, fills = await asyncio.gather(
            client.user_state(address),
            client.user_fills(address),
        )
        state.last_user_state = user_state
        state.last_polled_at = polled_at

        # Normalize positions map
        positions = {}
        for asset in user_state.get("assetPositions", []):
            position = asset.get("position")
            if not position:
                continue
            coin = position.get("coin")
            size = position.get("szi")
            if coin is None or size is None:
                continue
            try:
                positions[coin] = float(size)
            except (TypeError, ValueError):
                continue

        await self._handle_fills(state, fills)
        await self._handle_positions(state, positions)
        await self._handle_pnl(state, user_state)

        if not state.initialized:
            state.initialized = True

    async def _handle_fills(self, state: WalletState, fills: List[Dict[str, object]]) -> None:
        if not fills:
            return

        fills_sorted = sorted(fills, key=lambda item: item.get("time", 0))
        for fill in fills_sorted:
            fill_hash = str(fill.get("hash") or f'{fill.get("oid")}:{fill.get("time")}')
            if fill_hash in state.last_fill_hash_set:
                continue

            event = WalletEvent(
                event_type="trade",
                message=self._format_trade(fill),
                timestamp=_utcnow(),
                data={
                    "coin": fill.get("coin"),
                    "side": fill.get("side"),
                    "size": fill.get("sz"),
                    "price": fill.get("px"),
                    "closedPnl": fill.get("closedPnl"),
                    "hash": fill.get("hash"),
                    "time": fill.get("time"),
                },
            )

            self._emit_event(
                state,
                event if state.initialized else event.model_copy(
                    update={"message": f"[bootstrap] {event.message}"}
                ),
            )
            state.remember_fill(fill_hash)

    async def _handle_positions(self, state: WalletState, positions: Dict[str, float]) -> None:
        previous = state.last_positions
        opened = []
        closed = []
        updated = []

        for coin, size in positions.items():
            prev_size = previous.get(coin, 0.0)
            if abs(size) < 1e-12 and abs(prev_size) < 1e-12:
                continue
            if coin not in previous or abs(prev_size) < 1e-12:
                opened.append((coin, size))
            elif abs(size - prev_size) > 1e-9:
                updated.append((coin, prev_size, size))

        for coin, prev_size in previous.items():
            if coin not in positions or abs(positions[coin]) < 1e-12:
                if abs(prev_size) >= 1e-12:
                    closed.append((coin, prev_size))

        state.last_positions = positions

        for coin, size in opened:
            prefix = "" if state.initialized else "[bootstrap] "
            message = f"{prefix}Opened position {coin} size {size:.4f}"
            self._emit_event(
                state,
                WalletEvent(
                    event_type="position",
                    message=message,
                    timestamp=_utcnow(),
                    data={"coin": coin, "size": size, "action": "opened"},
                ),
            )

        for coin, prev_size, new_size in updated:
            prefix = "" if state.initialized else "[bootstrap] "
            message = f"{prefix}Updated position {coin} size {prev_size:.4f} -> {new_size:.4f}"
            self._emit_event(
                state,
                WalletEvent(
                    event_type="position",
                    message=message,
                    timestamp=_utcnow(),
                    data={"coin": coin, "previous_size": prev_size, "new_size": new_size, "action": "updated"},
                ),
            )

        for coin, size in closed:
            prefix = "" if state.initialized else "[bootstrap] "
            message = f"{prefix}Closed position {coin} size {size:.4f}"
            self._emit_event(
                state,
                WalletEvent(
                    event_type="position",
                    message=message,
                    timestamp=_utcnow(),
                    data={"coin": coin, "size": size, "action": "closed"},
                ),
            )

    async def _handle_pnl(self, state: WalletState, user_state: Dict[str, object]) -> None:
        summary = user_state.get("crossMarginSummary") or user_state.get("marginSummary")
        if not isinstance(summary, dict):
            return

        account_value_raw = summary.get("accountValue")
        try:
            account_value = float(account_value_raw)
        except (TypeError, ValueError):
            return

        previous = state.last_account_value
        state.last_account_value = account_value

        if not state.initialized or previous is None:
            return

        delta = account_value - previous
        if abs(delta) < self.settings.pnl_change_threshold:
            return

        message = f"Account value changed by {delta:.2f} (now {account_value:.2f})"
        self._emit_event(
            state,
            WalletEvent(
                event_type="pnl",
                message=message,
                timestamp=_utcnow(),
                data={"previous": previous, "current": account_value, "delta": delta},
            ),
        )

    def _emit_event(self, state: WalletState, event: WalletEvent) -> None:
        state.append_event(event)
        self.logger.info(
            "[%s][%s] %s - %s",
            state.network.value,
            state.address,
            event.event_type.upper(),
            event.message,
        )

    def _build_status(self, state: WalletState) -> WalletStatusResponse:
        user_state = state.last_user_state or {}
        margin_summary = self._parse_margin_summary(user_state.get("marginSummary"))
        cross_margin_summary = self._parse_margin_summary(user_state.get("crossMarginSummary"))
        account_value = None
        if cross_margin_summary and cross_margin_summary.account_value is not None:
            account_value = cross_margin_summary.account_value
        elif margin_summary and margin_summary.account_value is not None:
            account_value = margin_summary.account_value

        positions = self._build_positions(user_state)
        withdrawable = _to_float(user_state.get("withdrawable"))

        return WalletStatusResponse(
            address=state.address,
            network=state.network,
            synced=state.initialized and bool(user_state),
            last_updated=state.last_polled_at,
            account_value=account_value,
            withdrawable=withdrawable,
            margin_summary=margin_summary,
            cross_margin_summary=cross_margin_summary,
            positions=positions,
        )

    def _parse_margin_summary(self, summary: Any) -> Optional[WalletMarginSummary]:
        if not isinstance(summary, dict):
            return None
        return WalletMarginSummary(
            account_value=_to_float(summary.get("accountValue")),
            total_margin_used=_to_float(summary.get("totalMarginUsed")),
            total_ntl_pos=_to_float(summary.get("totalNtlPos")),
            total_raw_usd=_to_float(summary.get("totalRawUsd")),
        )

    def _build_positions(self, user_state: Dict[str, Any]) -> List[WalletPosition]:
        positions: List[WalletPosition] = []
        for asset in user_state.get("assetPositions", []):
            position = asset.get("position")
            if not isinstance(position, dict):
                continue
            coin = position.get("coin")
            size = _to_float(position.get("szi"))
            if coin is None or size is None:
                continue
            leverage = position.get("leverage") or {}
            positions.append(
                WalletPosition(
                    coin=str(coin),
                    size=size,
                    entry_price=_to_float(position.get("entryPx")),
                    leverage_type=leverage.get("type"),
                    leverage_value=_to_float(leverage.get("value")),
                    liquidation_price=_to_float(position.get("liquidationPx")),
                    return_on_equity=_to_float(position.get("returnOnEquity")),
                    unrealized_pnl=_to_float(position.get("unrealizedPnl")),
                )
            )
        return positions

    def _make_key(self, address: str, network: Network) -> str:
        return f"{network.value}:{address}"

    def _get_client(self, network: Network) -> HyperliquidClient:
        client = self._clients.get(network)
        if client is None:
            client = HyperliquidClient(network)
            self._clients[network] = client
        return client

    @staticmethod
    def _format_trade(fill: Dict[str, object]) -> str:
        side = fill.get("side", "?")
        coin = fill.get("coin", "UNKNOWN")
        size = fill.get("sz")
        price = fill.get("px")
        try:
            size_float = float(size)
            size_str = f"{size_float:.4f}"
        except (TypeError, ValueError):
            size_str = str(size)
        try:
            price_float = float(price)
            price_str = f"{price_float:.2f}"
        except (TypeError, ValueError):
            price_str = str(price)
        return f"Trade {side} {coin} size {size_str} @ {price_str}"

    async def _poll_price_alerts(self) -> None:
        async with self._lock:
            pending = {
                alert_id: alert.network for alert_id, alert in self._price_alerts.items() if not alert.triggered
            }

        if not pending:
            return

        alerts_by_network: Dict[Network, List[str]] = {}
        for alert_id, network in pending.items():
            alerts_by_network.setdefault(network, []).append(alert_id)

        for network, alert_ids in alerts_by_network.items():
            client = self._get_client(network)
            try:
                mids = await client.all_mids()
            except Exception as exc:  # pylint: disable=broad-exception-caught
                self.logger.exception("Failed to fetch prices for %s: %s", network.value, exc)
                continue

            for alert_id in alert_ids:
                async with self._lock:
                    state = self._price_alerts.get(alert_id)
                    if state is None or state.triggered:
                        continue
                    price_raw = mids.get(state.coin)
                    if price_raw is None:
                        continue
                    try:
                        price = float(price_raw)
                    except (TypeError, ValueError):
                        continue
                    previous_price = state.last_price
                    should_trigger = self._should_trigger_alert(state, price, previous_price)
                    state.last_price = price
                    trigger_time = None
                    message = None
                    if should_trigger:
                        trigger_time = _utcnow()
                        state.triggered = True
                        state.triggered_at = trigger_time
                        message = self._format_price_alert(state, price)

                if message and trigger_time:
                    event = WalletEvent(
                        event_type="price",
                        message=message,
                        timestamp=trigger_time,
                        data={
                            "coin": state.coin,
                            "price": price,
                            "target": state.target_price,
                            "direction": state.direction,
                            "alert_id": state.alert_id,
                        },
                    )
                    self._emit_price_alert(state, event)

    def _should_trigger_alert(
        self, state: PriceAlertState, price: float, previous_price: Optional[float]
    ) -> bool:
        target = state.target_price
        if state.direction == "above":
            if price < target:
                return False
            if previous_price is None:
                return True
            return previous_price < target
        if price > target:
            return False
        if previous_price is None:
            return True
        return previous_price > target

    def _format_price_alert(self, state: PriceAlertState, price: float) -> str:
        comparator = ">=" if state.direction == "above" else "<="
        return f"{state.coin} price {price:.4f} {comparator} target {state.target_price:.4f}"

    def _emit_price_alert(self, state: PriceAlertState, event: WalletEvent) -> None:
        self.logger.info(
            "[%s][%s] PRICE ALERT - %s",
            state.network.value,
            state.coin,
            event.message,
        )


tracker = WalletTracker(settings)

