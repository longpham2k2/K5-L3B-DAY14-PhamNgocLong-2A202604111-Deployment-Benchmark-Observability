# Day 14 Lab — Mission Answers

---

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns trong `01-localhost-vs-production/develop/app.py`

1. **Hardcode secret** (dòng 17–18): `OPENAI_API_KEY = "sk-..."` và `DATABASE_URL` có cả mật khẩu nằm thẳng trong code → push lên GitHub là lộ secret. `production/` đọc từ biến môi trường qua `config.py`.
2. **Log ra secret** (dòng 34): `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")` — secret nằm trong log, ai xem log cũng đọc được.
3. **`print()` thay vì logging có cấu trúc** (dòng 33–38): không có level, không có timestamp, không parse/lọc được.
4. **Config cố định trong code** (dòng 21–22): `DEBUG = True`, `MAX_TOKENS = 500` — muốn đổi phải sửa code và deploy lại.
5. **Không có health check endpoint**: platform không biết app còn sống hay đã treo để restart.
6. **Chỉ lắng nghe `localhost`** (dòng 51): chạy trong container/cloud thì không ai bên ngoài gọi tới được (phải là `0.0.0.0`).
7. **Port cố định 8000** (dòng 52): Railway/Render cấp port qua biến `PORT`, app không đọc → không nhận được traffic.
8. **`reload=True` trong production** (dòng 53): chế độ dev, theo dõi file và tự restart — tốn tài nguyên, không dùng cho production.
9. **Không xử lý graceful shutdown**: bị tắt là cắt ngang request đang chạy.

### Exercise 1.2: Chạy bản develop

```bash
cd 01-localhost-vs-production/develop
python app.py
curl -X POST "http://localhost:8000/ask?question=Hello"
```

Output:

