FROM python:3.11-slim
WORKDIR /app/
COPY requirements.txt .
COPY src/* .
COPY lib/* /usr/lib/parcels/
RUN pip install --no-cache-dir -r requirements.txt
CMD ["python", "main.py"]
