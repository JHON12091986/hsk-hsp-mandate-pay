from datetime import datetime, timedelta, timezone
import os
import re
from uuid import uuid4
from fastapi import FastAPI, HTTPException
import httpx
from pydantic import BaseModel, Field

app = FastAPI(
    title="HSK HSP Mandate Pay Pro",
    description="Agent-to-agent Payment Mandate & HSP Gateway settlement orchestrator",
    version="0.3.0",
)

HSK_ENV = os.getenv("HSK_ENV", "testnet")
HSK_RPC_URL = os.getenv("HSK_RPC_URL", "https://testnet.hsk.xyz")
HSK_CHAIN_ID = int(os.getenv("HSK_CHAIN_ID", "133"))
HSP_GATEWAY_URL = os.getenv("HSP_GATEWAY_URL", "https://hsp-gateway.example.com")


class MandateCreateRequest(BaseModel):
    payer_agent: str = Field(min_length=2)
    payee_agent: str = Field(min_length=2)
    max_amount: float = Field(gt=0)
    per_tx_cap: float | None = Field(default=None, gt=0)
    expires_in_minutes: int = Field(default=60, gt=0, le=10080)
    currency: str = Field(default="USDT", min_length=2)
    task_ref: str = Field(min_length=2)
    terms_hash: str | None = Field(default=None)


class SettleMandateRequest(BaseModel):
    mandate_id: str
    amount: float = Field(gt=0)
    signature_ref: str = Field(min_length=6)
    idempotency_key: str = Field(min_length=4)


MANDATES: dict[str, dict] = {}
SETTLEMENTS: dict[str, dict] = {}
USED_IDEMPOTENCY_KEYS: dict[str, str] = {}


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "hsk-hsp-mandate-pay",
        "version": "0.3.0",
        "network": {
            "env": HSK_ENV,
            "chain_id": HSK_CHAIN_ID,
            "rpc_url": HSK_RPC_URL,
            "hsp_gateway_url": HSP_GATEWAY_URL,
        },
        "mandates_count": len(MANDATES),
        "settlements_count": len(SETTLEMENTS),
    }


@app.get("/chain/status")
def chain_status():
    payload = {"jsonrpc": "2.0", "method": "eth_blockNumber", "params": [], "id": 1}
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.post(HSK_RPC_URL, json=payload)
            resp.raise_for_status()
            data = resp.json()
            hex_block = data.get("result")
            block_num = int(hex_block, 16) if isinstance(hex_block, str) and hex_block.startswith("0x") else None
            return {
                "reachable": block_num is not None,
                "env": HSK_ENV,
                "chain_id": HSK_CHAIN_ID,
                "rpc_url": HSK_RPC_URL,
                "latest_block": block_num,
            }
    except Exception as exc:
        return {
            "reachable": False,
            "env": HSK_ENV,
            "chain_id": HSK_CHAIN_ID,
            "rpc_url": HSK_RPC_URL,
            "error": str(exc),
        }


@app.post("/mandates")
def create_mandate(req: MandateCreateRequest):
    per_tx = req.per_tx_cap if req.per_tx_cap is not None else req.max_amount
    if per_tx > req.max_amount:
        raise HTTPException(status_code=400, detail="per_tx_cap cannot exceed max_amount")

    now = datetime.now(timezone.utc)
    mandate_id = f"mnd_{uuid4().hex[:10]}"
    record = {
        "mandate_id": mandate_id,
        "payer_agent": req.payer_agent,
        "payee_agent": req.payee_agent,
        "max_amount": req.max_amount,
        "per_tx_cap": per_tx,
        "spent_amount": 0.0,
        "currency": req.currency,
        "task_ref": req.task_ref,
        "terms_hash": req.terms_hash or f"0x{uuid4().hex[:24]}",
        "status": "ACTIVE",
        "created_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=req.expires_in_minutes)).isoformat(),
    }
    MANDATES[mandate_id] = record
    return record


