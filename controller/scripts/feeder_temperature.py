"""Fresh DS18B20 readings and schema v3. No MQTT or camera connections."""
import argparse, math, re, sqlite3, subprocess, time, uuid
from pathlib import Path
SENSOR='28-000000592fb3'

def migrate(c):
    version=c.execute('PRAGMA user_version').fetchone()[0]
    if version==3:return
    if version!=2:raise ValueError('Expected schema v2 or v3')
    # Caller takes an online backup before this transactional migration.
    c.execute('BEGIN IMMEDIATE')
    try:
        c.execute("CREATE TABLE temperature_measurements(id TEXT PRIMARY KEY,sensor_id TEXT NOT NULL,observed_at REAL NOT NULL,temperature_c REAL,status TEXT NOT NULL CHECK(status IN ('valid','read_error')),CHECK((status='valid' AND temperature_c BETWEEN -55 AND 125) OR (status='read_error' AND temperature_c IS NULL)))")
        c.execute('CREATE INDEX temperature_sensor_time ON temperature_measurements(sensor_id,observed_at)')
        c.execute('ALTER TABLE visits ADD COLUMN temperature_measurement_id TEXT REFERENCES temperature_measurements(id)')
        for operation,ref in [('insert','new'),('update','new'),('delete','old')]:
            c.execute(f"CREATE TRIGGER temperature_{operation}_sync AFTER {operation.upper()} ON temperature_measurements BEGIN INSERT INTO sync_outbox(entity_type,entity_id,operation) VALUES ('temperature_measurements',{ref}.id,'{operation}'); END")
        # Select the most recent attempt, including failures; never skip an error
        # to silently reuse an older successful reading. Future values forbidden.
        c.execute("""CREATE TRIGGER visits_temperature AFTER INSERT ON visits BEGIN
        UPDATE visits SET temperature_measurement_id=(SELECT CASE WHEN status='valid' AND observed_at>=new.started_at-600 THEN id ELSE NULL END FROM temperature_measurements WHERE sensor_id='28-000000592fb3' AND observed_at<=new.started_at ORDER BY observed_at DESC,id DESC LIMIT 1) WHERE id=new.id;
        END""")
        c.execute('PRAGMA user_version=3');c.commit()
    except Exception:
        c.rollback();raise

def parse_reading(raw):
    lines=raw.strip().splitlines()
    if len(lines)!=2 or not lines[0].strip().endswith('YES'):raise ValueError('CRC')
    match=re.search(r'\bt=(-?\d+)\s*$',lines[1])
    if not match:raise ValueError('format')
    value=int(match[1])/1000
    # 85 C is a common power-on scratchpad value, unsuitable near this feeder.
    if not math.isfinite(value) or not -55<=value<=125 or value==85:raise ValueError('range/power-on')
    return value

def collect(path,sensor=SENSOR):
    value=None;status='read_error'
    try:
        raw=subprocess.run(['cat',f'/sys/bus/w1/devices/{sensor}/w1_slave'],capture_output=True,text=True,timeout=8,check=True).stdout
        value=parse_reading(raw);status='valid'
    except (OSError,ValueError,subprocess.SubprocessError):pass
    now=time.time()
    with sqlite3.connect(path,timeout=20) as c:
        c.execute('PRAGMA foreign_keys=ON')
        c.execute('INSERT INTO temperature_measurements VALUES(?,?,?,?,?)',(str(uuid.uuid4()),sensor,now,value,status))
    print('TEMPERATURE',status,value,flush=True)

def report_line(c,start,end):
    rows=c.execute('SELECT MIN(temperature_c),AVG(temperature_c),MAX(temperature_c),COUNT(*) FROM temperature_measurements WHERE sensor_id=? AND observed_at>=? AND observed_at<? AND status=\'valid\'',(SENSOR,start,end)).fetchone()
    if not rows[3]:return '\n\n🌡 Температура: нет измерений за световой день.'
    expected=max(1,(end-start)/300)
    note=' · неполные данные' if rows[3]<expected*.9 else ''
    return f'\n\n🌡 Температура: {rows[0]:+.1f}…{rows[2]:+.1f} °C · средняя {rows[1]:+.1f} °C\nИзмерений: {rows[3]}{note}'

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--db',default='/config/.storage/birdfeeder.sqlite3');a=p.parse_args()
    if not Path(a.db).is_file():raise SystemExit('Existing database required')
    collect(a.db)
