"""
Conversation history trong Redis (Mở rộng — không chấm tự động).

Mỗi session là 1 Redis LIST, mỗi phần tử là 1 message JSON:
    history:<session_id> = [{"role": "user", ...}, {"role": "assistant", ...}, ...]

Khác Part 5 (đọc cả blob JSON → sửa → ghi lại): RPUSH là lệnh nguyên tử, nên 3 instance
cùng ghi vào 1 session cũng không ghi đè mất message của nhau.
  • LTRIM giữ tối đa MAX_MESSAGES message gần nhất → Redis không phình vô hạn
  • EXPIRE: session bỏ dở tự xoá sau HISTORY_TTL
"""
import json
import time

from app.redis_client import r

MAX_MESSAGES = 20                 # 10 lượt hỏi–đáp
HISTORY_TTL = 24 * 3600


def _key(session_id: str) -> str:
    return f"history:{session_id}"


def append_turn(session_id: str, question: str, answer: str) -> None:
    """Ghi 1 lượt hỏi–đáp. Raise redis.RedisError nếu Redis lỗi (caller quyết định xử lý)."""
    now = time.time()
    pipe = r.pipeline(transaction=True)
    pipe.rpush(_key(session_id),
               json.dumps({"role": "user", "content": question, "ts": now}, ensure_ascii=False),
               json.dumps({"role": "assistant", "content": answer, "ts": now}, ensure_ascii=False))
    pipe.ltrim(_key(session_id), -MAX_MESSAGES, -1)
    pipe.expire(_key(session_id), HISTORY_TTL)
    pipe.execute()


def get_history(session_id: str) -> list[dict]:
    return [json.loads(m) for m in r.lrange(_key(session_id), 0, -1)]
