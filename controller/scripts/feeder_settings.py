"""Deployment parameters; secrets stay in HA storage files, never in Git."""
import json, os
from pathlib import Path

def load():
    path=Path(os.environ.get('BIRDFEEDER_SETTINGS','/config/.storage/birdfeeder-project.json'))
    defaults={
      'camera_host':'192.168.42.64', 'camera_id':'tapo-c310-c03a55c9ae97',
      'mqtt_host':'127.0.0.1','mqtt_port':1883,'mqtt_topic':'tapo_feeder/motion',
      'timezone':'Europe/Moscow','rtsp_path':'/stream1',
      'source_id':'birdfeeder-v2', 'site_url':'', 'error_chat_id':None,
    }
    if path.exists():
        values=json.loads(path.read_text())
        if not isinstance(values,dict):raise ValueError('Project settings must be an object')
        defaults.update(values)
    return defaults
