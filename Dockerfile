# Imagen para la demostración en línea (Railway u otro servidor con Docker)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# rasterio trae GDAL en su rueda, pero necesita libexpat del sistema; libgomp para el cálculo en paralelo
RUN apt-get update \
 && apt-get install -y --no-install-recommends libexpat1 libgomp1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# el puerto llega en PORT; --demo activa los límites de la demostración
CMD ["python", "app/servidor.py", "--sin-navegador", "--demo"]
