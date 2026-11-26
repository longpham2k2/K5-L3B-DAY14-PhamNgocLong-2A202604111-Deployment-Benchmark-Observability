# Deployment Information

## Public URL

https://k5-l3b-day14-phamngoclong-2a202604111-deployment-production.up.railway.app

## Platform

**Railway** — deploy agent Part 6 (`06-lab-complete/`) bằng Dockerfile.

| Thành phần | Chi tiết |
|---|---|
| Service agent | Build từ `06-lab-complete/Dockerfile` (multi-stage, `python:3.11-slim`, user non-root) |
| Source | GitHub repo, **Root Directory** = `/06-lab-complete`, config file = `/06-lab-complete/railway.toml` |
| Redis | Service Redis trong **cùng project** Railway, agent kết nối qua private network (`redis.railway.internal`) |
| Health check | `healthcheckPath = "/health"` trong `railway.toml` — Railway chỉ chuyển traffic sang bản deploy mới khi `/health` trả 200 |
| Port | Railway tự cấp biến `PORT`; `CMD` trong Dockerfile lắng nghe `${PORT:-8000}` |

## Test Commands

Đặt biến trước khi chạy (key thật **không** ghi trong repo):

```bash
export BASE=https://k5-l3b-day14-phamngoclong-2a202604111-deployment-production.up.railway.app
export AGENT_API_KEY=YOUR_KEY
```

### Health check (liveness)

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"
# Expected: 200
curl -sS "$BASE/health"
# {"status":"ok","uptime_seconds":...,"pid":...}
```

### Readiness (Redis đã kết nối)

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"
# Expected: 200
curl -sS "$BASE/ready"
# {"status":"ready","redis":"ok","environment":"production"}
```

### Thiếu API key → 401

```bash
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" \
  -H 'Content-Type: application/json' -d '{"question":"Hello"}'
# Expected: 401
```

### Có API key → 200

```bash
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" \
  -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" \
  -d '{"question":"Hello"}'
# Expected: 200

curl -sS -X POST "$BASE/ask" \
  -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" \
  -d '{"user_id":"test","question":"Hello"}'
# {"question":"Hello","answer":"...","session_id":"...","usage":{...}}
```

### Rate limit → 429 (10 request / 60 giây cho mỗi API key)

```bash
for i in $(seq 15); do
  curl -sS -o /dev/null -w '%{http_code} ' -X POST "$BASE/ask" \
    -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" \
    -d '{"question":"test"}'
done; echo
# Expected: 200 ... 200 rồi 429 (header Retry-After cho biết số giây phải chờ)
```

### Script chấm với URL public

```bash
cd 06-lab-complete
python check_production_ready.py --public-url "$BASE"
# ✅ Public URL: GET <BASE>/health → 200
```

## Environment Variables Set

Đặt trên Railway (Service → Variables / `railway variable set`), **không** ghi trong code hay trong repo:

| Biến | Giá trị / nguồn |
|---|---|
| `AGENT_API_KEY` | Key ngẫu nhiên (`secrets.token_urlsafe(32)`), đặt qua `--stdin` — không ghi ở đâu trong repo |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` — reference tới service Redis trong cùng project |
| `ENVIRONMENT` | `production` |
| `RATE_LIMIT_PER_MINUTE` | `10` |
| `DAILY_BUDGET_USD` | `1.0` |
| `MONTHLY_BUDGET_USD` | `10.0` |
| `PORT` | Railway tự cấp |

Danh sách đầy đủ các biến app đọc: [06-lab-complete/.env.example](06-lab-complete/.env.example).

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
