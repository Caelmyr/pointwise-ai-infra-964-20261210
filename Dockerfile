FROM python:3.11-slim
WORKDIR /app
COPY src /app/src
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
EXPOSE 20520
CMD ["python", "-m", "rowlens", "--state", "/index", "serve", "--host", "0.0.0.0"]
