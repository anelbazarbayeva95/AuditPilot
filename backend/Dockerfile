# AuditPilot backend — FastAPI + Playwright (Chromium) + Lighthouse (Node/npx).
#
# Needs Python (the app itself, Playwright's own browser automation) *and* Node
# (PerformanceAgent shells out to `npx --yes lighthouse`, see lighthouse_runner.py)
# in the same image — there's no way to split this across a slimmer single-runtime
# base without losing the Performance category.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000 \
    # Browsers in a shared path rather than root's home, so the unprivileged
    # user below can launch them (scraping, screenshots, Lighthouse, the PDF).
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# Node, for the `npx lighthouse` call below and at runtime. libatomic1 is for
# the Node binary bundled inside the playwright pip package: recent Playwright
# releases need it, and the slim Debian base no longer ships it, so without it
# `playwright install` fails with "libatomic.so.1: cannot open shared object".
RUN apt-get update && apt-get install -y --no-install-recommends curl gnupg libatomic1 \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright

# Installed globally so lighthouse_runner.py's `npx --yes lighthouse` resolves
# it locally instead of fetching the package over the network on every cold
# start (npx only skips the fetch when the package is already resolvable).
RUN npm install -g lighthouse

# The app renders arbitrary third-party pages in a browser, so it shouldn't do
# that as root: a renderer escape would land as an unprivileged user.
RUN useradd --create-home --uid 10001 auditpilot
COPY --chown=auditpilot:auditpilot . .
USER auditpilot

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import os, urllib.request; p = os.environ.get('PORT', '8000'); urllib.request.urlopen('http://localhost:' + p + '/health', timeout=3)" || exit 1

CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
