# HSK HSP Mandate Pay Pro (Track 2: Agent Payments & A2A Settlement)

Agent-to-agent payment mandate and settlement orchestrator for **HSK Chain** and **HSP (HashKey Settlement Platform)**.

## Key Capabilities
- **Bounded Payment Mandates (\POST /mandates\)**: Configures payer/payee agents, total cap (\max_amount\), per-transaction cap (\per_tx_cap\), expiry window, and terms hash.
- **Idempotent HSP Settlement (\POST /settlements/hsp\)**: Validates wallet signature format, mandate status & expiration, per-tx and remaining mandate budget, and enforces idempotency keys to prevent double charges.
- **Immediate Revocation & Audit (\POST /mandates/{mandate_id}/revoke\, \GET /audit/{settlement_id}\)**: Instant mandate revocation and full settlement-to-mandate audit trail.

## Quickstart
\\\powershell
cd D:\PROYECTOS\hsk-hsp-mandate-pay
.\.venv\Scripts\Activate.ps1
copy .env.example .env
python -m pytest -v
uvicorn app.main:app --host 127.0.0.1 --port 8020 --reload
\\\
"@ | Set-Content -Path "D:\PROYECTOS\hsk-hsp-mandate-pay\README.md" -Encoding UTF8

# --- Demo Flow Track 2 ---
@"
$base = "http://127.0.0.1:8020"
Write-Host "1. Health & Chain Status" -ForegroundColor Cyan
Invoke-RestMethod "$base/health" | ConvertTo-Json -Depth 4
Invoke-RestMethod "$base/chain/status" | ConvertTo-Json -Depth 4

Write-Host "
2. Create A2A Mandate" -ForegroundColor Cyan
$m = Invoke-RestMethod -Method Post -Uri "$base/mandates" -ContentType "application/json" 
  -Body '{"payer_agent":"sentinel-executor","payee_agent":"data-oracle-agent","max_amount":100.0,"per_tx_cap":40.0,"expires_in_minutes":60,"currency":"USDT","task_ref":"hsk-signal-feed-01"}'
$m | ConvertTo-Json -Depth 4

$body = @{
  mandate_id = $m.mandate_id
  amount = 25.0
  signature_ref = "0x9876543210abcdef"
  idempotency_key = "idem-demo-001"
} | ConvertTo-Json

Write-Host "
3. Settle via HSP & Test Idempotent Replay" -ForegroundColor Green
$s1 = Invoke-RestMethod -Method Post -Uri "$base/settlements/hsp" -ContentType "application/json" -Body $body
$s1 | ConvertTo-Json -Depth 4

$s2 = Invoke-RestMethod -Method Post -Uri "$base/settlements/hsp" -ContentType "application/json" -Body $body
"Idempotent replay: $($s2.idempotent_replay)"

Write-Host "
4. Audit Receipt & Revoke Mandate" -ForegroundColor Yellow
Invoke-RestMethod "$base/audit/$($s1.receipt.settlement_id)" | ConvertTo-Json -Depth 4
Invoke-RestMethod -Method Post -Uri "$base/mandates/$($m.mandate_id)/revoke" | ConvertTo-Json -Depth 4
