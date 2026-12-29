# Build from the top folder of the repository:  docker build -f analyst/Dockerfile -t crash-analyst .
FROM python:3.13-slim
WORKDIR /app
COPY analyst/requirements.txt analyst/
RUN pip install --no-cache-dir -r analyst/requirements.txt
COPY index.html .
COPY assets assets
COPY pipeline pipeline
COPY analyst analyst
# Check the saved crashes, build the small database, and keep only that. If this fails, the old version stays online.
# The daily job on GitHub downloads the crashes, so this build does not depend on the city's site.
RUN python pipeline/pipeline.py --saved && python -m analyst.build_db && find data -type f ! -name analyst.db -delete
RUN useradd visitor
USER visitor
CMD ["sh", "-c", "uvicorn analyst.server:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*'"]
