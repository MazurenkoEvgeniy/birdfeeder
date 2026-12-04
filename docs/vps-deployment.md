# Сайт на VPS

Проверенная система — Ubuntu 24.04, Python 3 и nginx. Сам сайт использует стандартную библиотеку Python; Docker и Node.js для его работы не нужны.

## 1. Проверьте сервер

```sh
ss -lntup
df -h /
free -m
systemctl --type=service --state=running
```

Если 443 занят прокси, оставьте его этому сервису и используйте 8443 для сайта. Примеры nginx рассчитаны именно на 80 и 8443. При наличии другого nginx не заменяйте его общую конфигурацию: добавьте отдельный virtual host после проверки портов и server_name.

Нужен домен с A-записью на IP VPS. В примерах используется **feeder.example.com**, который нужно заменить. Для временного адреса можно использовать IP-домен [sslip.io / nip.io](https://nip.io/); доступность такого адреса зависит от внешнего DNS-сервиса.

## 2. Установите код

Установите Python 3, nginx и certbot из официальных пакетов ОС, контролируя автоматический запуск nginx и его конфигурацию. На действующем сервере сначала сохраните конфигурации и исключите попытку занять порты чужих служб.

Из корня репозитория, на VPS под root:

```sh
id birdfeeder || useradd --system --home-dir /var/lib/birdfeeder --shell /usr/sbin/nologin birdfeeder
install -d /opt/birdfeeder/static
install -d -m 700 -o birdfeeder -g birdfeeder /var/lib/birdfeeder
install -d -m 700 /etc/birdfeeder
install -m 644 web/server.py web/ai_store.py web/review_history.py controller/scripts/visit_groups.py /opt/birdfeeder/
install -d -m 700 -o birdfeeder -g birdfeeder /var/lib/birdfeeder/ai
install -m 644 web/static/* /opt/birdfeeder/static/
```

Создайте `/etc/birdfeeder/site.env` по `config/examples/site.env.example` с новым случайным ключом. Он должен совпадать с token на WB. Права — 0600, владелец root. systemd прочитает EnvironmentFile до снижения привилегий.

```sh
chmod 600 /etc/birdfeeder/site.env
install -m 644 deploy/vps/birdfeeder.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now birdfeeder.service
curl --fail http://127.0.0.1:8099/health
```

При первом запуске SQLite-копия сайта создаётся автоматически. Это другая схема, не основная БД WB.

## 3. nginx и HTTPS

Замените домен в двух файлах `deploy/vps/nginx-*.conf`. Сначала установите и включите только HTTP-конфигурацию. Убедитесь, что nginx слушает свободный порт 80, а каталог проверки существует:

```sh
install -d /var/www/birdfeeder-acme
install -m 644 deploy/vps/nginx-http.conf /etc/nginx/sites-available/birdfeeder-http
ln -s /etc/nginx/sites-available/birdfeeder-http /etc/nginx/sites-enabled/birdfeeder-http
nginx -t
```

Не оставляйте конфликтующие `default_server` на 80. После проверки запустите nginx или выполните reload существующего экземпляра. Получите сертификат через [Certbot webroot](https://eff-certbot.readthedocs.io/en/stable/using.html#webroot):

```sh
certbot certonly --webroot -w /var/www/birdfeeder-acme -d feeder.example.com
```

Прочитайте предложения Certbot и укажите адрес для уведомлений. Нужны доступный снаружи порт 80 и правильная публичная DNS-запись. Порт 443 для HTTP-01 не требуется.

Когда файлы сертификата существуют:

```sh
install -m 644 deploy/vps/nginx-https.conf /etc/nginx/sites-available/birdfeeder-https
ln -s /etc/nginx/sites-available/birdfeeder-https /etc/nginx/sites-enabled/birdfeeder-https
nginx -t && systemctl reload nginx
```

Разрешите входящие 80 и 8443 в используемом firewall, сохранив SSH и порты прокси. Не отключайте firewall целиком. Добавьте deploy-hook Certbot, который выполняет `nginx -t && systemctl reload nginx`, и включите `certbot.timer`.

HTTPS-адрес с портом: `https://feeder.example.com:8443/`. Именно его укажите в двух JSON на WB. HTTP-конфигурация перенаправляет туда, кроме ACME-пути.

## 4. Данные и доступ

- Публичный интерфейс и `/api/*` работают без входа.
- `/sync`, `/sync/status`, `/ai/jobs`, `/ai/results` и `/ai/ack` требуют Bearer-ключ, который никогда не отправляется в браузер посетителя.
- `POST /sync/reviews` использует тот же ключ синхронизации. Данные `/reviews/data` требуют отдельный ключ владельца. Ссылку на закрытую страницу бот выдаёт в личном чате. См. [настройку истории](species-review.md).
- Python слушает только loopback 8099; наружу его не открывать.
- nginx принимает пакет не более 16 MB. Превышение лимита при большой начальной истории требует согласованной настройки сервера и проверки объёма данных.
- Сайт выводит явное предупреждение, если WB не присылал данные более трёх минут.

После включения таймера WB проверьте `/api/meta`: `synced_at` должен обновляться. Основной БД, токенов Telegram и паролей камеры на VPS нет. Публичное изображение — один последний JPEG, а не трансляция. Приватные JPEG для BioCLIP временно хранятся отдельно, не имеют публичного маршрута и удаляются после обработки либо по сроку 24 часа. Установка CPU-обработчика и ограничений ресурсов — в [bioclip.md](bioclip.md).

## BioCLIP

Сам сервер сайта использует стандартную библиотеку Python. Модели, зависимости, service/timer и кеш устанавливаются отдельно по [bioclip.md](bioclip.md). Без запущенного AI-обработчика сайт работает, но поступившие задания не распознаются. Не включайте передачу кадров с WB до настройки обработчика.

## Обновление сайта

Сохраните исходники и онлайн-бэкап SQLite. Замените static-файлы; для них перезапуск службы не нужен. При изменении `server.py` перезапустите только `birdfeeder.service`. При изменении nginx сначала выполните `nginx -t`, затем reload. Не перезапускайте Docker и контейнеры прокси ради сайта.

Для подсчёта визитов нужен общий модуль `controller/scripts/visit_groups.py` в `/opt/birdfeeder/visit_groups.py`. Он одинаков на WB и VPS; см. [visits.md](visits.md).
