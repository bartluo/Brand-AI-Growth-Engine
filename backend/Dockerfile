FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# 系统依赖 + Chromium（M04 Playwright 渲染需要）
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN python -m playwright install --with-deps chromium

COPY . .

EXPOSE 8000
# 容器健康检查由 compose 驱动
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
