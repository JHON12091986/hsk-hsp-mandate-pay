from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import re
from uuid import uuid4
from fastapi import FastAPI, HTTPException
import httpx
from pydantic import BaseModel, Field

app = FastAPI(
    title="HSK HSP Mandate Pay Pro",
    description="AP2-aligned Cart/Payment Mandate & HSP Gateway settlement orchestrator for HSK Chain",
    version="0.4.0",
)

HSK_ENV = os.getenv("HSK_ENV", "testnet")
HSK_RPC_URL = os.getenv("HSK_RPC_URL", "https://testnet.hsk.xyz")
HSK_CHAIN_ID = int(os.getenv("HSK_CHAIN_ID", "133"))
HSP_GATEWAY_URL = os.getenv("HSP_GATEWAY_URL", "https://hsp-gateway.example.com")
HSP_HMAC_SECRET = os.getenv("HSP_HMAC_SECRET", "dev_local_hmac_secret_change_in_prod")


class MandateCreateRequest(BaseModel):
    payer_agent: str = Field(min_length=2)
    payee_agent: str = Field(min_length=2)
    max_amount: float = Field(gt=0)
    per_tx_cap: float | None = Field(default=None, gt=0)
    expires_in_minutes: int = Field(default=120, gt=0, le=525600)
    order_type: str = Field(default="one_time", pattern="^(one_time|reusable)$")
    currency: str = Field(default="USDT", min_length=2)
    task_ref: str = Field(min_length=2)
    cart_mandate_id: str | None = Field(default=None)
    terms_hash: str | None = Field(default=None)
    merchant_authorization: str | None = Field(default=None)


class SettleMandateRequest(BaseModel):
    mandate_id: str
    amount: float = Field(gt=0)
    signature_ref: str = Field(min_length=6)
    idempotency_key: str = Field(min_length=4)
    payment_mandate_id: str | None = Field(default=None)
    request_id: str | None = Field(default=None)


MANDATES: dict[str, dict] = {}
SETTLEMENTS: dict[str, dict] = {}
USED_IDEMPOTENCY_KEYS: dict[str, str] = {}


def _sign_hmac_sha256(payload_dict: dict) -> str:
    canonical = json.dumps(payload_dict, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(HSP_HMAC_SECRET.encode("utf-8"), canonical, hashlib.sha256).hexdigest()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "hsk-hsp-mandate-pay",
        "version": "0.4.0",
        "protocol": "AP2 + HashKey Merchant / HSP",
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
    try:
        with httpx.Client(timeout=5.0) as client:
            r_block = client.post(HSK_RPC_URL, json={"jsonrpc": "2.0", "method": "eth_blockNumber", "params": [], "id": 1})
            r_block.raise_for_status()
            hex_block = r_block.json().get("result")
            block_num = int(hex_block, 16) if isinstance(hex_block, str) and hex_block.startswith("0x") else None

            r_chain = client.post(HSK_RPC_URL, json={"jsonrpc": "2.0", "method": "eth_chainId", "params": [], "id": 2})
            r_chain.raise_for_status()
            hex_chain = r_chain.json().get("result")
            rpc_chain_id = int(hex_chain, 16) if isinstance(hex_chain, str) and hex_chain.startswith("0x") else None

            return {
                "reachable": block_num is not None,
                "env": HSK_ENV,
                "configured_chain_id": HSK_CHAIN_ID,
                "rpc_chain_id": rpc_chain_id,
                "chain_id_matches": rpc_chain_id == HSK_CHAIN_ID if rpc_chain_id is not None else False,
                "rpc_url": HSK_RPC_URL,
                "latest_block": block_num,
            }
    except Exception as exc:
        return {
            "reachable": False,
            "env": HSK_ENV,
            "configured_chain_id": HSK_CHAIN_ID,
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
    cart_mandate_id = req.cart_mandate_id or f"cart_{uuid4().hex[:10]}"
    flow_id = f"flow_{uuid4().hex[:10]}"
    payment_request_id = f"payreq_{uuid4().hex[:10]}"

    record = {
        "mandate_id": mandate_id,
        "cart_mandate_id": cart_mandate_id,
        "payment_request_id": payment_request_id,
        "flow_id": flow_id,
        "order_type": req.order_type,
        "payer_agent": req.payer_agent,
        "payee_agent": req.payee_agent,
        "max_amount": req.max_amount,
        "per_tx_cap": per_tx,
        "spent_amount": 0.0,
        "payments_count": 0,
        "currency": req.currency,
        "task_ref": req.task_ref,
        "terms_hash": req.terms_hash or f"0x{uuid4().hex[:24]}",
        "merchant_authorization": req.merchant_authorization or f"jwt_es256k_ref_{uuid4().hex[:12]}",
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

    if mandate["order_type"] == "one_time" and mandate["payments_count"] >= 1:
        raise HTTPException(status_code=400, detail="One-time cart mandate has already been settled")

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
    mandate["payments_count"] += 1

    settlement_id = f"hsp_tx_{uuid4().hex[:10]}"
    payment_mandate_id = req.payment_mandate_id or mandate["payment_request_id"]
    request_id = req.request_id or f"req_{uuid4().hex[:10]}"
    settled_at = datetime.now(timezone.utc).isoformat()

    receipt_core = {
        "settlement_id": settlement_id,
        "mandate_id": req.mandate_id,
        "cart_mandate_id": mandate["cart_mandate_id"],
        "payment_mandate_id": payment_mandate_id,
        "flow_id": mandate["flow_id"],
        "request_id": request_id,
        "payer_agent": mandate["payer_agent"],
        "payee_agent": mandate["payee_agent"],
        "amount": req.amount,
        "currency": mandate["currency"],
        "signature_ref": req.signature_ref,
        "idempotency_key": req.idempotency_key,
        "gateway_url": HSP_GATEWAY_URL,
        "network": f"hsk-{HSK_ENV}:{HSK_CHAIN_ID}",
        "status": "VERIFIED_SETTLED",
        "settled_at": settled_at,
    }
    receipt = {
        **receipt_core,
        "hmac_sha256_sig": _sign_hmac_sha256(receipt_core),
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
