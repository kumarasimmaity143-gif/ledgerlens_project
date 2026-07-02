FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY streamlit_app.py .

RUN mkdir -p uploads

ENV PORT=8080
EXPOSE 8080

# Cloud Run sets $PORT; default to 8080 for local `docker run`.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