```
{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

Quan sát: app chạy được, nhưng không production-ready vì các anti-pattern ở Exercise 1.1.

### Exercise 1.3: So sánh develop và production

| Feature | Basic | Advanced | Tại sao quan trọng? |
|---------|-------|----------|---------------------|
| Config | Hardcode | Env vars | Các giá trị secret bị lộ ngay khi đẩy code |
| Health check | Không có | endpoint /health | Platform gọi endpoint định kỳ, restart app khi có vấn đề |
| Logging | print() | JSON | Có cấu trúc, dễ parse và tìm vấn đề khi cần |
| Shutdown | Đột ngột | Graceful | Cho phép các requests hiện tại hoàn thành |

---

## Part 2: Docker

### Exercise 2.1: Dockerfile questions (`02-docker/develop/Dockerfile`)

1. **Base image là gì?**
   Là image của hệ điều hành mà ứng dụng sẽ chạy trên đó. Ở đây là `python:3.11` (dòng 8): bản Python đầy đủ chạy trên Debian, có sẵn cả compiler và header (~1 GB) — đây là lý do chính image develop nặng.
2. **Working directory là gì?**
   Là vị trí lưu của ứng dụng trên hệ điều hành của base image. Ở đây là `/app` (dòng 11): các lệnh `COPY`, `RUN`, `CMD` phía sau đều chạy trong thư mục này, Docker tự tạo nếu chưa có.
3. **Tại sao COPY requirements.txt trước?**
   Sử dụng lớp cache của Docker, vì requirements.txt ít khi thay đổi, và khi requirements.py không đổi, việc cài dependency cũng lại lấy một lớp cache khác, và build sẽ rất nhanh. So với copy toàn bộ `COPY . .`, vì không lần nào nội dung copy giống nhau nên lớp cache sẽ không được sử dụng, phải lặp lại toàn bộ quá trình dù cho chùng ta không đổi requirements.txt
4. **CMD vs ENTRYPOINT khác nhau thế nào?**
   - CMD là lệnh chạy mặc định trong docker, và các tham số truyền vào `docker run` sẽ thay đổi câu lệnh gốc đó. Ở đây `CMD ["python", "app.py"]` sẽ chạy lệnh `docker run python app.py`.
   - ENTRYPOINT là một executable cố định. Các hàm truyền vào docker run sẽ đươc chèn sau nó, và nó chi có thể bị thay bằng --entrypoint.
   - Chúng thường được dùng chung: ENTRYPOINT ["python"] + CMD ["app.py"]

### Exercise 2.2: Build và run

```bash
docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
docker run -p 8000:8000 my-agent:develop
curl -X POST "http://localhost:8000/ask?question=What%20is%20Docker?"
```

Output:

```
$ curl -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
```

### Exercise 2.3: Multi-stage build

- **Stage 1 làm gì?**
  Stage 1 bắt đầu từ base image slim, vốn nhẹ hơn, sau đó install thêm các build tool cho OS và sau đó xoá luôn apt cache nên cache không được lưu vào cache layer của Docker. Sau đó `pip install --user --no-cache-dir` được chạy và sẽ lưu các packages vào `/root/.local`, một thư mục tiện để copy vào bước sau. Quan trọng nhất là, bước này là thuộc về `builder` (lưu ý base image được nạp vào với tên `builder`) và không thuộc về image `runtime` nên không ảnh hưởng tới dung lượng của `runtime`
- **Stage 2 làm gì?**
  Stage 2 cũng bắt đầu từ base image slim, cũng là bản nhẹ. Lần này không cần phải cài các build tool nên đã nhẹ hơn, chỉ việc copy các package đã cài đặt từ `builder` sang. Cũng chỉ copy các file cần thiết để chạy được cho app là main.py và utils/mock_llm.py, không phải cả repo. Ngoài ra, stage này còn tạo một non-root user `appuser`, chown thư mục /app, nhờ đó, nếu có người xâm nhập vào thì họ cũng chỉ sở hữu một thư mục và không có quyền hạn với container. Chạy HEALTHCHECK để bản thân Docker chạy healthcheck trên image và tự động khởi động lại nếu image không còn phản hồi. CMD cũng chạy uvicorn với 2 workers, khác so với develop chạy trực tiếp.
- **Tại sao image nhỏ hơn?**
  Từ việc so sánh 2 Dockerfile, ta có thể thấy việc đổi base image đã góp một phần lớn vào việc giảm dung lượng (~1 GB). Thực hiện multi-stage đã cách ly build tools nên góp một phần tương đối vào việc giảm dung lượng. Cuối cùng là việc chỉ copy những file cần chạy vào app thay vì cả repo, pip install --no-cache-dir sẽ skip việc lưu cache vào image.

### Image size comparison

Output `docker images my-agent`:

```
IMAGE               ID             DISK USAGE   CONTENT SIZE   EXTRA
my-agent:advanced   e6b83ab7555a        265MB         57.5MB
my-agent:develop    e5f5d260f605       1.67GB          415MB
```

| | DISK USAGE (giải nén trên đĩa) | CONTENT SIZE (nén, dung lượng tải về) |
|---|---:|---:|
| Develop | 1.67 GB | 415 MB |
| Production | 265 MB | 57.5 MB |
| Chênh lệch | **giảm ~84%** ((1670 − 265) / 1670) | **giảm ~86%** ((415 − 57.5) / 415) |

### Exercise 2.4: Docker Compose stack

**Services nào được start? Chúng communicate thế nào?**

- Compose chạy nhiều container, mỗi container một service và kết nối chúng vào một mạng riêng. Mỗi container sẽ chạy một process, compose chỉ khởi động và kết nối chúng dụa theo mô tả trong file YAML.
- Các service này communicate qua mạng riêng internal, với tên service trở thành IP của chúng trong mạng riêng đó, vì vậy nginx có thể gọi server agent:8000 và agent có thể dùng env var REDIS_URL=redis://redis:6379/0. nginx là dịch vu duy nhất publish port 80 ra ngoài, nên chỉ dịch vụ đó tiếp nhận incoming request và forward các request tới các dịch vụ đích. Nhờ đó mà chỉ cần quản lý rate-limit ở một chỗ (trên nginx).
- `depends_on` với `condition: service_healthy` tạo điều kiện để agent chỉ được khởi động sau khi cả redis và qdrant đã up và healthy. nginx lại đợi agent start. Hệ thống khởi động có thứ tự.
- `restart: unless-stopped` sẽ tự khởi động lại các dịch vụ nếu chúng sập, thực hiện bởi compose orchestrator.

**Architecture diagram** (nhờ AI vẽ):

```
               Mac (curl http://localhost/...)
                         │  :80
┌────────────────────────┼─────────── network "internal" (bridge) ───┐
│                        ▼                                           │
│                  ┌───────────┐                                     │
│                  │   nginx   │  rate limit 10 r/s, security headers│
│                  └─────┬─────┘                                     │
│                        │ proxy_pass http://agent:8000              │
│                        ▼                                           │
│                  ┌───────────┐                                     │
│                  │   agent   │  FastAPI :8000                      │
│                  └──┬─────┬──┘                                     │
│   redis://redis:6379│     │http://qdrant:6333                      │
│                     ▼     ▼                                        │
│              ┌───────┐  ┌────────┐                                 │
│              │ redis │  │ qdrant │                                 │
│              └───┬───┘  └───┬────┘                                 │
└──────────────────┼──────────┼──────────────────────────────────────┘
              redis_data   qdrant_data   (volumes: restart không làm mất dữ liệu)
```

**Test qua Nginx:**

```bash
cd 02-docker/production && touch .env.local
docker compose -p k5-day14-docker up -d --build
curl -i http://localhost/health
curl -i http://localhost/ask -X POST -H "Content-Type: application/json" -d '{"question": "Explain microservices"}'
docker compose -p k5-day14-docker down
```

Output:

```
$ docker compose -p k5-day14-docker ps
agent   Up 2 seconds (health: starting)
nginx   Up 2 seconds
qdrant  Up 13 seconds (healthy)
redis   Up 13 seconds (healthy)

$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
Content-Type: application/json
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"status":"ok","uptime_seconds":2.0,"version":"2.0.0","timestamp":"2026-11-26T14:06:26.427230"}

