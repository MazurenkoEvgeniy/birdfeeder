CREATE TABLE ai_analyses(id TEXT PRIMARY KEY,visit_id TEXT NOT NULL REFERENCES visits(id),model TEXT,model_version TEXT,status TEXT NOT NULL,analyzed_at REAL,last_error TEXT,result_json TEXT CHECK(result_json IS NULL OR json_valid(result_json)),created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)));

CREATE TABLE bird_observations(id TEXT PRIMARY KEY,analysis_id TEXT NOT NULL REFERENCES ai_analyses(id),species_id TEXT REFERENCES species(id),bird_count INTEGER CHECK(bird_count>=0),confidence REAL CHECK(confidence BETWEEN 0 AND 1),created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)));

CREATE TABLE cameras(id TEXT PRIMARY KEY,name TEXT NOT NULL,latitude REAL,longitude REAL,timezone TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL);

CREATE TABLE clips(id TEXT PRIMARY KEY,camera_id TEXT NOT NULL REFERENCES cameras(id),started_at REAL NOT NULL,ended_at REAL NOT NULL,duration_seconds REAL NOT NULL CHECK(duration_seconds>=0),size_bytes INTEGER,local_path TEXT,path TEXT UNIQUE,status TEXT NOT NULL,expires_at REAL,deleted_at REAL,sent INTEGER NOT NULL DEFAULT 0,legacy INTEGER NOT NULL DEFAULT 0,ts REAL GENERATED ALWAYS AS (ended_at) VIRTUAL,duration REAL GENERATED ALWAYS AS (duration_seconds) VIRTUAL,created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)));

CREATE TABLE collection_sessions(id TEXT PRIMARY KEY,camera_id TEXT NOT NULL REFERENCES cameras(id),started_at REAL NOT NULL,ended_at REAL,end_reason TEXT,last_heartbeat_at REAL NOT NULL,created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)));

CREATE TABLE meta(k TEXT PRIMARY KEY,v TEXT);

CREATE TABLE observation_days(id TEXT PRIMARY KEY,camera_id TEXT NOT NULL REFERENCES cameras(id),local_date TEXT NOT NULL,dawn_at REAL NOT NULL,dusk_at REAL NOT NULL,report_due_at REAL NOT NULL,report_sent_at REAL,latitude REAL NOT NULL,longitude REAL NOT NULL,timezone TEXT NOT NULL,twilight_depression REAL NOT NULL,created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),UNIQUE(camera_id,local_date));

CREATE TABLE reports(period TEXT PRIMARY KEY,message_id INTEGER);

CREATE TABLE species(id TEXT PRIMARY KEY,russian_name TEXT,scientific_name TEXT UNIQUE,created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)));

CREATE TABLE sync_outbox(sequence INTEGER PRIMARY KEY AUTOINCREMENT,entity_type TEXT NOT NULL,entity_id TEXT NOT NULL,operation TEXT NOT NULL,changed_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),synced_at REAL);

CREATE TABLE telegram_messages(id TEXT PRIMARY KEY,clip_id TEXT NOT NULL REFERENCES clips(id),chat_id TEXT NOT NULL,message_id INTEGER,published_at REAL,status TEXT NOT NULL,last_error TEXT,created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),UNIQUE(chat_id,message_id));

CREATE TABLE temperature_measurements(id TEXT PRIMARY KEY,sensor_id TEXT NOT NULL,observed_at REAL NOT NULL,temperature_c REAL,status TEXT NOT NULL CHECK(status IN ('valid','read_error')),CHECK((status='valid' AND temperature_c BETWEEN -55 AND 125) OR (status='read_error' AND temperature_c IS NULL)));

CREATE TABLE visit_clips(id TEXT PRIMARY KEY,visit_id TEXT NOT NULL REFERENCES visits(id),clip_id TEXT NOT NULL REFERENCES clips(id),created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)));

CREATE TABLE visits(id TEXT PRIMARY KEY,camera_id TEXT NOT NULL REFERENCES cameras(id),started_at REAL NOT NULL,ended_at REAL,source TEXT NOT NULL,end_reason TEXT,bird_detected INTEGER CHECK(bird_detected IN (0,1) OR bird_detected IS NULL),bird_count INTEGER CHECK(bird_count>=0 OR bird_count IS NULL),ai_status TEXT NOT NULL DEFAULT 'pending',latest_ai_analysis_id TEXT REFERENCES ai_analyses(id),legacy INTEGER NOT NULL DEFAULT 0,ts REAL GENERATED ALWAYS AS (started_at) VIRTUAL,created_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)),updated_at REAL NOT NULL DEFAULT (CAST(strftime('%s','now') AS REAL)), temperature_measurement_id TEXT REFERENCES temperature_measurements(id),CHECK(ended_at IS NULL OR ended_at>=started_at));

CREATE INDEX ai_visit_time ON ai_analyses(visit_id,created_at);

CREATE INDEX clips_camera_time ON clips(camera_id,started_at);

CREATE INDEX outbox_pending ON sync_outbox(synced_at,sequence);

CREATE INDEX temperature_sensor_time ON temperature_measurements(sensor_id,observed_at);

