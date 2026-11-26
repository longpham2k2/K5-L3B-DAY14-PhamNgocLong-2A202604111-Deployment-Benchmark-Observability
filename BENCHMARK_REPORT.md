# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ report JSON trong [`reports/`](reports/) và CSV trong [`benchmark-results/`](benchmark-results/).

**Họ tên:** Phạm Ngọc Long
**Ngày chạy:** 26/11/2026
**Môi trường:** MacBook Apple M2 (8 core, 16 GB RAM), macOS 26.6.2, Python 3.13; Docker Desktop 29.9.3 (8 CPU / 7.7 GB). Agent và công cụ load test chạy trên **cùng một máy**.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < 500 ms | Latency bình thường của mock LLM ~150–230 ms (p50 ≈ 190 ms, p95 ≈ 220 ms ở tải vừa) → 500 ms còn dư ~2 lần, chịu được dao động tải mà vẫn bắt được sự cố thật. Đặt theo **p95** chứ không theo average (xem 2.2). Trùng ngưỡng mặc định của `load_test.py`. |
| Error rate `/ask` | < 2 % | Mock LLM mặc định lỗi upstream ~1% (`MOCK_ERROR_RATE=0.01`) → error budget 2% chừa gấp đôi mức lỗi nền; vượt 2% là có vấn đề thật chứ không phải nhiễu. |
| Accuracy trên golden dataset | ≥ 85 % | Ngưỡng của quality gate trong CI (`.github/workflows/eval.yml`). v1 (4.3%) bị chặn, v2 (91.3%) qua được; kèm điều kiện **không regression** so với phiên bản trước. |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

`python load_test.py --url http://localhost:8002 --requests 300 --concurrency <c> --out reports/load_v2_c<c>.json`

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 3.99 | 193.4 | 226.6 | 1702.9 | 1.33% | ✅ PASS |
| 10 | 34.94 | 194.8 | 223.3 | 1688.4 | 1.00% | ✅ PASS |
| 50 | 107.26 | 194.4 | 240.5 | 1709.6 | 0.67% | ✅ PASS |
| 100 | 58.84 | 355.8 | 3336.8 | 3505.6 | 1.67% | ❌ FAIL (p95) |

**Nhận xét:** RPS có tăng tuyến tính theo concurrency không? Vì sao?

- **Từ 1 → 10 → 50: gần tuyến tính** (3.99 → 34.94 → 107.26 RPS) trong khi p50 gần như không đổi (~194 ms). Agent là async: mỗi request phần lớn thời gian là *chờ* mock LLM (`asyncio.sleep`), nên một process xử lý được nhiều request song song; theo Little's Law RPS ≈ concurrency / latency (10 / 0.25 s ≈ 40; 50 / 0.26 s ≈ 190 — thực tế 107 vì bắt đầu có overhead).
- **Lên 100: RPS *giảm* còn 58.84, p95 vọt lên 3336.8 ms** → hệ thống đã quá điểm bão hoà, thêm concurrency chỉ làm request xếp hàng lâu hơn.
- **Nút thắt không nằm trong agent.** Tôi đo thêm trong cùng một lần chạy c=100: theo histogram `http_request_duration_seconds` của chính agent, **96.6% request được xử lý ≤ 500 ms bên trong agent**, CPU của agent chỉ ~3%; trong khi client đo p95 ≈ 2.9 s. Phần thời gian chênh lệch nằm *trước khi request tới handler*: mở 100 kết nối cùng lúc và công cụ load test (1 process Python, ~65% CPU) chạy chung máy với agent. Kết luận: số liệu ở c=100 phản ánh giới hạn của **môi trường đo** (client + kết nối trên 1 máy) nhiều hơn là của agent — muốn đo đúng cần chạy load generator trên máy khác hoặc dùng Locust nhiều worker (Phần 5).
- Error rate 0.67–1.67% ở mọi mức đều là lỗi 503 do mock LLM cố tình lỗi ~1%, không tăng theo tải.

### 2.2 Tail latency

`MOCK_SLOW_RATE=<x> AGENT_VERSION=v2 PORT=8002 python app.py`, rồi `--requests 300 --concurrency 20 --out reports/load_v2_slow_<x>.json`

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 189.2 | 217.6 | 224.8 |
| 0.03 (mặc định) | 226.5 | 221.0 | 1705.6 |
| 0.1 | 385.0 | 1696.9 | 1712.1 |

**Nhận xét:** Chỉ số nào nhạy nhất với request chậm? Vì sao SLO không nên đặt theo average?