$ curl -i http://localhost/ask -X POST -H "Content-Type: application/json" -d '{"question": "Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
Content-Type: application/json
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

Request đi qua Nginx (header `Server: nginx` và các security header do Nginx thêm), agent không lộ cổng ra ngoài. Đủ 4 service được start: agent, nginx, qdrant, redis. Qdrant và Redis healthy trước, agent khởi động sau (đúng thứ tự `depends_on: condition: service_healthy`).

---

## Part 3: Cloud Deployment

### Exercise 3.1: Railway deployment (nền tảng chính)

- **URL:** https://k5-l3b-day14-phamngoclong-2a202604111-deployment-production.up.railway.app
- Deploy chính agent Part 6 (`06-lab-complete/`), Redis nằm trong cùng project Railway. Chi tiết, lệnh test và biến môi trường: [DEPLOYMENT.md](DEPLOYMENT.md).
- Kết quả 4 lệnh tự kiểm (CP6): `/health` → 200, `/ready` → 200, `/ask` không key → 401, `/ask` có key → 200.
- Screenshots: [dashboard](screenshots/dashboard.png) · [running](screenshots/running.png) · [test](screenshots/test.png)

### Exercise 3.2: So sánh `railway.toml` và `render.yaml`

| | `railway.toml` | `render.yaml` |
|---|---|---|
| Mô tả cái gì | Cách **build và chạy một service** | **Blueprint cả stack**: service + Redis + biến môi trường |
| Build | `builder = "DOCKERFILE"` | `runtime: docker` + `rootDir` / `dockerfilePath` |
| Health check | `healthcheckPath = "/health"` + timeout + restart policy | `healthCheckPath: /health` |
| Redis | Tạo riêng (dashboard/CLI), tham chiếu bằng `${{Redis.REDIS_URL}}` | Khai báo ngay trong file (`type: keyvalue`), nối bằng `fromService` |
| Secret | Không nằm trong file — đặt bằng `railway variable set` | Có trong file nhưng không có giá trị: `generateValue: true` (hoặc `sync: false`) |
| Đưa code lên | `railway up` upload thư mục local, hoặc nối GitHub | Luôn build từ GitHub repo |

