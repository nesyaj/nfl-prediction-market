# 1. Start from a small, clean Python
FROM python:3.13-slim

# 2. Make a normal (non-admin) user to run the app (rubric: non-root)
RUN useradd --create-home appuser

# 3. Work inside a folder called /app in the box
WORKDIR /app

# 4. Install the dashboard's packages first (Docker caches this step,
#    so rebuilds are fast when only the code changes)
COPY dashboard/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 5. Copy the dashboard code into the box, plus the shared Neo4j research queries it reuses
COPY dashboard/ .
COPY graph/cypher/ graph/cypher/

# 6. Switch to the non-admin user
USER appuser

# 7. Streamlit listens on port 8501
EXPOSE 8501

# 8. Health check (rubric): AWS asks "are you alive?" every 30 seconds
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"

# 9. Start the dashboard
CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]
