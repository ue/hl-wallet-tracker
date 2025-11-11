from __future__ import annotations

import os
from enum import Enum
from typing import Any, Dict

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Network(str, Enum):
    MAINNET = "mainnet"
    TESTNET = "testnet"

    @property
    def api_url(self) -> str:
        from hyperliquid.utils import constants

        if self is Network.MAINNET:
            return constants.MAINNET_API_URL
        return constants.TESTNET_API_URL


class Settings(BaseModel):
    default_network: Network = Field(default=Network.MAINNET, alias="hyperliquid_network")
    poll_interval_seconds: float = Field(default=15.0, ge=2.0, le=300.0)
    pnl_change_threshold: float = Field(default=5.0, ge=0.0)
    max_event_history: int = Field(default=200, ge=1, le=1000)
    log_level: str = Field(default="INFO")

    model_config = ConfigDict(populate_by_name=True, use_enum_values=True)

    @field_validator("log_level")
    def _upper_log_level(cls, value: str) -> str:
        return value.upper()

    @classmethod
    def from_env(cls) -> "Settings":
        raw: Dict[str, Any] = {}

        network = os.getenv("HYPERLIQUID_NETWORK")
        if network:
            raw["hyperliquid_network"] = network.lower()

        poll_interval = os.getenv("POLL_INTERVAL_SECONDS")
        if poll_interval:
            raw["poll_interval_seconds"] = poll_interval

        pnl_threshold = os.getenv("PNL_CHANGE_THRESHOLD")
        if pnl_threshold:
            raw["pnl_change_threshold"] = pnl_threshold

        max_events = os.getenv("MAX_EVENT_HISTORY")
        if max_events:
            raw["max_event_history"] = max_events

        log_level = os.getenv("LOG_LEVEL")
        if log_level:
            raw["log_level"] = log_level

        return cls.model_validate(raw)


settings = Settings.from_env()

