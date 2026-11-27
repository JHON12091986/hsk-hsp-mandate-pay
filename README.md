# HSK HSP Mandate Pay Pro

> **Track 2 — Agent Payments & A2A Settlement · HSK Chain Horizon Hackathon (Seoul)**  
> Programmable agent-to-agent (A2A) payment mandate engine and settlement orchestrator designed for **HSK Chain** and **HSP (HashKey Settlement Platform)**.

---

## Overview

**HSK HSP Mandate Pay Pro** enables autonomous AI agents to pay other agents safely within explicit human/policy boundaries. Payers issue bounded **Payment Mandates** (\max_amount\, \per_tx_cap\, expiration window, and terms hash), while settlements enforce signature format validation, budget limits, expiration checks, idempotency keys, instant revocation, and auditable receipts.

---

## Core Features

* **Bounded Mandate Issuance (\POST /mandates\)**: Creates an \ACTIVE\ payment mandate specifying \payer_agent\, \payee_agent\, total cap (\max_amount\), per-transaction cap (\per_tx_cap\), expiration in minutes (\expires_in_minutes\), currency, task reference, and \	erms_hash\.
* **Idempotent HSP Settlement (\POST /settlements/hsp\)**:
  * Deduplicates retries cleanly via \idempotency_key\ (\idempotent_replay: true\) so network retries never double-charge.
  * Validates wallet signature reference format before settlement.
  * Rejects expired, revoked, or over-cap settlements (\per_tx_cap\ and remaining mandate balance).
  * Updates \spent_amount\ atomically in memory and issues a structured settlement receipt.
* **Immediate Mandate Revocation (\POST /mandates/{mandate_id}/revoke\)**: Marks a mandate \REVOKED\ immediately with a UTC timestamp, halting future settlements.
* **Audit & Settlement Lookup (\GET /audit/{settlement_id}\, \GET /mandates/{mandate_id}\, \GET /settlements\)**: Retrieves full receipt + mandate context for verification and compliance.
* **HSK Chain RPC Telemetry (\GET /chain/status\)**: Checks live HSK Chain JSON-RPC block height.

---

## Project Structure

\\\	ext
hsk-hsp-mandate-pay/
├── app/
│   └── main.py              # FastAPI mandate, idempotency, revocation & HSP settlement API
├── tests/
│   ├── conftest.py          # Pytest sys.path configuration
│   └── test_api.py          # Mandate lifecycle, idempotency, audit & revocation tests
├── scripts/
│   └── demo_flow.ps1        # End-to-end A2A settlement & revocation demo script
├── .env.example             # Environment variable template (never commit .env)
├── .gitignore               # Ignores .venv, .env, caches, logs
└── requirements.txt         # Python dependencies
\\\

---

## Quickstart (Windows PowerShell)

\\\powershell
cd D:\PROYECTOS\hsk-hsp-mandate-pay
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env -ErrorAction SilentlyContinue
python -m pytest -v
uvicorn app.main:app --host 127.0.0.1 --port 8020 --reload
\\\

Open interactive Swagger docs at \http://127.0.0.1:8020/docs\ or run the end-to-end demo script:

\\\powershell
.\scripts\demo_flow.ps1
\\\

---

## Environment Variables (\.env\)

| Variable | Description | Example |
| :--- | :--- | :--- |
| \HSK_ENV\ | Target network mode | \	estnet\ / \mainnet\ |
| \HSK_RPC_URL\ | HSK Chain JSON-RPC endpoint | \https://testnet.hsk.xyz\ |
| \HSK_CHAIN_ID\ | HSK Chain ID | \133\ (testnet) / \177\ (mainnet) |
| \HSP_GATEWAY_URL\ | HSP settlement gateway endpoint | \https://hsp-gateway.example.com\ |
| \HSP_API_KEY\ | Local HSP API credential (never commit) | \eplace_with_local_secret_never_commit\ |
| \DEFAULT_CURRENCY\ | Default settlement asset | \USDT\ |

> **Security Note:** Never commit \.env\, API keys, or private keys to version control.

---

## Hackathon & Roadmap Notes

* Built for the **HSK Chain Horizon Hackathon (Seoul)**.
* Next steps before final submission / demo day: wire official HSP settlement endpoints/signing flow, deploy on **HSK Chain Mainnet**, and record a demo showcasing mandate creation, idempotent settlement, audit lookup, and instant revocation.
