FROM bluenviron/mediamtx:1.21.4 AS mediamtx

FROM python:3.13-alpine
WORKDIR /app
COPY --from=mediamtx /mediamtx /usr/local/bin/mediamtx
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py mediamtx.yml ./
COPY public ./public
ENV PORT=3000 PYTHONUNBUFFERED=1
# 3000: sayfa + sinyal (HTTPS proxy arkasina)   8189: OBS yolunun medya portu (dogrudan acilmali)
EXPOSE 3000 8189/udp 8189/tcp
USER nobody
CMD ["python", "server.py"]
