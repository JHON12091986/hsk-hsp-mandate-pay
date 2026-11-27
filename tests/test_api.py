from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_mandate_settlement_idempotency_revoke_and_audit():
    m = client.post("/mandates", json={
        "payer_agent": "agent-buyer",
        "payee_agent": "agent-seller",
        "max_amount": 50.0,
        "per_tx_cap": 25.0,
        "expires_in_minutes": 30,
        "currency": "USDT",
        "task_ref": "task-001",
    })
    assert m.status_code == 200
    mandate_id = m.json()["mandate_id"]

    payload = {
        "mandate_id": mandate_id,
        "amount": 15.5,
        "signature_ref": "0xabcdef123456",
        "idempotency_key": "idem-001",
    }
    s1 = client.post("/settlements/hsp", json=payload)
    assert s1.status_code == 200
    assert s1.json()["idempotent_replay"] is False
    settlement_id = s1.json()["receipt"]["settlement_id"]

    s2 = client.post("/settlements/hsp", json=payload)
    assert s2.status_code == 200
    assert s2.json()["idempotent_replay"] is True

    aud = client.get(f"/audit/{settlement_id}")
    assert aud.status_code == 200
    assert aud.json()["receipt"]["status"] == "VERIFIED_SETTLED"

    rev = client.post(f"/mandates/{mandate_id}/revoke")
    assert rev.status_code == 200
    assert rev.json()["mandate"]["status"] == "REVOKED"
