# ============================================================
# (tiêu chí 1): viết lại thành Dockerfile production
#   • Multi-stage build: stage builder cài dependencies, stage runtime chỉ copy kết quả
#   • Base image slim (vd python:3.11-slim) và chạy bằng user non-root
#   • Có HEALTHCHECK gọi GET /health
#   • Image cuối < 500 MB
#   • CMD lắng nghe theo biến PORT (mặc định 8000) và uvicorn phải là PID 1
#     (exec form, hoặc `sh -c "exec uvicorn ..."`) để nhận SIGTERM khi `docker stop`
#
# Bản dưới đây build và chạy được nhưng CHƯA đạt yêu cầu nào ở trên.
# ============================================================

# ──────────────────────────────────────────────────────────
# STAGE 1: builder — có pip, dùng để cài dependencies
# ──────────────────────────────────────────────────────────

FROM python:3.11-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Cài vào venv riêng để stage sau chỉ cần copy đúng 1 thư mục
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# requirements trước, code sau → sửa code không làm mất cache layer pip install
COPY requirements.txt .
RUN pip install -r requirements.txt

# ──────────────────────────────────────────────────────────
# STAGE 2: runtime — image cuối, không có pip cache / build tools
# ──────────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8000

# User non-root: nếu app bị khai thác, attacker không có quyền root trong container
RUN groupadd --system app && useradd --system --gid app --no-create-home app

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
# Chỉ copy code cần để chạy (không copy tests, docs, benchmark-observability/...)
COPY --chown=app:app app/ ./app/
COPY --chown=app:app utils/ ./utils/

USER app

EXPOSE 8000

# Liveness: gọi /health theo PORT thực tế (Railway/Render cấp PORT khác 8000)
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'), timeout=3)" || exit 1

# `exec` thay shell bằng uvicorn → uvicorn là PID 1, nhận SIGTERM trực tiếp khi `docker stop`.
# Cần shell (sh -c) để expand ${PORT}; exec form thuần không expand biến môi trường.
# --timeout-graceful-shutdown 8 < 10s mặc định của `docker stop` trước khi SIGKILL.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-1} --timeout-graceful-shutdown 8"]
