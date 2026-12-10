FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data TZ=Europe/Rome
RUN apt-get update && apt-get install -y --no-install-recommends curl tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 app && mkdir /data && chown app:app /data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY todo_planner ./todo_planner
COPY planner ./planner
USER app
# Claude Code (headless, with the subscription: CLAUDE_CODE_OAUTH_TOKEN in .env), native installer
ENV PATH="/home/app/.local/bin:${PATH}" DISABLE_AUTOUPDATER=1 DISABLE_TELEMETRY=1
RUN curl -fsSL https://claude.ai/install.sh | bash && claude --version
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD curl -fs http://localhost:8000/api/health || exit 1
CMD ["uvicorn", "planner.server:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
