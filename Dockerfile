FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
COPY prototype ./prototype
COPY harness ./harness
RUN pip install --no-cache-dir -e .
ENV PYTHONUNBUFFERED=1
# the provider reuses prototype/sim.py (not an installed package), so put it on the import path
ENV PYTHONPATH=/app/prototype
