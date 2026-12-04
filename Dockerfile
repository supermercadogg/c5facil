FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv

# O fuso vem do host (/etc/localtime no docker-compose.yml). O /etc/localtime da imagem e um link para
# Etc/UTC: sem apagar, o arquivo do host cairia por cima do Etc/UTC.
RUN rm -f /etc/localtime

COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py \
    && pip install --no-cache-dir ".[teste]" \
    && rm -rf app

COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
