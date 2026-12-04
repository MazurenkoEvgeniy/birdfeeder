# Установка на WB и Home Assistant

## Предварительные условия

- Linux на Wiren Board с systemd, Docker и Mosquitto.
- Home Assistant Container с именем `homeassistant`, его `/config` смонтирован в `/mnt/data/.HA` на хосте.
- Камера с ONVIF motion-событиями и RTSP H.264. Проверенный профиль — Tapo C310, stream1, RTSP 554, ONVIF 2020.
- Доступ WB к камере, MQTT и Telegram через существующий прокси.
- В контейнере доступны `ffmpeg`, `ffprobe`, Astral, Paho MQTT 2.x и python-telegram-bot с SOCKS-поддержкой.

Проверьте существующие зависимости, не обновляя HA:

```sh
docker exec homeassistant ffmpeg -version
docker exec homeassistant ffprobe -version
docker exec homeassistant python3 -c 'import astral, paho.mqtt.client, telegram; from telegram.request import HTTPXRequest; print("dependencies OK")'
```

`requirements-controller.txt` описывает совместимые семейства зависимостей, но не является командой для принудительной переустановки пакетов Home Assistant. При недостающих зависимостях используйте подготовленный образ на базе нужной версии HA. Ручной `pip install` внутри контейнера может конфликтовать с HA и исчезнет при пересоздании контейнера.

## 1. Камера и Home Assistant

В Tapo создайте локальную учётную запись камеры. В HA добавьте [ONVIF](https://www.home-assistant.io/integrations/onvif/) через «Настройки → Устройства и службы». Убедитесь, что датчик движения реально меняет `off`/`on`. Имя сущности может отличаться от `binary_sensor.tapo_c310_cell_motion_detection`; поправьте `homeassistant/automation.yaml`.

Настройте [MQTT](https://www.home-assistant.io/integrations/mqtt/) на брокер WB. Профиль предполагает, что loopback контейнера ведёт на брокер хоста (обычно Docker host network). При другой сети задайте достижимый адрес в `mqtt_host`. Не открывайте анонимный брокер в Интернет.

В существующей интеграции [Telegram bot](https://www.home-assistant.io/integrations/telegram_bot/) должны быть основной бот и его proxy_url. Отдельного бота кормушки добавьте администратором нужного канала с правом публикации. Основному боту напишите `/start` в чате для ошибок.

Добавьте **только одну** автоматизацию из `homeassistant/automation.yaml` через редактор HA либо аккуратно объедините её с существующим `automations.yaml`. Не заменяйте весь файл автоматизаций. Перезагрузите автоматизации через HA и убедитесь, что топик MQTT меняется при движении.

## 2. Резервная копия действующей установки

До замены файлов сохраните scripts, относящиеся к проекту unit-файлы, приватные JSON, `automations.yaml` и онлайн-копию БД. Порядок описан в [operations.md](operations.md). При уже существующей БД не запускайте её инициализацию заново.

## 3. Скопируйте код и настройки

Из корня клона репозитория, под root на WB:

```sh
install -d -m 700 /mnt/data/.HA/.storage
install -d /mnt/data/.HA/scripts
install -m 644 controller/scripts/*.py /mnt/data/.HA/scripts/
```

Для новой установки создайте четыре файла в `/mnt/data/.HA/.storage/` по примерам из `config/examples/`. Заполните координаты, токен и канал кормушки, чат ошибок, адрес сайта и ключ синхронизации. Существующие файлы не перезаписывайте шаблонами.

```sh
chmod 600 /mnt/data/.HA/.storage/birdfeeder-project.json \
  /mnt/data/.HA/.storage/tapo-feeder-location.json \
  /mnt/data/.HA/.storage/tapo-feeder-telegram.json \
  /mnt/data/.HA/.storage/birdfeeder-site-sync.json
```

Для действующей системы перенесите текущий source_id сайта, camera_id БД и адрес страницы отчёта в `birdfeeder-project.json`. Стабильные идентификаторы нельзя менять произвольно.

## 4. Создайте БД только для новой установки

Из корня клона, на хосте WB:

```sh
python3 scripts/init_db.py \
  --path /mnt/data/.HA/.storage/birdfeeder.sqlite3 \
  --schema database/schema.sql \
  --settings /mnt/data/.HA/.storage/birdfeeder-project.json \
  --location /mnt/data/.HA/.storage/tapo-feeder-location.json
```

Скрипт откажется перезаписывать существующий файл, создаст схему v3, камеру и момент начала наблюдений. Старая БД `statistics.sqlite3` не мигрируется автоматически этим скриптом. На действующей системе с уже перенесёнными данными используется `birdfeeder.sqlite3`.

Для существующей схемы v2 используйте `scripts/migrate_temperature.py` с отдельным путём backup, как описано в [temperature.md](temperature.md).

## 5. Службы WB

Проверьте имена контейнера и пути в unit-файлах. Затем:

```sh
install -m 644 controller/systemd/*.service controller/systemd/*.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now wb-tapo-feeder.service
systemctl enable --now wb-tapo-feeder-report.timer wb-tapo-feeder-cleanup.timer
```

Синхронизацию включайте после установки HTTPS-сайта и одинакового ключа на двух узлах:

```sh
systemctl start wb-feeder-site-sync.service
systemctl enable --now wb-feeder-site-sync.timer
```

Для датчика 1-wire установите [сбор температуры](temperature.md) и включите `wb-feeder-temperature.timer`. После подготовки VPS с BioCLIP включите [обработчик кадров](bioclip.md) — `wb-feeder-bioclip.timer`. Они не требуют новых пакетов в контейнере HA.

`wb-tapo-feeder-report.timer` проверяет условия каждую минуту, а не отправляет отчёт каждую минуту. Время отчёта зависит от сумерек. Полная перезагрузка WB или HA для установки не нужна.

После подготовки сайта и бота включите [проверку новых видов владельцем](species-review.md). Рабочую конфигурацию проверки кладите на WB после инициализации её таблиц.

## 6. Проверка

```sh
systemctl is-active wb-tapo-feeder.service wb-tapo-feeder-report.timer \
  wb-tapo-feeder-cleanup.timer wb-feeder-site-sync.timer
journalctl -u wb-tapo-feeder.service -n 30 --no-pager
journalctl -u wb-feeder-site-sync.service -n 20 --no-pager
```

Дождитесь естественного события движения: в БД должен появиться визит, при свободном рабочем слоте — ролик в канале, затем запись на сайте.

Команды ниже **отправляют настоящие сообщения** в настроенный канал:

```sh
docker exec homeassistant python3 /config/scripts/tapo_feeder.py --test
docker exec homeassistant python3 /config/scripts/tapo_feeder_stats.py --test
```

Тест записи может конфликтовать с работающим экземпляром из-за worker.lock. Для контролируемого теста сначала остановите `wb-tapo-feeder.service`, затем запустите тест и снова включите службу. `--test` отчёта обходит обычную защиту от повторной публикации и запускает финальную очистку файлов старше суток. Для проверки текста без отправки используйте перехват `sendtext` в отдельной тестовой среде.

Для постоянных фотографий установить рядом с синхронизатором `feeder_thumbnails.py`; обновить `birdfeeder_site_sync.py`. Сначала обновить VPS: новые API и таблица создаются сайтом автоматически. Не заменять production source_id и настройки переносимыми примерами.
