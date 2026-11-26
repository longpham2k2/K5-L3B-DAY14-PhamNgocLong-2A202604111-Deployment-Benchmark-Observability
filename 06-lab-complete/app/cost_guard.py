"""
Cost guard (tiêu chí 8).

Yêu cầu:
  • Cộng dồn chi phí LLM (tính theo token) vào Redis
  • Tổng chi phí vượt DAILY_BUDGET_USD (hoặc MONTHLY_BUDGET_USD) → HTTP 402

Thiết kế:
  • Budget là TỔNG của cả service (bảo vệ hoá đơn LLM), không phải theo từng user.
    Rate limit đã chặn từng key gọi quá nhanh; cost guard chặn tổng tiền tiêu.
  • 2 counter trong Redis, tên key chứa ngày/tháng (UTC):
        cost:daily:2026-11-26     (TTL 2 ngày)
        cost:monthly:2026-11      (TTL 32 ngày)
    Sang ngày/tháng mới → tên key mới → counter tự về 0. TTL chỉ để dọn key cũ;
    TTL phải dài hơn khoảng thời gian của key (32 > 31 ngày), xem Exercise 4.4.
  • check_budget() TRƯỚC khi gọi LLM, record_cost() SAU khi có số token thật.
    Vài request chạy song song có thể cùng qua check → vượt budget tối đa bằng chi phí của
    các request đang chạy dở (vài phần nghìn cent) — chấp nhận được, đổi lại không phải khoá.
"""
from datetime import datetime, timezone

import redis
from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006

DAY_TTL = 2 * 24 * 3600
MONTH_TTL = 32 * 24 * 3600


def _keys() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return f"cost:daily:{now:%Y-%m-%d}", f"cost:monthly:{now:%Y-%m}"


def estimate_tokens(text: str) -> int:
    """Mock LLM không trả token usage → ước lượng ~4 ký tự / token (xấp xỉ tokenizer thật)."""
    return max(1, len(text) // 4)


def check_budget() -> None:
    """Gọi TRƯỚC khi gọi LLM. Hết budget ngày hoặc tháng → raise HTTPException(status_code=402)."""
    daily_key, monthly_key = _keys()
    try:
        daily, monthly = (float(v or 0) for v in r.mget(daily_key, monthly_key))
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="Cost guard unavailable, retry later")

    for period, spent, budget in (("daily", daily, settings.daily_budget_usd),
                                  ("monthly", monthly, settings.monthly_budget_usd)):
        if spent >= budget:
            raise HTTPException(
                status_code=402,
                detail={
                    "error": f"{period.capitalize()} budget exceeded",
                    "period": period,
                    "spent_usd": round(spent, 6),
                    "budget_usd": budget,
                },
            )


def record_cost(input_tokens: int, output_tokens: int) -> float:
    """Gọi SAU khi gọi LLM. Cộng chi phí của request vào tổng, trả về chi phí request (USD)."""
    cost = (input_tokens / 1000) * PRICE_INPUT_PER_1K + (output_tokens / 1000) * PRICE_OUTPUT_PER_1K
    daily_key, monthly_key = _keys()
    # Redis lỗi ở đây → raise redis.RedisError; main.py bắt và chỉ log, vì LLM đã trả lời rồi
    pipe = r.pipeline(transaction=True)   # cộng cả 2 counter cùng lúc, không lệch nhau
    pipe.incrbyfloat(daily_key, cost)
    pipe.expire(daily_key, DAY_TTL)
    pipe.incrbyfloat(monthly_key, cost)
    pipe.expire(monthly_key, MONTH_TTL)
    pipe.execute()
    return cost
