"""
Production AI Agent — Part 6 Final Project (bản khung)

Hoàn thành các TODO để đạt đủ 12 tiêu chí trong README.md, rồi kiểm tra:
    python check_production_ready.py

Bản khung này chạy được (uvicorn app.main:app) nhưng chưa đạt tiêu chí nào.
"""
import json
import logging
import os
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import redis
from fastapi import Depends, FastAPI, HTTPException, Path, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.auth import verify_api_key
from app.config import settings
from app.cost_guard import check_budget, estimate_tokens, record_cost
from app.history import append_turn, get_history
from app.rate_limiter import check_rate_limit
from app.redis_client import r, redis_healthy
from utils.mock_llm import ask as llm_ask
from utils.mock_llm import ask_stream as llm_ask_stream

# ──────────────────────────────────────────────────────────
# (tiêu chí 10) Structured logging — mỗi dòng log là 1 JSON object
#   {"ts": "...", "lvl": "INFO", "event": "request", "path": "/ask", "status": 200, "ms": 12.3}
# Log JSON thì Railway / Loki / CloudWatch lọc được theo field (vd status=429) thay vì grep chữ.
# ──────────────────────────────────────────────────────────
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "lvl": record.levelname,
            "event": record.getMessage(),
            "pid": record.process,            # biết worker nào ghi log khi chạy --workers 2
        }
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            # Stack trace chỉ nằm trong log (1 dòng, \n được escape) — KHÔNG bao giờ trả cho client
            entry["exc"] = self.formatException(record.exc_info)
        # default=str: field lạ (datetime, Exception...) không làm hỏng JSON
        return json.dumps(entry, ensure_ascii=False, default=str)


logger = logging.getLogger("agent")
_handler = logging.StreamHandler(sys.stdout)
_handler.setFormatter(JsonFormatter())
logger.handlers = [_handler]
logger.setLevel(settings.log_level)
logger.propagate = False   # không đi qua root logger → không bị in lặp ở format khác


def log(event: str, level: int = logging.INFO, exc_info: bool = False, **fields) -> None:
    """log("request", path="/ask", status=200) → 1 dòng JSON có thêm các field."""
    logger.log(level, event, exc_info=exc_info, extra={"fields": fields})


# ──────────────────────────────────────────────────────────
# (tiêu chí 11) Graceful shutdown
#   Khi nhận SIGTERM (docker stop, Railway redeploy), uvicorn TỰ làm bước 1–2:
#     1. đóng socket đang listen → không nhận request mới
#     2. chờ các request đang chạy xử lý xong (tối đa --timeout-graceful-shutdown)
#   rồi mới chạy phần sau `yield` bên dưới (bước 3: dọn dẹp), và process thoát với exit code 0.
#   Vì vậy KHÔNG tự đăng ký signal.signal(SIGTERM, ...): handler tự viết sẽ thay handler của
#   uvicorn → uvicorn không biết phải tắt (process treo), hoặc sys.exit() cắt ngang request.
# ──────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: chỉ log, KHÔNG bắt buộc Redis phải lên (container vẫn start được khi thiếu Redis)
    log("startup", environment=settings.environment,
        rate_limit_per_minute=settings.rate_limit_per_minute, redis_ok=redis_healthy())
    yield
    # Shutdown: tới đây uvicorn đã xử lý xong mọi request đang chạy
    log("shutdown", uptime_seconds=round(time.monotonic() - STARTED_AT, 1))
    r.connection_pool.disconnect()   # đóng kết nối Redis sạch sẽ


app = FastAPI(title="Production AI Agent", lifespan=lifespan)

STARTED_AT = time.monotonic()


@app.middleware("http")
async def access_log(request: Request, call_next):
    """Mỗi request → 1 dòng log JSON: method, path, status, thời gian xử lý, request_id."""
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # Lỗi không lường trước: ghi đủ stack trace vào log, client chỉ nhận thông báo chung
        log("unhandled_error", logging.ERROR, exc_info=True,
            request_id=request_id, method=request.method, path=request.url.path)
        response = JSONResponse(status_code=500,
                                content={"detail": "Internal server error", "request_id": request_id})
    response.headers["X-Request-ID"] = request_id
    # /health bị Docker/Railway gọi liên tục → để mức DEBUG cho log khỏi bị ngập
    level = logging.DEBUG if request.url.path == "/health" else logging.INFO
    log("request", level, request_id=request_id, method=request.method, path=request.url.path,
        status=response.status_code, ms=round((time.perf_counter() - start) * 1000, 1))
    return response


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: str | None = Field(None, max_length=64)
    # Mở rộng: gửi lại session_id ở request sau để tiếp tục cuộc trò chuyện; bỏ trống = session mới.
    # pattern: chỉ cho ký tự an toàn vì session_id được dùng làm tên key Redis
    session_id: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


