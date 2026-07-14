FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /aplicacao

ARG ARQUIVO_REQUIREMENTS=requirements/desenvolvimento.txt

COPY requirements.txt ./
COPY requirements/ ./requirements/
RUN if [ "${ARQUIVO_REQUIREMENTS}" = "requirements/desenvolvimento.txt" ]; then \
        apt-get update \
        && apt-get install --yes --no-install-recommends git \
        && rm -rf /var/lib/apt/lists/*; \
    fi \
    && pip install --no-cache-dir -r "${ARQUIVO_REQUIREMENTS}"

COPY . ./

EXPOSE 8000

CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