- **p99 nhạy nhất:** chỉ 3% request chậm là p99 nhảy từ 224.8 → 1705.6 ms (gấp ~7.6 lần), trong khi avg chỉ tăng 189.2 → 226.5 ms (+20%) và p95 gần như không đổi (221.0 ms) vì 3% < 5%.
- Khi tỉ lệ chậm vượt 5% (0.1 = 10%), **p95** cũng vọt lên 1696.9 ms → vi phạm SLO 500 ms; avg 385.0 ms vẫn trông "dưới 500 ms, ổn".
- **Average che giấu tail latency:** 97 request nhanh kéo trung bình xuống, nên avg có thể đạt SLO trong khi cứ 100 người dùng lại có vài người chờ ~1.7 giây. SLO đặt theo p95/p99 phản ánh đúng trải nghiệm của nhóm người dùng tệ nhất — nhóm hay phàn nàn và bỏ đi.
- RPS giảm theo (102.59 → 65.84 → 44.27) vì với concurrency cố định 20, mỗi request chậm giữ chỗ lâu hơn.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | 100% (23/23) |
| Avg tokens / câu | 57.5 | 109.0 | 116.2 |
| Tổng cost (USD) | 0.000410 | 0.000760 | 0.000813 |
| Cost / câu đúng (USD) | 0.00040995 | 0.00003619 | 0.00003533 |
| Quality gate | FAIL (≥ 80%) | PASS (≥ 80%, 0 regression so với v1) | PASS (≥ 100%, 0 regression so với v2) |

File: [`reports/eval_v1.json`](reports/eval_v1.json), [`reports/eval_v2.json`](reports/eval_v2.json), [`reports/eval_v2_fixed.json`](reports/eval_v2_fixed.json).

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| security-02 — "JWT khác gì API key trong xác thực?" | `token`, `hết hạn`, `chữ ký` | Thêm tài liệu vào `KNOWLEDGE_BASE` với từ khoá kích hoạt `["jwt"]`: so sánh API key (chuỗi cố định, không hết hạn) với JWT (token có chữ ký số, chứa thời điểm hết hạn, server xác minh chữ ký không cần tra DB). |
| scaling-03 — "Kubernetes HPA scale dựa trên những chỉ số nào?" | `cpu`, `memory`, `custom metrics` | Thêm tài liệu với từ khoá `["hpa", "autoscal", "kubernetes"]`: HPA tăng giảm số pod dựa trên CPU, memory hoặc custom metrics (RPS, độ dài hàng đợi). |

Cả 2 câu sai vì retrieval **không tìm thấy tài liệu nào** (KB không có từ khoá khớp) → mock LLM trả lời chung chung. Trước khi thêm, tôi kiểm tra từ khoá mới chỉ xuất hiện trong đúng 2 câu này trong golden dataset, nên không đổi tài liệu được retrieve cho câu nào khác → **0 regression**. Không sửa `golden_dataset.jsonl`. Sửa ở `develop/utils/mock_llm.py`, khởi động lại agent v2, rồi chép bản sửa sang `production/utils/mock_llm.py` cho stack Docker ở Phần 4–5.

Lệnh cuối: `python eval/run_eval.py --url http://localhost:8002 --min-accuracy 1.0 --baseline reports/eval_v2.json --out reports/eval_v2_fixed.json` → `Quality gate ... ✅ PASS`.

**Quality gate trong CI:** [`.github/workflows/eval.yml`](.github/workflows/eval.yml) chạy agent v2 rồi `run_eval.py --min-accuracy 0.85` trên mỗi pull request. `run_eval.py` trả **exit code 1** khi accuracy dưới ngưỡng hoặc có regression → step fail → job fail → bật branch protection "require status checks to pass" thì PR không merge được. Đã thử: v1 → exit code 1, v2 → exit code 0.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