# (tiêu chí 4): GET /health — liveness: luôn trả 200 khi process còn chạy
#                    (kể cả khi Redis chưa kết nối được)
@app.get("/health")
def health():
    """
    Liveness (tiêu chí 4): "process còn sống không?"
    Platform (Docker HEALTHCHECK, Railway healthcheckPath) gọi định kỳ; fail → restart container.
    KHÔNG kiểm tra Redis ở đây: Redis chết không phải lỗi của process này, restart agent
    cũng không sửa được Redis → chỉ tạo vòng restart vô ích. Việc đó là của /ready.
    """
    return {
        "status": "ok",
        "uptime_seconds": round(time.monotonic() - STARTED_AT, 1),
        "pid": os.getpid(),
    }


# (tiêu chí 5): GET /ready — readiness: 200 khi sẵn sàng, 503 khi Redis không kết nối được
@app.get("/ready")
def ready():
    """
    Readiness: "instance này nhận traffic được chưa?"
    Thiếu Redis thì /ask không chạy được (rate limit + cost guard nằm trong Redis) → 503 để
    load balancer tạm ngừng gửi request tới instance này, nhưng KHÔNG restart nó.
    """
    if not redis_healthy():
        return JSONResponse(status_code=503, content={"status": "not ready", "redis": "down"})
    return {"status": "ready", "redis": "ok", "environment": settings.environment}


def _guard(api_key: str) -> None:
    """Chạy TRƯỚC khi gọi LLM (dùng chung cho /ask và /ask/stream)."""
    # (tiêu chí 7): đếm theo API key trong Redis, vượt giới hạn → 429 + Retry-After
    check_rate_limit(api_key)
    # (tiêu chí 8): hết budget → 402 TRƯỚC khi tốn tiền gọi LLM
    check_budget()


def _after_llm(question: str, answer: str, session_id: str, streamed: bool = False) -> dict:
    """Chạy SAU khi LLM trả lời: ghi chi phí + history. Redis lỗi ở đây chỉ log, không làm hỏng response."""
    input_tokens, output_tokens = estimate_tokens(question), estimate_tokens(answer)
    try:
        cost = round(record_cost(input_tokens, output_tokens), 8)
    except redis.RedisError:
        # LLM đã trả lời → vẫn trả 200 cho user, chỉ ghi lại là sổ chi phí bị thiếu
        log("record_cost_failed", logging.WARNING, reason="redis unavailable")
        cost = None
    try:
        append_turn(session_id, question, answer)
    except redis.RedisError:
        log("history_write_failed", logging.WARNING, session_id=session_id)

    # Không log nội dung câu hỏi (có thể chứa dữ liệu cá nhân) — chỉ log số liệu
    log("llm_call", session_id=session_id, streamed=streamed,
        input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=cost)
    return {"input_tokens": input_tokens, "output_tokens": output_tokens, "cost_usd": cost}


@app.post("/ask")
def ask(body: AskRequest, api_key: str = Depends(verify_api_key)):
    # (tiêu chí 6): X-API-Key bắt buộc — verify_api_key chạy trước, sai/thiếu → 401
    _guard(api_key)
    session_id = body.session_id or uuid.uuid4().hex

    answer = llm_ask(body.question)
    usage = _after_llm(body.question, answer, session_id)

    return {"question": body.question, "answer": answer, "session_id": session_id, "usage": usage}


@app.post("/ask/stream")
def ask_stream(body: AskRequest, api_key: str = Depends(verify_api_key)):
    """
    Mở rộng — Streaming (Server-Sent Events): trả từng token ngay khi có, không đợi cả câu.
    Auth / rate limit / budget chạy TRƯỚC khi stream bắt đầu → lỗi vẫn ra đúng mã 401/429/402.
    Sau khi stream bắt đầu thì status đã là 200, nên phần ghi chi phí + history nằm cuối generator.

        curl -N -X POST localhost:8000/ask/stream -H "X-API-Key: ..." \
             -H "Content-Type: application/json" -d '{"question": "What is Docker?"}'
    """
    _guard(api_key)
    session_id = body.session_id or uuid.uuid4().hex

    def events():
        parts = []
        for token in llm_ask_stream(body.question):
            parts.append(token)
            yield f"data: {json.dumps({'token': token}, ensure_ascii=False)}\n\n"
        usage = _after_llm(body.question, "".join(parts).strip(), session_id, streamed=True)
        yield f"data: {json.dumps({'done': True, 'session_id': session_id, 'usage': usage})}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # X-Accel-Buffering: no → Nginx không gom cả response lại rồi mới gửi (mất tác dụng stream)
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/history/{session_id}")
def history(session_id: str = Path(..., max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
            api_key: str = Depends(verify_api_key)):
    """Mở rộng — đọc lại cuộc trò chuyện. Instance nào trả lời cũng được vì history nằm trong Redis."""
    try:
        messages = get_history(session_id)
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="History unavailable, retry later")
    if not messages:
        raise HTTPException(status_code=404, detail="Session not found or expired")
    return {"session_id": session_id, "messages": messages, "count": len(messages)}
