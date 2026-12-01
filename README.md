# Perde

Bir kişiye özel, düşük gecikmeli ekran yayını. İzleyici linki açar, karşısına sade bir oynatıcı çıkar.

İki yayın yolu var:

- **Tarayıcıdan paylaşım**: görüntü tarayıcıdan tarayıcıya doğrudan gider (WebRTC, P2P). Sunucu yalnızca iki tarafı buluşturur.
- **OBS**: OBS yayını WHIP ile sunucuya gönderir, gömülü [MediaMTX](https://github.com/bluenviron/mediamtx) izleyiciye WebRTC ile aktarır.

## Kim ne yapabilir

- **Yayın açmak:** yalnızca `HOST_KEY` ortam değişkenindeki anahtarı bilen. Sayfa açılışta bu anahtarı sorar; OBS'te aynı anahtar Bearer Token olarak girilir (sunucu adresiyle birlikte **Ayarlar** sekmesinde hazır durur).
- **İzlemek:** yalnızca izleme linkini bilen. Link hiçbir yerde listelenmez ve tahmin edilemez (liste dışı yayın gibi). Anahtardan tek yönlü türetilir; linkten anahtar çıkarılamaz. **Ayarlar → Linki yenile** eski linki geçersiz kılar.
- OBS yayınını izlemek için de sayfadan bağlanmak gerekir; izleyiciler sayılır ve `MAX_VIEWERS` ile sınırlanır.

`HOST_KEY` tanımlı değilse siteyi açan herkes kendi odasını kurabilir; bu yalnızca yerel deneme içindir.

## Çalıştırma

```sh
docker build -t perde .
docker run -p 3000:3000 -p 8189:8189/udp -p 8189:8189/tcp \
  -e HOST_KEY=<en az 16 karakterlik gizli anahtar> -e PUBLIC_IP=<sunucu IP> perde
```

- `3000`: sayfa ve sinyal. HTTPS veren bir proxy arkasında olmalı (ekran paylaşımı güvenli bağlam ister).
- `8189` (UDP ve TCP): OBS yolunun medya portu. Proxy'den geçmez, doğrudan açık olmalı.

Docker olmadan: `pip install -r requirements.txt && python server.py`. `mediamtx` bulunamazsa OBS girişi kapalı kalır, tarayıcıdan paylaşım çalışır.

## Ortam değişkenleri

| Değişken | Açıklama |
| --- | --- |
| `HOST_KEY` | Yayın anahtarı, en az 16 karakter. Yayın açmayı bu anahtara kilitler |
| `PORT` | Sayfa portu (varsayılan 3000) |
| `PUBLIC_IP` | OBS yolu için sunucunun dışarıdan görünen IP adresi |
| `MAX_VIEWERS` | Oda başına izleyici sınırı (varsayılan 5) |
| `TURN_URLS`, `TURN_USERNAME`, `TURN_CREDENTIAL` | Tarayıcı yolu için isteğe bağlı TURN sunucusu |