- **Chất lượng:** v2 (có retrieval) tăng accuracy từ 4.3% lên 91.3% (100% sau khi bổ sung KB).
- **Chi phí:** prompt của v2 dài hơn vì nhét thêm tài liệu → tokens/câu gần gấp đôi (57.5 → 109.0), tổng cost tăng ~85% (0.000410 → 0.000760 USD). Nhưng **cost / câu đúng giảm ~11 lần** (0.00040995 → 0.00003619): v1 rẻ mỗi câu nhưng gần như toàn trả lời sai, nên tiền bỏ ra gần như phí. Vì vậy so 2 phiên bản phải dùng cost / câu đúng chứ không phải cost / câu.
- **Latency:** v2 thêm bước retrieval (~20 ms) → p50 tăng nhẹ 162.3 → 181.6 ms. p95 trong eval (1525.4 / 1687.0 / 225.6 ms) **không dùng để so sánh được**: 23 câu là mẫu quá nhỏ, chỉ 1–2 request rơi vào ~3% request chậm của mock là p95 nhảy vọt (bản sửa KB có p95 225.6 ms chỉ vì lần đó không trúng request chậm). Latency phải đo bằng load test (Phần 2).
- **Kết luận:** v2 đáng giá — trả thêm ~85% chi phí và ~20 ms latency để đổi lấy câu trả lời đúng.

---

## 4. Observability stack (production)

Stack chạy bằng `docker compose -p k5-day14-observability up -d --build` trong `06-lab-complete/benchmark-observability/production/` (2 agent + Nginx + Prometheus + Grafana + Jaeger + Locust). Tải nền: Locust headless 30 users, ramp 5.

> Sự cố khi khởi động: cả 2 agent crash-loop với `ModuleNotFoundError: No module named 'uvicorn'`. Nguyên nhân trong `production/Dockerfile`: user `agent` được tạo với `useradd -d /app` nên `HOME=/app` và Python tìm package `--user` ở `/app/.local`, trong khi stage builder copy package vào `/home/agent/.local`. Sửa bằng 1 dòng `ENV PYTHONUSERBASE=/home/agent/.local`. Alert rule unit test (`promtool test rules`) → `SUCCESS`.

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals) — [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png)
- [x] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian) — [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png)
- [x] Một trace lỗi trong Jaeger (có event `exception`) — [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png)
- [x] Trang Alerts của Prometheus với ít nhất 1 alert đang **firing** — [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png): **2 alert cùng firing** (`AgentHighErrorRate` + `AgentInstanceDown`, khi thí nghiệm A và D chạy đồng thời)

**Exercise 7.4 — đọc dashboard khi có tải (30 users):**

1. **p95 và avg:** p95 ≈ 294 ms, avg ≈ 231 ms (Prometheus, cửa sổ 1 phút; dashboard trong screenshot hiện p95 295.39 ms). Khoảng cách nhỏ vì phần lớn request tốn ~190–230 ms; nhưng panel p99 nằm ở ~1.8 s — ~3% request chậm bất thường (`MOCK_SLOW_RATE=0.03`) chỉ hiện ở p99, avg và p95 gần như không thấy.
2. **Requests/s theo instance:** Nginx chia đều: 9.42 vs 9.60 req/s cho 2 instance (round-robin).
3. **Input tokens/s > output tokens/s** (1482 vs 785 token/s): agent v2 nhét tài liệu retrieve được vào prompt, nên input = câu hỏi + context dài; output chỉ là câu trả lời ngắn. Nhưng input rẻ hơn output 4 lần (`mock-llm-small`: 0.00015 vs 0.0006 USD/1K tokens), nên tính ra input ≈ 1.482 × 0.00015 = 0.00022 USD/s, output ≈ 0.785 × 0.0006 = 0.00047 USD/s → **output chiếm ~2/3 chi phí** dù số token ít hơn một nửa.
4. **`curl http://localhost:8080/metrics` → 404**: `nginx.conf` có `location = /metrics { return 404; }`. `/metrics` chỉ cho Prometheus scrape trực tiếp các agent trong mạng nội bộ Docker; public ra ngoài sẽ lộ route, lưu lượng, version, cost của hệ thống.

**Phát hiện ngoài dự kiến:** ngay ở tải nền 30 users (~18–19 req/s), alert `LLMCostBurnRateHigh` **đã firing** (cost ≈ 2.42 USD/giờ > ngưỡng 2 USD/giờ). Ngưỡng cost đặt quá sát với lưu lượng bình thường → sẽ gây alert fatigue; nên đặt theo budget thực tế (vd 1.5–2× mức cost bình thường).

### 4.2 Thí nghiệm "phá hệ thống"

