# Perde

Bir kişiye özel, düşük gecikmeli ekran yayını. İzleyici linki açar, karşısına sade bir oynatıcı çıkar.

İki yayın yolu var:

- **Tarayıcıdan paylaşım**: görüntü tarayıcıdan tarayıcıya doğrudan gider (WebRTC, P2P). Sunucu yalnızca iki tarafı buluşturur.
- **OBS**: OBS yayını WHIP ile sunucuya gönderir, gömülü [MediaMTX](https://github.com/bluenviron/mediamtx) izleyiciye WebRTC ile aktarır.

Oda kimliği yayıncının tarayıcısında üretilen anahtardan türetilir: linki bilen izler, yalnızca anahtarı bilen yayınlar. OBS için sunucu adresi ve Bearer Token sayfanın **Ayarlar** sekmesindedir.

## Çalıştırma

```sh
docker build -t perde .
docker run -p 3000:3000 -p 8189:8189/udp -p 8189:8189/tcp -e PUBLIC_IP=<sunucu IP> perde
```

- `3000`: sayfa ve sinyal. HTTPS veren bir proxy arkasında olmalı (ekran paylaşımı güvenli bağlam ister).
- `8189` (UDP ve TCP): OBS yolunun medya portu. Proxy'den geçmez, doğrudan açık olmalı.

Docker olmadan: `pip install -r requirements.txt && python server.py`. `mediamtx` bulunamazsa OBS girişi kapalı kalır, tarayıcıdan paylaşım çalışır.

## Ortam değişkenleri

| Değişken | Açıklama |
| --- | --- |
| `PORT` | Sayfa portu (varsayılan 3000) |
| `PUBLIC_IP` | OBS yolu için sunucunun dışarıdan görünen IP adresi |
| `MAX_VIEWERS` | Oda başına izleyici sınırı (varsayılan 5) |
| `TURN_URLS`, `TURN_USERNAME`, `TURN_CREDENTIAL` | Tarayıcı yolu için isteğe bağlı TURN sunucusu |
