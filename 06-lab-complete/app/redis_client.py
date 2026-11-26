"""
Kết nối Redis dùng chung cho rate limiter và cost guard.

Yêu cầu:
  • Đọc REDIS_URL từ config
  • App vẫn phải KHỞI ĐỘNG ĐƯỢC khi Redis chưa sẵn sàng (đừng ping Redis lúc import)
  • redis_healthy() dùng cho GET /ready: Redis không kết nối được → False
"""

import redis

from app.config import settings

# tạo client, vd redis.from_url(settings.redis_url, decode_responses=True)
r = redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=1,   # mở TCP tới Redis tối đa 1s
    socket_timeout=2,           # mỗi lệnh tối đa 2s
    health_check_interval=30,   # tự ping lại connection đã idle lâu
)


def redis_healthy() -> bool:
    """True nếu Redis trả lời PING; mọi lỗi kết nối/timeout → False (không raise)."""
    # ping Redis; lỗi kết nối → False
    try:
        return bool(r.ping())
    except redis.RedisError:
        return False
