FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY backend /srv/backend
RUN pip install --no-cache-dir '/srv/backend[postgres]' \
    && useradd --system --create-home agentprobe \
    && mkdir -p /srv/.agentprobe \
    && chown agentprobe /srv/.agentprobe
COPY benchmarks/results /srv/benchmarks/results
USER agentprobe
EXPOSE 8010
CMD ["uvicorn", "agentprobe.main:app", "--host", "0.0.0.0", "--port", "8010", "--no-proxy-headers"]