CREATE UNIQUE INDEX visit_clips_unique ON visit_clips(visit_id,clip_id);

CREATE INDEX visits_camera_time ON visits(camera_id,started_at);

CREATE TRIGGER ai_analyses_delete_sync AFTER DELETE ON ai_analyses BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('ai_analyses',old.id,'delete'); END;

CREATE TRIGGER ai_analyses_insert_sync AFTER INSERT ON ai_analyses BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('ai_analyses',new.id,'insert'); END;

CREATE TRIGGER ai_analyses_update_sync AFTER UPDATE ON ai_analyses BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('ai_analyses',new.id,'update'); END;

CREATE TRIGGER bird_observations_delete_sync AFTER DELETE ON bird_observations BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('bird_observations',old.id,'delete'); END;

CREATE TRIGGER bird_observations_insert_sync AFTER INSERT ON bird_observations BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('bird_observations',new.id,'insert'); END;

CREATE TRIGGER bird_observations_update_sync AFTER UPDATE ON bird_observations BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('bird_observations',new.id,'update'); END;

CREATE TRIGGER cameras_delete_sync AFTER DELETE ON cameras BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('cameras',old.id,'delete'); END;

CREATE TRIGGER cameras_insert_sync AFTER INSERT ON cameras BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('cameras',new.id,'insert'); END;

CREATE TRIGGER cameras_update_sync AFTER UPDATE ON cameras BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('cameras',new.id,'update'); END;

CREATE TRIGGER clips_delete_sync AFTER DELETE ON clips BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('clips',old.id,'delete'); END;

CREATE TRIGGER clips_insert_sync AFTER INSERT ON clips BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('clips',new.id,'insert'); END;

CREATE TRIGGER clips_update_sync AFTER UPDATE ON clips BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('clips',new.id,'update'); END;

CREATE TRIGGER collection_sessions_delete_sync AFTER DELETE ON collection_sessions BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('collection_sessions',old.id,'delete'); END;

CREATE TRIGGER collection_sessions_insert_sync AFTER INSERT ON collection_sessions BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('collection_sessions',new.id,'insert'); END;

CREATE TRIGGER collection_sessions_update_sync AFTER UPDATE ON collection_sessions BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('collection_sessions',new.id,'update'); END;

CREATE TRIGGER observation_days_delete_sync AFTER DELETE ON observation_days BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('observation_days',old.id,'delete'); END;

CREATE TRIGGER observation_days_insert_sync AFTER INSERT ON observation_days BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('observation_days',new.id,'insert'); END;

CREATE TRIGGER observation_days_update_sync AFTER UPDATE ON observation_days BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('observation_days',new.id,'update'); END;

CREATE TRIGGER species_delete_sync AFTER DELETE ON species BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('species',old.id,'delete'); END;

CREATE TRIGGER species_insert_sync AFTER INSERT ON species BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('species',new.id,'insert'); END;

CREATE TRIGGER species_update_sync AFTER UPDATE ON species BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('species',new.id,'update'); END;

CREATE TRIGGER telegram_messages_delete_sync AFTER DELETE ON telegram_messages BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('telegram_messages',old.id,'delete'); END;

CREATE TRIGGER telegram_messages_insert_sync AFTER INSERT ON telegram_messages BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('telegram_messages',new.id,'insert'); END;

CREATE TRIGGER telegram_messages_update_sync AFTER UPDATE ON telegram_messages BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('telegram_messages',new.id,'update'); END;

CREATE TRIGGER temperature_delete_sync AFTER DELETE ON temperature_measurements BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('temperature_measurements',old.id,'delete'); END;

CREATE TRIGGER temperature_insert_sync AFTER INSERT ON temperature_measurements BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('temperature_measurements',new.id,'insert'); END;

CREATE TRIGGER temperature_update_sync AFTER UPDATE ON temperature_measurements BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('temperature_measurements',new.id,'update'); END;

CREATE TRIGGER visit_clips_delete_sync AFTER DELETE ON visit_clips BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('visit_clips',old.id,'delete'); END;

CREATE TRIGGER visit_clips_insert_sync AFTER INSERT ON visit_clips BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('visit_clips',new.id,'insert'); END;

CREATE TRIGGER visit_clips_update_sync AFTER UPDATE ON visit_clips BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('visit_clips',new.id,'update'); END;

CREATE TRIGGER visits_delete_sync AFTER DELETE ON visits BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('visits',old.id,'delete'); END;

CREATE TRIGGER visits_insert_sync AFTER INSERT ON visits BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('visits',new.id,'insert'); END;

CREATE TRIGGER visits_temperature AFTER INSERT ON visits BEGIN
        UPDATE visits SET temperature_measurement_id=(SELECT CASE WHEN status='valid' AND observed_at>=new.started_at-600 THEN id ELSE NULL END FROM temperature_measurements WHERE sensor_id='28-000000592fb3' AND observed_at<=new.started_at ORDER BY observed_at DESC,id DESC LIMIT 1) WHERE id=new.id;
        END;

CREATE TRIGGER visits_update_sync AFTER UPDATE ON visits BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('visits',new.id,'update'); END;
PRAGMA user_version=3;
