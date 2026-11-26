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

### 4.1 Screenshot

- [ ] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals)
- [ ] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian)
- [ ] Một trace lỗi trong Jaeger (có event `exception`)
- [ ] Trang Alerts của Prometheus với ít nhất 1 alert đang **firing**

### 4.2 Thí nghiệm "phá hệ thống"

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | | | |
| B | `MOCK_SLOW_RATE=0.3` | | | |
| C | `LLM_MODEL=mock-llm-large` | | | |
| D | `docker pause` 1 instance | | | |
| E | `AGENT_VERSION=v1` | | | |

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

...

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất bạn tìm được:

- `trace_id`: ...
- Tổng thời gian: ... ms
- Span chiếm nhiều thời gian nhất: ... (... ms, ...%)
- Dòng log tương ứng (grep theo `trace_id`):

```json

```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | | | | | |
| 3 | | | | | |

**Giải thích kết quả:** Scale có cải thiện p95 không? Nút thắt nằm ở đâu?

...

---

## 6. Kết luận

- 3 điều bạn học được về benchmark & observability:
  1. ...
  2. ...
  3. ...
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?

...
