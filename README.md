# Hyperliquid Wallet Notification API

Track Hyperliquid wallet activity, emit console notifications, and expose a simple HTTP API.

## Overview

This service tracks a set of Hyperliquid wallets and emits notifications when activity occurs. It polls Hyperliquid’s public API for:

- user fills (trades)
- open positions and size changes
- PnL/account value changes
- mid prices (for price alerts)

Notifications are logged to console and to a rotating file; you can later wire them to push (APNs/FCM), webhooks, Slack, etc.

## Features

- Register and deregister wallets to monitor (mainnet or testnet).
- Poll Hyperliquid REST endpoints for fills, open positions, and PnL changes.
- Emit structured console notifications for:
  - New trades (`trade` events)
  - Position opens, updates, and closes (`position` events)
  - Significant account value changes (`pnl` events)
- Configure token price alerts with one-time triggers (`price` events)
- Retrieve the latest notifications over HTTP for integration or inspection.

## Quick Start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m app  # Runs uvicorn with app.main:app
```

The service listens on `http://0.0.0.0:8000` by default.

Health check:

```bash
curl http://localhost:8000/health
```

### Register a Wallet

```bash
curl -X POST http://localhost:8000/wallets \
  -H "Content-Type: application/json" \
  -d '{"address":"0xYOUR_WALLET","network":"mainnet"}'
```

### List Tracked Wallets

```bash
curl http://localhost:8000/wallets
```

### Fetch Wallet Events

```bash
curl http://localhost:8000/wallets/0xyour_wallet/events
```

### Fetch Wallet Status

```bash
curl http://localhost:8000/wallets/0xyour_wallet/status
```

Returns current margin summaries, withdrawable balance, and live positions (with entry price, leverage, ROE, and unrealized PnL).

### Register a Price Alert

```bash
curl -X POST http://localhost:8000/alerts \
  -H "Content-Type: application/json" \
  -d '{"coin":"HYPE","target_price":40.0,"direction":"above","network":"mainnet"}'
```

Alerts trigger once when the mid price crosses the specified threshold in the given direction. Notifications are logged to console (ready for future push integrations).

List or delete alerts:

```bash
curl http://localhost:8000/alerts
curl -X DELETE http://localhost:8000/alerts/{alert_id}
```

### Deregister a Wallet

```bash
curl -X DELETE "http://localhost:8000/wallets/0xyour_wallet?network=mainnet"
```

## Configuration

Environment variables (place in `.env` if desired):

| Variable                | Default       | Description                                                    |
| ----------------------- | ------------- | -------------------------------------------------------------- |
| `HYPERLIQUID_NETWORK`   | `mainnet`     | Default network for new registrations (`mainnet` / `testnet`). |
| `POLL_INTERVAL_SECONDS` | `15`          | How frequently to poll Hyperliquid (seconds).                  |
| `PNL_CHANGE_THRESHOLD`  | `5.0`         | Minimum account value delta (USD) to emit a `pnl` event.       |
| `MAX_EVENT_HISTORY`     | `200`         | Maximum number of events retained per wallet.                  |
| `LOG_LEVEL`             | `INFO`        | Log level for console output.                                  |
| `PORT`                  | `8000`        | HTTP server port.                                              |
| `TRACKER_LOG_PATH`      | `tracker.log` | Log file path for tracker output.                              |

Notifications currently log to the console through Python's logging framework. Future integrations can route notifications to push services.

## API Reference (Summary)

- `GET /health` → `{ "status": "ok" }`
- `GET /wallets` → List wallets being tracked
- `POST /wallets` → Register a wallet `{ address, network? }`
- `DELETE /wallets/{address}?network=...` → Deregister
- `GET /wallets/{address}/events` → Recent events for wallet
- `GET /wallets/{address}/status` → Positions, margin, withdrawable, PnL snapshot
- `GET /alerts` → List price alerts
- `POST /alerts` → Create price alert `{ coin, target_price, direction, network? }`
- `DELETE /alerts/{alert_id}` → Remove price alert

## Architecture

- `app/tracker.py` runs a background poll loop (async) that:
  - fetches user fills, positions, and account value via Hyperliquid SDK
  - detects changes and emits events
  - checks `allMids` for price alerts and fires one-shot alerts
- `app/main.py` exposes FastAPI routes to register wallets and query state
- `app/hyperliquid_client.py` wraps the Hyperliquid SDK with async helpers
- Events are written to console and to `TRACKER_LOG_PATH`

Reference: Hyperliquid public API docs [Hyperliquid API Docs](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api)

## Development Notes

- `app/tracker.py` contains the background poller and event detection logic.
- HTTP routes live in `app/main.py`.
- Hyperliquid SDK interactions are encapsulated by `app/hyperliquid_client.py`.
- Adjust polling thresholds or event handling in `app/config.py`.

## Next Steps

- Persist events in a database for durability.
- Add WebSocket or push notification delivery channels.
- Expand detection logic (funding payments, liquidations, custom alerts).
- Containerize the service for deployment.

## Deployment

- Any platform that runs Python services works: Render, Railway, Fly.io, Heroku, AWS ECS/Fargate, GCP Cloud Run, DigitalOcean Apps.
- Set environment variables in your platform settings, especially `LOG_LEVEL`, `POLL_INTERVAL_SECONDS`, and `PORT`.
- Use a separate worker/service process if you later split API vs poller.

## APNs (Push) Integration (optional)

- Use an APNs provider library (e.g., `apns2`) with a key-based `.p8` file, `TEAM_ID`, and `KEY_ID`.
- When events fire, send pushes to device tokens collected by your client app.
- Start with sandbox while developing.

## License

MIT (or your preferred license). Add a `LICENSE` file before publishing.
