FROM python:3.12-slim

WORKDIR /app

# Install Python package and dependencies
COPY pyproject.toml ./
COPY megacode ./megacode
COPY sim ./sim
COPY web ./web

RUN pip install --no-cache-dir .

ENV PORT=8080
EXPOSE 8080

CMD ["python", "-m", "megacode.web_server"]