**Vì sao khác:** Railway coi project và biến môi trường là trạng thái nằm trên platform, file config chỉ bổ sung phần build/deploy. Render coi file là nguồn sự thật duy nhất (Infrastructure as Code): một tài khoản mới có thể dựng lại toàn bộ stack chỉ từ `render.yaml`.

Bài học khi deploy: service Railway nối với GitHub build từ **gốc repo** (gặp Dockerfile Go không liên quan → build fail). Phải đặt **Root Directory** = `/06-lab-complete` và đường dẫn config `/06-lab-complete/railway.toml`.

### Exercise 3.3: Cloud Run CI/CD pipeline (đọc, không deploy)

CI/CD Pipeline của `cloudbuild.yaml` trong bài này: Bắt đầu Cloud Build mỗi khi đẩy lên main. Kiểm tra code bằng `pytest` và dừng pipeline sớm, không có gì được deploy lên. Build lên Docker image có tag `:COMMIT_SHA` và `:latest`, với `--cache-from` để tái sử dụng các lớp cache của Docker. Push lên registry `gcr.io`. Cuối cùng là deploy bằng lệnh `gcloud run deploy` với SHA image, min/max instances, và các key bí mật thiết lập trong Secret Manager. `service.yaml` mô tả dịch vụ tương tự, với `/health` và `/ready` để probe liveness và startup lần lượt.

---

## Part 4: API Security

### Exercise 4.1: API Key authentication (`04-api-gateway/develop`)

- **API key được check ở đâu?**
  Check tại hàm `verify_api_key` dòng 39, trong đó có kiểm tra tồn tại và kiểm tra khớp.
- **Điều gì xảy ra nếu sai key?**
  Sai key thì trả `403 Invalid API key`
- **Làm sao rotate key?**
  Key dược nạp từ `os.getenv("AGENT_API_KEY")` nên chỉ cần thay env var với key đó (và có thể cần khởi động lại) là rotate thành công.

### Exercise 4.1–4.3: Test results

Chạy bản production `04-api-gateway/production`, lấy token ở `POST /auth/token` với tài khoản `student` / `demo123` (giới hạn 10 request/phút). Token JWT trong output đã được che.

```bash
# 401 — không có token
curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
# lấy token
curl -s -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
# 200 — có token
curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Hello"}'
# 429 — vòng lặp vượt giới hạn
for i in $(seq 12); do curl -s -o /dev/null -w '%{http_code}\n' -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"test"}'; done
```

**401 — không có token:**

```
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 401 Unauthorized
server: uvicorn
www-authenticate: Bearer
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"detail":"Authentication required. Include: Authorization: Bearer <token>"}
```

**Lấy token (student / demo123) — token đã che:**

```
$ curl -s -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
{"access_token":"eyJ***MASKED***","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer eyJ***MASKED***"}
```

**200 — có token:**

```
$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 200 OK
server: uvicorn
content-type: application/json

{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic.","usage":{"requests_remaining":9,"budget_remaining_usd":2.1e-05}}
```

**429 — vòng lặp 12 request tiếp theo (đã dùng 1 request ở trên → còn 9):**

```
$ for i in $(seq 12); do curl -s -o /dev/null -w "%{http_code} " -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"test"}'; done
200 200 200 200 200 200 200 200 200 429 429 429

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"test"}'
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
retry-after: 59
content-type: application/json

{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
```

### Exercise 4.3: Rate limiting

