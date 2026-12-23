FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1
WORKDIR /srv
COPY backend/requirements.txt /tmp/requirements.txt
RUN --mount=type=secret,id=public_ca,target=/run/ca.pem \
 [ ! -f /run/ca.pem ] || export PIP_CERT=/run/ca.pem; \
 sed -E '/^(pytest|ruff|alembic)[>=]/d' /tmp/requirements.txt > /tmp/runtime.txt \
 && pip install --no-cache-dir -r /tmp/runtime.txt \
 && useradd --create-home --uid 10001 finproof
COPY backend/app backend/app
COPY evaluation/custom_tests evaluation/custom_tests
RUN chmod -R a+rX backend/app evaluation/custom_tests
COPY --chown=finproof evaluation/results evaluation/results
RUN mkdir -p -m 0755 /srv/datasets/reports
COPY --chmod=0444 datasets/reports/apple-10k.pdf /srv/datasets/reports/apple-10k.pdf
WORKDIR /srv/backend
USER finproof
CMD ["python", "-m", "app.serve"]