@app.get("/mandates/{mandate_id}")
def get_mandate(mandate_id: str):
    mandate = MANDATES.get(mandate_id)
    if not mandate:
        raise HTTPException(status_code=404, detail="Mandate not found")
    return mandate


@app.post("/mandates/{mandate_id}/revoke")
def revoke_mandate(mandate_id: str):
    mandate = MANDATES.get(mandate_id)
    if not mandate:
        raise HTTPException(status_code=404, detail="Mandate not found")
    mandate["status"] = "REVOKED"
    mandate["revoked_at"] = datetime.now(timezone.utc).isoformat()
    return {"message": "Mandate revoked immediately", "mandate": mandate}


@app.post("/settlements/hsp")
def settle_via_hsp(req: SettleMandateRequest):
    if req.idempotency_key in USED_IDEMPOTENCY_KEYS:
        existing_id = USED_IDEMPOTENCY_KEYS[req.idempotency_key]
        return {
            "idempotent_replay": True,
            "mandate": MANDATES[SETTLEMENTS[existing_id]["mandate_id"]],
            "receipt": SETTLEMENTS[existing_id],
        }

    if not re.match(r"^(0x[a-fA-F0-9]{6,}|sig_[A-Za-z0-9_-]{4,})$", req.signature_ref):
        raise HTTPException(status_code=400, detail="Invalid wallet signature format")

    mandate = MANDATES.get(req.mandate_id)
    if not mandate:
        raise HTTPException(status_code=404, detail="Mandate not found")
    if mandate["status"] != "ACTIVE":
        raise HTTPException(status_code=400, detail=f"Mandate status is {mandate['status']}")

    expires_at = datetime.fromisoformat(mandate["expires_at"])
    if datetime.now(timezone.utc) > expires_at:
        mandate["status"] = "EXPIRED"
        raise HTTPException(status_code=400, detail="Mandate has expired")

    if req.amount > mandate["per_tx_cap"]:
        raise HTTPException(
            status_code=400,
            detail=f"Amount {req.amount} exceeds per_tx_cap {mandate['per_tx_cap']}",
        )

    remaining = round(mandate["max_amount"] - mandate["spent_amount"], 8)
    if req.amount > remaining:
        raise HTTPException(
            status_code=400,
            detail=f"Requested amount {req.amount} exceeds remaining mandate cap {remaining}",
        )

    mandate["spent_amount"] = round(mandate["spent_amount"] + req.amount, 8)
    settlement_id = f"hsp_tx_{uuid4().hex[:10]}"
    receipt = {
        "settlement_id": settlement_id,
        "mandate_id": req.mandate_id,
        "payer_agent": mandate["payer_agent"],
        "payee_agent": mandate["payee_agent"],
        "amount": req.amount,
        "currency": mandate["currency"],
        "signature_ref": req.signature_ref,
        "idempotency_key": req.idempotency_key,
        "gateway_url": HSP_GATEWAY_URL,
        "network": f"hsk-{HSK_ENV}:{HSK_CHAIN_ID}",
        "status": "VERIFIED_SETTLED",
        "settled_at": datetime.now(timezone.utc).isoformat(),
    }
    SETTLEMENTS[settlement_id] = receipt
    USED_IDEMPOTENCY_KEYS[req.idempotency_key] = settlement_id
    return {"idempotent_replay": False, "mandate": mandate, "receipt": receipt}


@app.get("/audit/{settlement_id}")
def audit_settlement(settlement_id: str):
    receipt = SETTLEMENTS.get(settlement_id)
    if not receipt:
        raise HTTPException(status_code=404, detail="Settlement not found")
    mandate = MANDATES.get(receipt["mandate_id"])
    return {"receipt": receipt, "mandate": mandate}


@app.get("/settlements")
def list_settlements():
    return {"count": len(SETTLEMENTS), "items": list(SETTLEMENTS.values())}
