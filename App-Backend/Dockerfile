FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

COPY --from=uv /uv /usr/local/bin/uv
ENV PATH="/srv/claims/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    HF_HOME=/var/lib/claims/models
WORKDIR /srv/claims

COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-install-project

RUN useradd --create-home --uid 10001 claims \
    && mkdir -p /var/lib/claims/uploads /var/lib/claims/models \
    && chown -R claims:claims /var/lib/claims
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY data ./data
USER claims
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