Thời gian đo bằng cách poll Prometheus API (`/api/v1/alerts`) mỗi 3–5 giây kể từ lúc áp dụng thay đổi (sửa `.env` rồi `docker compose up -d agent`, hoặc `docker pause`).

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` | pending sau **31 s**, firing sau **92 s** (`for: 1m`) | Error rate (19.6%, đỏ); Requests/s theo status code (đường 503 tăng) |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` | pending sau **22 s**, firing sau **144 s** (`for: 2m`) | Latency p50/p95/p99: p95 1918 ms, p99 1984 ms, avg 650 ms, p50 chỉ 232 ms |
| C | `LLM_MODEL=mock-llm-large` | — (không chạy) | — | `LLMCostBurnRateHigh` đã firing sẵn ở tải nền (xem 4.1), nên không đo được thời gian "từ lúc đổi → firing" |
| D | `docker pause` 1 instance (chạy khi A vẫn đang bật) | `AgentInstanceDown` (instance `172.18.0.5:8000`) | pending sau **12 s**, firing sau **43 s** (`for: 30s`) | Instances up (2 → 1) |
| E | `AGENT_VERSION=v1` | — (không chạy) | — | — |

Ghi chú thêm:

- **A + D cùng lúc → 2 alert firing**, nhưng `LLMCostBurnRateHigh` lại **tắt**: 20% LLM call lỗi và 1 trong 2 agent bị pause → ít call thành công được tính tiền → cost tụt xuống 1.88 USD/giờ < 2. Sự cố làm *chỉ số cost đẹp lên* — không nên đọc một alert riêng lẻ.
- **D dùng `pause` chứ không `stop`:** Prometheus tìm agent qua DNS; container bị stop biến mất khỏi DNS nên chỉ là "target không còn" (không có `up == 0`, không alert). Container bị pause vẫn còn trong DNS nhưng không trả lời → `up == 0` → alert.
- **B:** đúng hiện tượng ở Phần 2.2 nhưng thấy trực tiếp trên dashboard: p50 gần như không đổi, avg tăng vừa, p95/p99 vọt lên.

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

Đổi sang v1 là **lỗi chất lượng**, không phải lỗi hạ tầng: request vẫn 200, latency còn nhanh hơn, nên metric hạ tầng (error rate, latency, up) đều xanh. Cách phát hiện:

1. **Chặn trước khi deploy:** chạy eval golden dataset trong CI (`.github/workflows/eval.yml`, quality gate ≥ 85% + không regression) — v1 chỉ đạt 4.3% → PR bị chặn, không lên được production.
2. **Giám sát chất lượng sau deploy:** alert trên metric gián tiếp — retrieval hit ratio tụt về 0, tokens/câu giảm đột ngột, phiên bản trong bảng version đổi ngoài kế hoạch; chạy eval định kỳ (synthetic) trên production với một tập câu hỏi nhỏ; thu thập feedback người dùng (👍/👎, tỉ lệ hỏi lại).

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất bạn tìm được (trace chậm nhất trong 40 trace ≥ 1 s, tìm qua Jaeger API `/api/v3/traces`, tải nền 30 users):

- `trace_id`: `2277837166026e291d583cea08964dd9`
- Tổng thời gian: 1733.5 ms
- Span chiếm nhiều thời gian nhất: `chat mock-llm-small` (1690.1 ms, 97.5%) — còn `agent.retrieve_context` chỉ 34.4 ms (2.0%) → chậm do LLM upstream, không phải do code của agent
- Dòng log tương ứng (grep theo `trace_id`):

```json
{"ts": "2026-11-26T14:48:46.333085+00:00", "level": "INFO", "service": "observable-agent", "instance": "0354aa5a4a99", "event": "llm_call", "trace_id": "2277837166026e291d583cea08964dd9", "span_id": "87cadc7da9067350", "request_id": "4187971ace17", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 78, "output_tokens": 41, "cost_usd": 3.6e-05, "llm_ms": 1685.8}
{"ts": "2026-11-26T14:48:46.334672+00:00", "level": "INFO", "service": "observable-agent", "instance": "0354aa5a4a99", "event": "http_request", "trace_id": "2277837166026e291d583cea08964dd9", "span_id": "87cadc7da9067350", "request_id": "4187971ace17", "method": "POST", "route": "/ask", "status": 200, "ms": 1732.5}
```

Trace lỗi (screenshot `jaeger-error-trace.png`): `trace_id` `6c18fd56e3d5d8ce1170898cac5e86d6`, 107.9 ms, span `chat mock-llm-small` có event `exception` (`Upstream LLM error: 503 Service Unavailable (mock)`). Log tương ứng:

