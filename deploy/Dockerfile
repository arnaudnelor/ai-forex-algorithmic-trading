# ---- frontend build
FROM node:22-alpine AS web
WORKDIR /web
COPY platforms/p6_terminal/frontend/package*.json ./
RUN npm install --no-audit --no-fund
COPY platforms/p6_terminal/frontend/ ./
RUN npm run build

# ---- python runtime
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN useradd -m -u 10001 quant
WORKDIR /app
COPY packages packages
COPY platforms platforms
RUN pip install -e packages/qcore[postgres,redis] -e platforms/p1_market_intel -e platforms/p5_risk \
               -e platforms/p2_research_lab -e platforms/p3_signal_engine -e platforms/p4_execution -e platforms/p6_terminal
COPY --from=web /web/dist platforms/p6_terminal/frontend/dist
COPY config config
COPY scripts scripts
RUN mkdir -p data reports && chown -R quant /app
USER quant
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["qterminal", "serve", "--host", "0.0.0.0", "--port", "8000"]
