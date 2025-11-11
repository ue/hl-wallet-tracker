from __future__ import annotations

import logging
import os
import sys
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Response, status

from .config import Network, settings
from .models import (
    PriceAlertListResponse,
    PriceAlertRequest,
    PriceAlertResponse,
    WalletEventsResponse,
    WalletListResponse,
    WalletRegistrationRequest,
    WalletResponse,
    WalletStatusResponse,
    _normalize_address,
)
from .tracker import tracker


def configure_logging() -> None:
    log_path = os.getenv("TRACKER_LOG_PATH", "tracker.log")
    handlers: list[logging.Handler] = [
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_path),
    ]
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        handlers=handlers,
        force=True,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    await tracker.start()
    try:
        yield
    finally:
        await tracker.stop()


app = FastAPI(
    title="Hyperliquid Wallet Notification API",
    version="0.1.0",
    summary="Track Hyperliquid wallet activity and emit notifications.",
    lifespan=lifespan,
)


@app.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/wallets", response_model=WalletListResponse, tags=["wallets"])
async def list_wallets() -> WalletListResponse:
    wallets = await tracker.list_wallets()
    return WalletListResponse(wallets=wallets)


@app.post("/wallets", response_model=WalletResponse, tags=["wallets"], status_code=201)
async def register_wallet(request: WalletRegistrationRequest) -> WalletResponse:
    response = await tracker.register_wallet(
        address=request.address,
        network=request.network,
        source="api",
    )
    return response


@app.delete("/wallets/{address}", status_code=status.HTTP_204_NO_CONTENT, tags=["wallets"])
async def deregister_wallet(address: str, network: Optional[Network] = Query(default=None)) -> Response:
    normalized = _normalize_address(address)
    removed = await tracker.deregister_wallet(normalized, network)
    if not removed:
        raise HTTPException(status_code=404, detail="Wallet not tracked")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/wallets/{address}/events", response_model=WalletEventsResponse, tags=["wallets"])
async def wallet_events(address: str, network: Optional[Network] = Query(default=None)) -> WalletEventsResponse:
    normalized = _normalize_address(address)
    events = await tracker.get_events(normalized, network)
    if not events:
        # Determine if wallet exists
        wallets = await tracker.list_wallets()
        exists = any(w.address == normalized and (network is None or w.network == network) for w in wallets)
        if not exists:
            raise HTTPException(status_code=404, detail="Wallet not tracked")
    return WalletEventsResponse(address=normalized, events=events)


@app.get("/wallets/{address}/status", response_model=WalletStatusResponse, tags=["wallets"])
async def wallet_status(address: str, network: Optional[Network] = Query(default=None)) -> WalletStatusResponse:
    normalized = _normalize_address(address)
    status_payload = await tracker.get_status(normalized, network)
    if status_payload is None:
        raise HTTPException(status_code=404, detail="Wallet not tracked")
    return status_payload


@app.get("/alerts", response_model=PriceAlertListResponse, tags=["alerts"])
async def list_price_alerts() -> PriceAlertListResponse:
    alerts = await tracker.list_price_alerts()
    return PriceAlertListResponse(alerts=alerts)


@app.post("/alerts", response_model=PriceAlertResponse, tags=["alerts"], status_code=201)
async def create_price_alert(request: PriceAlertRequest) -> PriceAlertResponse:
    response = await tracker.add_price_alert(
        coin=request.coin,
        target_price=request.target_price,
        direction=request.direction,
        network=request.network,
    )
    return response


@app.delete("/alerts/{alert_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["alerts"])
async def delete_price_alert(alert_id: str) -> Response:
    removed = await tracker.remove_price_alert(alert_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Alert not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)

