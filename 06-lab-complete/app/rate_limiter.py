"""
Rate limiting (tiêu chí 7) — sliding window log trên Redis sorted set.

Yêu cầu:
  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây (sliding window)
  • Vượt giới hạn → HTTP 429, kèm header Retry-After
  • State lưu trong Redis để mọi worker / instance dùng chung và vẫn còn sau khi
    restart agent (script chấm sẽ restart agent để kiểm tra)

Cách hoạt động — mỗi API key có 1 sorted set:
    member = id duy nhất của request, score = timestamp (giây)
  1. ZREMRANGEBYSCORE: xoá request cũ hơn 60s (trượt cửa sổ)
  2. ZADD: ghi request hiện tại
  3. ZCARD: đếm số request trong 60s gần nhất
  4. EXPIRE: key tự xoá khi user ngừng gọi (không rác Redis)
  Cả 4 lệnh chạy trong 1 MULTI/EXEC (transaction) → nhiều worker gọi cùng lúc vẫn đếm đúng.
  Nếu đếm > limit → xoá lại request vừa ghi (request bị từ chối không tính vào quota) → 429.
"""
import hashlib
import math
import time
import uuid

import redis
from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60


def _redis_key(api_key: str) -> str:
    # Hash key trước khi làm tên key Redis → secret không nằm plaintext trong Redis
    return "ratelimit:" + hashlib.sha256(api_key.encode()).hexdigest()[:16]


def check_rate_limit(key: str) -> None:
    """Gọi đầu /ask. Vượt RATE_LIMIT_PER_MINUTE request / 60s → raise HTTPException(429)."""
    # gợi ý dùng Redis sorted set: ZREMRANGEBYSCORE → ZCARD → ZADD → EXPIRE
    limit = settings.rate_limit_per_minute
    rkey = _redis_key(key)
    now = time.time()
    member = f"{now}:{uuid.uuid4().hex}"   # duy nhất kể cả khi 2 request cùng timestamp

    try:
        pipe = r.pipeline(transaction=True)
        pipe.zremrangebyscore(rkey, 0, now - WINDOW_SECONDS)
        pipe.zadd(rkey, {member: now})
        pipe.zcard(rkey)
        pipe.expire(rkey, WINDOW_SECONDS + 1)
        _, _, count, _ = pipe.execute()

        if count <= limit:
            return

        # Bị từ chối: bỏ request này khỏi cửa sổ, tính thời gian chờ tới khi slot cũ nhất hết hạn
        r.zrem(rkey, member)
        oldest = r.zrange(rkey, 0, 0, withscores=True)
    except redis.RedisError:
        # Không có Redis thì không đếm được → từ chối có kiểm soát (fail closed), không lộ stack trace
        raise HTTPException(status_code=503, detail="Rate limiter unavailable, retry later")

    oldest_ts = oldest[0][1] if oldest else now
    retry_after = max(1, math.ceil(oldest_ts + WINDOW_SECONDS - now))
    raise HTTPException(
        status_code=429,
        detail={
            "error": "Rate limit exceeded",
            "limit": limit,
            "window_seconds": WINDOW_SECONDS,
            "retry_after_seconds": retry_after,
        },
        headers={
            "Retry-After": str(retry_after),
            "X-RateLimit-Limit": str(limit),
            "X-RateLimit-Remaining": "0",
        },
    )