- **Algorithm nào được dùng?**
  Thuật toán được dùng là Sliding Window Log. Mỗi user có 1 queue 2 đầu để lưu các timestamps. Mỗi request sẽ đếm các request trong 1 khoảng thời gian (gọi là window). Khi quá limit trong window đó thì sẽ trả về 429
- **Limit là bao nhiêu requests/minute?**
  Người dùng thông thường có 10 request/window( = 60 giây) nghĩa là 10 requests/minute. Quản trị viên có 100 request/window nghĩa là 100 requests/minute
- **Làm sao bypass limit cho admin?**
  Trong app.py, dòng 138-142 đang check rate limit theo role cho user hiện tại và áp dụng bộ limit đó. Nếu muốn bypass qua limit này cho admin thì chỉ cần viết
  ```python
  if role != "admin":
      rate_limiter_user.check(username)
  ```

Response khi hit limit (tài khoản `student`, giới hạn 10 request/phút):

```
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
```

Đúng 10 request/phút: 1 + 9 request thành công rồi 429. `retry_after_seconds` tính từ timestamp cũ nhất trong window. (Lần đầu tôi lỡ dùng tài khoản `teacher` — role admin — nên thấy `"limit":100`.)

### Exercise 4.4: Cost guard implementation

```python
import redis
from datetime import datetime

r = redis.Redis()
def check_budget(user_id: str, estimated_cost: float) -> bool:
    """
    Return True nếu còn budget, False nếu vượt.

    Logic:
    - Mỗi user có budget $10/tháng
    - Track spending trong Redis
    - Reset đầu tháng
    """
    month_key = datetime.now().strftime("%Y-%m")
    key = f"budget:{user_id}:{month_key}"

    current = float(r.get(key) or 0)
    if (current + estimated_cost > 10):
      return False

    r.incrbyfloat(key, estimated_cost)
    r.expire(key, 32 * 24 * 3600)  # 32 days
    return True
```

**Cách làm:**

- **Reset đầu tháng nhờ tên key, không nhờ TTL:** key là `budget:<user_id>:YYYY-MM`. Sang tháng mới, `month_key` đổi → đọc key mới chưa tồn tại → `r.get()` trả `None` → chi tiêu bắt đầu lại từ 0, đúng ranh giới tháng.
- **TTL 32 ngày chỉ để dọn key cũ:** không có `expire` thì mỗi user mỗi tháng để lại 1 key chết trong Redis mãi mãi. TTL phải **dài hơn tháng dài nhất (31 ngày)**, nếu ngắn hơn key có thể bị xoá khi tháng chưa hết → user bị reset về $0 sớm (lỗ hổng vượt budget). 32 = 31 + 1 ngày dự phòng lệch múi giờ / lệch đồng hồ.
- **Kiểm tra trước, cộng sau:** `current + estimated_cost > 10` → trả `False` trước khi tốn tiền gọi LLM; còn budget thì `incrbyfloat` cộng dồn (lệnh nguyên tử của Redis, nhiều instance cùng cộng không mất số).
- **Hạn chế:** đọc → kiểm tra → cộng là 3 bước riêng; 2 request đến cùng lúc có thể cùng qua bước kiểm tra và vượt $10 một chút. Muốn chặt tuyệt đối thì `incrbyfloat` trước, nếu tổng mới vượt thì trừ lại (hoặc dùng Lua script).
- **Vì sao cần cả rate limit lẫn cost guard:** rate limit bảo vệ **tốc độ** (chặn 1 key gọi dồn dập), cost guard bảo vệ **tiền** (chặn tổng chi phí, kể cả khi mỗi request đều trong giới hạn tốc độ nhưng câu hỏi dài/tốn token).

---

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks

```python
@app.get("/health")
def health():
    """Liveness probe — container còn sống không?"""
    return {"status": "ok"}

@app.get("/ready")
def ready():
    """Readiness probe — sẵn sàng nhận traffic không?"""
    try:
        # Check Redis
        r.ping()
        # Check database — `db` là placeholder cho kết nối DB của app (bài mẫu không có DB thật)
        db.execute("SELECT 1")
        return {"status": "ready"}
    except (redis.RedisError, DatabaseError):
        # Chỉ bắt lỗi kết nối: `except:` trần sẽ nuốt cả lỗi code (vd gõ sai tên biến)
        # và báo "not ready" mãi mãi thay vì để lộ bug
        return JSONResponse(
            status_code=503,
            content={"status": "not ready"}
        )
```