```json
{"ts": "2026-11-26T14:48:46.757445+00:00", "level": "INFO", "service": "observable-agent", "instance": "0354aa5a4a99", "event": "llm_error", "trace_id": "6c18fd56e3d5d8ce1170898cac5e86d6", "span_id": "02a7ca97ae0ba073", "request_id": "701e27ffc5fd", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

`docker compose -p k5-day14-observability up -d --scale agent=<n>`, chờ 20 s (đã kiểm tra Prometheus thấy đủ `<n>` target `up`), rồi `locust --headless -u 100 -r 10 -t 2m --csv /mnt/results/scale_<n>`. Số liệu dòng `POST /ask` trong [`benchmark-results/scale_1_stats.csv`](benchmark-results/scale_1_stats.csv), [`benchmark-results/scale_3_stats.csv`](benchmark-results/scale_3_stats.csv).

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 59.52 | 190 | 230 | 1700 | 72 / 7114 (1.01%) |
| 3 | 60.27 | 200 | 230 | 1700 | 65 / 7198 (0.90%) |

**Giải thích kết quả:** Scale có cải thiện p95 không? Nút thắt nằm ở đâu?

**Không.** RPS, p50, p95, p99 gần như giống hệt nhau giữa 1 và 3 instance. Hai lý do:

1. **Tải bị giới hạn bởi chính Locust, không phải bởi agent.** Locust là closed-loop: mỗi user gửi 1 request, chờ trả lời, rồi nghỉ `wait_time = between(0.5, 2)` (trung bình 1.25 s). 100 user → tối đa ≈ 100 / (1.25 s + ~0.24 s) ≈ 67 req/s — khớp với 65–66 req/s tổng đo được. Một instance async đã xử lý thừa sức lượng này (lúc 30 user, 2 instance chỉ phục vụ ~9.5 req/s mỗi cái), nên thêm instance không có gì để chia.
2. **Latency do LLM quyết định.** Gần như toàn bộ thời gian là chờ LLM (trace ở 4.3: 97.5%): ~190 ms bình thường + ~1.5 s cho ~3% request chậm → p99 = 1700 ms ở cả 2 cấu hình. Scale agent không làm LLM nhanh hơn; muốn giảm p95/p99 phải xử lý ở tầng LLM (timeout + retry/hedging request chậm, model nhanh hơn, cache).

Failures 0.9–1.0% đều là 503 do mock LLM lỗi ~1%, không liên quan số instance. Muốn thấy tác dụng của scale phải tăng tải tới mức 1 instance bão hoà (nhiều user hơn, `wait_time` ngắn hơn) — lúc đó 3 instance mới giữ được p95.

---

## 6. Kết luận

- 3 điều bạn học được về benchmark & observability:
  1. **Đọc percentile, không đọc average.** 3% request chậm làm p99 tăng ~7.6 lần trong khi avg chỉ tăng 20% (Phần 2.2); dashboard và alert B cho thấy đúng như vậy. SLO và alert phải đặt theo p95/p99.
  2. **Benchmark phải kiểm tra chính công cụ đo.** Ở c=100 (Phần 2.1) và khi scale 1 → 3 (Phần 5), con số xấu/không đổi đến từ load generator chứ không phải agent. Đối chiếu số đo phía client với metric phía server trước khi kết luận nút thắt.
  3. **Metric hạ tầng không bắt được lỗi chất lượng, và metric của một service chỉ thấy những gì nó xử lý.** Đổi sang v1 (thí nghiệm E) không làm gì đỏ cả — phải có eval trong CI. Ba trụ cột liên kết qua `trace_id`: dashboard báo p95 tăng → Jaeger chỉ ra span LLM chiếm 97.5% → grep log theo `trace_id` ra đúng request đó.
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?

  - **Metric ở tầng Nginx / synthetic check từ bên ngoài** (status, latency nhìn từ phía người dùng): lỗi 502/504 khi một instance treo xảy ra ở Nginx nên metric của agent không đếm được.
  - **Alert chất lượng:** retrieval hit ratio tụt, tokens/câu đổi đột ngột, eval định kỳ trên production dưới ngưỡng; tỉ lệ 👎 của người dùng.
  - **Sửa ngưỡng `LLMCostBurnRateHigh`** theo budget thật (đang firing ở tải bình thường → alert fatigue), thêm alert dự báo hết budget tháng.
  - **Alert theo error budget burn rate** (multi-window, vd 1 h và 6 h) thay vì ngưỡng cố định, để bắt cả sự cố chậm rãi lẫn sự cố đột ngột.
  - **Saturation:** CPU/memory của container (giới hạn 0.5 CPU / 256 MB) và `agent_in_flight_requests` theo instance; latency LLM p99 theo model.
