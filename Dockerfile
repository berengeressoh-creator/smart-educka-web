FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY ./smart_educka/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY ./smart_educka/ ./
COPY ./E-commerce/backend/shop ./shop

EXPOSE 8000
