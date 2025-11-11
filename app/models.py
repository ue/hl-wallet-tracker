from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from .config import Network


def _normalize_address(value: str) -> str:
    lowered = value.lower()
    if not lowered.startswith("0x") or len(lowered) != 42:
        raise ValueError("Wallet address must be a 42-character hex string starting with 0x")
    return lowered


class WalletRegistrationRequest(BaseModel):
    address: str = Field(..., description="Hyperliquid wallet address in 0x-prefixed hex format")
    network: Optional[Network] = Field(default=None, description="Network to track. Defaults to service-level setting.")

    @field_validator("address")
    @classmethod
    def _normalize_addr(cls, value: str) -> str:
        return _normalize_address(value)


class WalletResponse(BaseModel):
    address: str
    network: Network
    created_at: datetime
    source: Literal["api", "bootstrap"] = "api"


class WalletEvent(BaseModel):
    event_type: Literal["trade", "position", "pnl", "price"]
    message: str
    timestamp: datetime
    data: Dict[str, Any] = Field(default_factory=dict)


class WalletEventsResponse(BaseModel):
    address: str
    events: list[WalletEvent]


class WalletListResponse(BaseModel):
    wallets: list[WalletResponse]


def _to_float(value: Any) -> Optional[float]:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


class WalletMarginSummary(BaseModel):
    account_value: Optional[float] = None
    total_margin_used: Optional[float] = None
    total_ntl_pos: Optional[float] = None
    total_raw_usd: Optional[float] = None


class WalletPosition(BaseModel):
    coin: str
    size: float
    entry_price: Optional[float] = None
    leverage_type: Optional[str] = None
    leverage_value: Optional[float] = None
    liquidation_price: Optional[float] = None
    return_on_equity: Optional[float] = None
    unrealized_pnl: Optional[float] = None


class WalletStatusResponse(BaseModel):
    address: str
    network: Network
    synced: bool
    last_updated: Optional[datetime] = None
    account_value: Optional[float] = None
    withdrawable: Optional[float] = None
    margin_summary: Optional[WalletMarginSummary] = None
    cross_margin_summary: Optional[WalletMarginSummary] = None
    positions: list[WalletPosition] = Field(default_factory=list)


class PriceAlertRequest(BaseModel):
    coin: str = Field(..., description="Trading pair symbol listed on Hyperliquid, e.g. ETH")
    target_price: float = Field(..., gt=0, description="Target price to trigger the alert.")
    direction: Literal["above", "below"] = Field(default="above", description="Trigger direction relative to target price.")
    network: Optional[Network] = Field(default=None, description="Network to monitor. Defaults to service configuration.")

    @field_validator("coin")
    @classmethod
    def _normalize_coin(cls, value: str) -> str:
        return value.upper()


class PriceAlertResponse(BaseModel):
    id: str
    coin: str
    target_price: float
    direction: Literal["above", "below"]
    network: Network
    created_at: datetime
    triggered: bool
    triggered_at: Optional[datetime] = None
    last_price: Optional[float] = None


class PriceAlertListResponse(BaseModel):
    alerts: list[PriceAlertResponse]