- `/health` (liveness) **không** check Redis/DB: dependency chết thì restart agent cũng không sửa được, chỉ tạo vòng restart vô ích.
- `/ready` (readiness) check dependency: trả 503 để load balancer tạm ngừng gửi traffic tới instance này, nhưng không restart nó. Bản chạy thật nằm ở `06-lab-complete/app/main.py`.

### Exercise 5.2: Graceful shutdown

```python
import signal
import sys

# Ý tưởng : Lưu một biến toàn cục state để biết app còn nhận request hay không,
# mỗi hàm sẽ check giá trị này một lân để dừng sớm nếu không còn nhận request
# state {"accepting": True, "in_flight": 0}
async def shutdown_handler(signum, frame):
    """Handle SIGTERM from container orchestrator"""
    
    # 1. Stop accepting new requests
    state["accepting"] = False # Không còn nhận request nữa
    # 2. Finish current requests
    while (state["in_flight"] > 0): # Mỗi request đến, nếu không bị từ chối sớm thì tăng counter này, xong thì trừ counter
      await asyncio.sleep(5) # Đợi các request dang dở resolve để counter về 0
    # 3. Close connections
    await redis.aclose()
    # 4. Exit
    sys.exit()

signal.signal(signal.SIGTERM, shutdown_handler)
```

### Exercise 5.4–5.5: Load balancing & test stateless

```bash
cd 05-scaling-reliability/production
docker compose -p k5-day14-scaling up -d --build --scale agent=3
python test_stateless.py
docker compose -p k5-day14-scaling down
```

`test_stateless.py` gửi 5 câu hỏi trong **cùng một session** rồi đọc lại history; script **không** tự tắt instance nào, nên tôi tự tắt 1 instance (`docker stop k5-day14-scaling-agent-2`) rồi chạy lại script.

**Lần 1 — 3 instance:**

```
Session ID: a08de69e-942c-425c-adf8-e6c6901e9582
Request 1: [instance-316704]   Q: What is Docker?
Request 2: [instance-e0019e]   Q: Why do we need containers?
Request 3: [instance-c3b6e8]   Q: What is Kubernetes?
Request 4: [instance-316704]   Q: How does load balancing work?
Request 5: [instance-e0019e]   Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-e0019e', 'instance-c3b6e8', 'instance-316704'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
✅ Session history preserved across all instances via Redis!
```

**Lần 2 — sau khi `docker stop k5-day14-scaling-agent-2`:**

```
$ docker compose -p k5-day14-scaling ps
k5-day14-scaling-agent-1  Up 11 seconds (healthy)
k5-day14-scaling-agent-3  Up 11 seconds (healthy)
k5-day14-scaling-nginx-1  Up 5 seconds
k5-day14-scaling-redis-1  Up 22 seconds (healthy)

Session ID: ac869964-aace-4a51-ac58-fe1a3111177a
Request 1: [instance-316704]
Request 2: [instance-e0019e]
Request 3: [instance-316704]
Request 4: [instance-e0019e]
Request 5: [instance-316704]
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-e0019e', 'instance-316704'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
✅ Session history preserved across all instances via Redis!
```

Log của Nginx trong lần 2:

```
[error] upstream timed out (110: Operation timed out) while connecting to upstream, request: "POST /chat HTTP/1.1"
```

Kết quả:

1. Nginx chia 5 request round-robin cho các instance → các câu trong cùng session được trả lời bởi instance khác nhau (lần 1 dùng cả 3).
2. History vẫn đủ 10 messages (5 câu hỏi + 5 câu trả lời), vì mọi instance đọc/ghi conversation trong **Redis** chứ không trong RAM của riêng nó. Nếu lưu trong RAM, mỗi instance chỉ thấy 1–2 lượt của mình → history bị đứt.
3. Tắt 1 instance: 2 instance còn lại phục vụ đủ 5/5 request, history vẫn đủ 10 messages. Client không thấy lỗi, nhưng log Nginx cho thấy có 1 request bị *chậm*: Nginx vẫn thử kết nối tới IP của agent-2 (đã tắt), đợi timeout rồi mới chuyển sang instance khác nhờ `proxy_next_upstream error timeout`.

**Một lỗi gặp khi chạy:** lần chạy đầu tiên test trả **502 Bad Gateway** vì Nginx start khi các agent còn `health: starting`. `nginx.conf` của Part 5 resolve tên `agent` **một lần lúc Nginx khởi động** (`upstream { server agent:8000; }`), nên Nginx không tự cập nhật khi agent sẵn sàng / scale. Đợi cả 3 agent `healthy` rồi `docker compose restart nginx` thì chạy đúng. Ở Part 6 tôi xử lý bằng `server agent:8000 resolve;` (+ `zone`) để Nginx tự theo dõi DNS.

---

## Part 6: Final Project — `check_production_ready.py`

Chạy đầy đủ (có Docker) trong `06-lab-complete/`:

