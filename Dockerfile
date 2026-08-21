# Kept for local parity with the deployed service. `gcloud beta run deploy --source=.`
# will use this rather than buildpacks, which is what we want: the same image runs in
# both places.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY coffee_mgr/ ./coffee_mgr/
COPY data/ ./data/
COPY main.py .

# Note: no USER directive. The Cloud Run sandbox launcher mounts its CLI into the
# execution environment and expects to manage privileges itself; running the app as a
# custom non-root user is not part of the documented sandbox setup.

EXPOSE 8080
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}"]
