"""
API Key authentication (tiêu chí 6).

Yêu cầu:
  • Client gửi header  X-API-Key: <key>
  • Key phải trùng biến môi trường AGENT_API_KEY
  • Thiếu hoặc sai key → HTTP 401 (không phải 403 hay 422)
"""
import hmac

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from app.config import settings

# auto_error=False: thiếu header thì FastAPI KHÔNG tự trả 403, mà đưa None vào hàm
# → tự quyết định trả 401 cho cả 2 trường hợp thiếu và sai.
# Dùng APIKeyHeader (thay vì Header()) để key hiện trong nút "Authorize" của /docs.
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def verify_api_key(api_key: str | None = Security(api_key_header)) -> str:
    """Dependency cho FastAPI — dùng trong /ask: Depends(verify_api_key). Trả về key hợp lệ."""
    expected = settings.agent_api_key
    # đọc header X-API-Key (gợi ý: fastapi.security.APIKeyHeader),
    # so sánh với settings.agent_api_key; thiếu/sai → raise HTTPException(status_code=401)
    # compare_digest: so sánh thời gian hằng → không đoán được key qua timing attack.
    # `expected` rỗng (quên đặt AGENT_API_KEY) → từ chối hết (fail closed).
    if not api_key or not expected or not hmac.compare_digest(api_key, expected):
        raise HTTPException(
            status_code=401,
            detail="Invalid or missing API key",   # không nói rõ thiếu hay sai → không gợi ý cho attacker
            headers={"WWW-Authenticate": "ApiKey"},
        )
    return api_key