```
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Mở rộng (không chấm): conversation history trong Redis (`GET /history/{session_id}`), streaming SSE (`POST /ask/stream`), Nginx load balancer + `--scale agent=3` (`06-lab-complete/nginx/nginx.conf`).

---

## AI log

| # | Hỏi / nhờ AI (Claude) làm gì | Nhận được gì | Tôi tự sửa / tự kiểm tra thế nào |
|---|---|---|---|
| 1 | Chuẩn bị môi trường trước buổi lab | Kiểm tra máy: Python 3.15 mặc định không cài được package pin → dùng venv Python 3.13; thiếu Docker | Tự cài Docker, Railway CLI; tạo `.venv` 3.13 |
| 2 | Review câu trả lời Exercise 2.1 | Giải thích layer caching, CMD vs ENTRYPOINT | Tự viết lại câu 3 và 4 |
| 3 | Lỗi 429 khi `docker build`, lỗi `requires 1 argument` | 429 là giới hạn pull ẩn danh của Docker Hub; thiếu dấu `.` (build context) | Tôi đã login vào Docker trên Docker Desktop là lại chạy bình thường |
| 4 | Giải thích Dockerfile multi-stage, Docker Compose (2.3, 2.4) | Phân tích từng stage, sơ đồ architecture | Tự viết câu trả lời 2.3; dùng sơ đồ AI vẽ cho 2.4 |
| 5 | Rate limiter Part 4: bypass admin; vì sao TTL 32 ngày | Bypass nằm ở `app.py` (chọn limiter theo role); TTL chỉ dọn key cũ | Tự viết câu trả lời 4.3, code 4.4 |
| 6 | Graceful shutdown (5.2) | Uvicorn tự xử lý SIGTERM; review ý tưởng handler của tôi | Tôi đã giữ nguyên ý tưởng vì đó là cách làm do bài đề xuất, tôi giữ nguyên khung của bài và tiếp thu các cải tiến của AI, cách làm chỉ đúng khung ý tưởng chứ không thực sự chạy được |
| 7 | `test_stateless.py` không chạy (5.5) | Thiếu `.env.local` nên stack không lên; AI bật stack và chạy script | Tôi đã kiểm tra lại kết quả lần chạy, đối chiếu với script gốc, đảm bảo kết quả là đúng và AI đã không phạm sai lầm trong lúc tìm cách chạy script hộ tôi |
| 8 | Code toàn bộ các phần (`Dockerfile`, `docker-compose.yml`, `.dockerignore`, `config.py`, `redis_client.py`, `auth.py`, `rate_limiter.py`, `cost_guard.py`, logging JSON, `/health`, `/ready`, lifespan shutdown, `railway.toml`, `render.yaml`) và phần Mở rộng | Code + giải thích thiết kế từng phần; AI test từng tiêu chí và chạy `check_production_ready.py` → 12/12 | Tôi đã tự đọc lại code, đối chiếu lại với gợi ý của bài, tự chạy lại `python check_production_ready.py` sau mỗi phần nhỏ trong checklist gốc, đi theo hướng mà tôi hiểu |
| 9 | Deploy Railway | Các lệnh CLI; chẩn đoán Redis khác project, build fail do Root Directory | Tự đặt Root Directory trên dashboard, tự chạy 4 lệnh kiểm tra và chụp ảnh |
| 10 | Nháp `MISSION_ANSWERS.md`, `DEPLOYMENT.md` | AI gom câu trả lời của tôi từ `CODE_LAB.md`, viết nháp Exercise 1.1, 3.1 và 3.2 (Exercise 3.3 là của tôi, chép từ `CODE_LAB.md`) | Tôi đã tự đọc lại, đối chiếu với đáp án gơi ý của CODE_LAB part 1, thấy đúng nên giữ nguyên. Về part 3, tôi đã đọc và xác nhận thông tin do AI ghi là đúng |
| 11 | Review lại câu trả lời trước khi nộp | AI chỉ ra: 4.3 dùng nhầm tài khoản admin; 5.5 ghi "kill instance" nhưng script không kill; handler 5.2 `async` không chạy được với `signal.signal`; `/ready` 5.1 dùng `db` chưa định nghĩa + `except:` trần; 2.1 câu 1–2 chưa nêu giá trị cụ thể. AI viết bản sửa 5.1, bổ sung 2.1 và script chạy lại các bài để lấy output | Giữ nguyên code 5.2 của tôi (ý tưởng theo khung bài); tự kiểm tra lại phần sửa 5.1 và 2.1 |
| 12 | Chạy lại các bài để lấy output, vì tôi chưa biết phải ghi lại kết quả các lần chạy | AI chạy script trên máy tôi (Part 1.2, 2.2, 2.4, 4, 5) và dán output thật vào bài; viết phần giải thích 4.4 | Output là của lần chạy thật trên máy tôi, token JWT được che; |
| 13 | Part 7 Bước 1 (CP7): load test, `MOCK_SLOW_RATE`, eval, sửa KB, CI job | AI chạy agent v1/v2 và các lệnh `load_test.py` / `run_eval.py` trên máy tôi (lưu `reports/*.json`); đo thêm CPU và histogram phía agent để giải thích vì sao c=100 vi phạm SLO; thêm 2 tài liệu vào `KNOWLEDGE_BASE` (v2 → 23/23, 0 regression); viết `.github/workflows/eval.yml`; điền phần 1–3 của `BENCHMARK_REPORT.md` từ số liệu JSON | đã xem qua reports và benchmark-results, khoản số liệu này tôi tin AI sẽ làm tốt hơn tôi, tôi có xem qua kết luận và hướng kết luận do AI viết thay cho tôi là đúng |
| 14 | Part 7 Bước 2 (CP8): observability stack, trace, alert, scaling | AI sửa lỗi `production/Dockerfile` (thiếu `PYTHONUSERBASE` → agent crash), bật stack và tải nền, tìm trace chậm/lỗi qua Jaeger API và grep log theo `trace_id`, chạy thí nghiệm A, B, D và đo thời gian tới lúc firing qua Prometheus API, chạy Locust headless scale 1 và 3, điền phần 4–6 của `BENCHMARK_REPORT.md` | Tôi tự chụp 4 screenshot (Grafana, 2 trace Jaeger, trang Alerts lúc 2 alert cùng firing); tương tự như việc trên, tôi tin tưởng việc phân tích số liệu mà AI thực hiện, tôi có xem lại các báo cáo và hướng kết luận, giải pháp do AI đề ra và đồng ý với những nhận xét đó|
