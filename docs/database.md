# База данных v3

Основная БД находится на WB: `/mnt/data/.HA/.storage/birdfeeder.sqlite3`, внутри HA — `/config/.storage/birdfeeder.sqlite3`. Это отдельный файл, не БД Home Assistant и не хранилище WB.

SQLite работает с WAL, foreign_keys включаются для каждого соединения адаптера, busy_timeout — 30 секунд. Время — Unix timestamp UTC, для отображения переводится в московский пояс. Идентификаторы — стабильные строки/UUID; время создания не используется вместо ID.

| Таблица | Смысл |
|---|---|
| cameras | Камера, координаты и пояс |
| visits | Начало/конец каждого события, температура и результат AI |
| clips | Записи, длительность, локальный путь, отправка и удаление |
| visit_clips | Многие визиты ↔ многие записи |
| telegram_messages | chat_id, message_id, статус публикации ролика |
| observation_days | Дата, сумерки, время отчёта и использованные координаты |
| collection_sessions | Подключение сборщика, heartbeat, завершение сессии |
| ai_analyses | Попытки распознавания BioCLIP, модель, версия, JSON результата |
| species | Справочник видов |
| bird_observations | Определённые виды и относительные оценки модели; bird_count пока NULL |
| temperature_measurements | Свежие измерения 1-wire и неудачные попытки чтения |
| sync_outbox | Последовательность изменений для сайта |
| meta | Начало наблюдений и служебные отметки |
| reports | Защита от повторной отправки ежедневного отчёта |

Полная схема, индексы, ограничения и триггеры — [schema.sql](../database/schema.sql).

```mermaid
erDiagram
 cameras ||--o{ visits : has
 cameras ||--o{ clips : records
 cameras ||--o{ observation_days : observes
 cameras ||--o{ collection_sessions : collects
 visits ||--o{ visit_clips : links
 clips ||--o{ visit_clips : links
 clips ||--o{ telegram_messages : publishes
 temperature_measurements ||--o{ visits : measures
 visits ||--o{ ai_analyses : analyzed
 ai_analyses ||--o{ bird_observations : yields
 species ||--o{ bird_observations : identifies
```

`bird_detected`, `bird_count` и `latest_ai_analysis_id` допускают NULL. NULL означает «не определено», а не отсутствие птицы. `ai_status=pending` не означает, что задание уже запущено: это лишь начальное состояние. Обработчик BioCLIP и статусы `queued`, `identified`, `unknown`, `skipped_night`, `expired`, `failed`, `unavailable` описаны в [bioclip.md](bioclip.md).

`legacy=1` отмечает перенесённые старые данные. Конец старого визита и message_id не выдумываются. В `visits.ts`, `clips.ts` и `clips.duration` оставлены генерируемые совместимые поля для отчёта.

При удалении MP4 сохраняется запись clips: `local_path=NULL`, есть `deleted_at`; исторический `path` остаётся для сопоставления. Этот путь не публикуется на сайте. Наличие строки clips не гарантирует доступность MP4 или Telegram-ссылки.

На VPS `/var/lib/birdfeeder/site.sqlite3` содержит таблицы `records(kind,id,data)`, `state(k,v)` и архив JPEG `thumbnails(clip_id,captured_at,jpeg)`. Это ограниченная копия предметных данных, **не двоичная реплика WB**. Подменять ею основную БД нельзя. Разрешённые для передачи поля перечислены в `TABLES` синхронизатора и сервера. Координаты, пути, токены и детали ошибок не передаются.

Проверка целостности:

```sql
PRAGMA quick_check;
PRAGMA foreign_key_check;
SELECT count(*) FROM visits;
SELECT count(*) FROM clips;
SELECT max(sequence) FROM sync_outbox;
```

`quick_check` должен вернуть `ok`, а foreign_key_check — пустой результат. Не удаляйте `sync_outbox` ради уменьшения файла: текущая реализация не поддерживает автоматическую обрезку и использует MAX(sequence) как верхнюю границу синхронизации.


## Схема v3: температура

С 08.11.2026 добавлены `temperature_measurements` и nullable FK `visits.temperature_measurement_id`. Подробности миграции, проверки свежести и обработки ошибок — в [temperature.md](temperature.md). Схема `database/schema.sql` уже включает v3; исходные контрольные суммы v2 сохранены только как история переноса.
