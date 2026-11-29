# Working on Birdfeeder

Read README.md and docs/architecture.md before changing behavior. Documentation is in Russian.

- This repository contains controller code, an HA automation, a SQLite schema and an independent VPS website. Publishing code does not deploy it to WB or VPS.
- Keep actual tokens, proxy passwords, camera credentials, location files, database rows and media outside Git. Run scripts/check_secrets.py before publishing.
- Do not import tapo_feeder.py in tests: top-level code opens locks, starts threads and connects to MQTT. Do not run --test against a real deployment without intentionally sending Telegram messages.
- Use temporary databases and mocked senders. Never publish synthetic MQTT events into a real camera automation during unit tests.
- Preserve camera_id, source_id and outbox cursors when updating an existing deployment. Schema changes require an explicit migration and recovery procedure; init_db.py is for new installations only.
- Sync field allowlists exist in both the controller sync script and web/server.py. Update both when adding fields; never expose whole DB rows automatically.
- Report and website statistics currently differ in gap/coverage rules. Document any reconciliation instead of silently changing one side.
- Keep nginx off an existing proxy's ports; inspect the actual deployment before changing listeners. Do not restart Home Assistant, Docker or the WB controller to update website text.
- Run `PYTHONDONTWRITEBYTECODE=1 python3 scripts/check.py` and `node --check web/static/app.js`. They must not need credentials or write to real /config paths.
- Keep deployment steps, runtime paths, secret examples and known limitations accurate when behavior changes.
- After editing static assets, run `python3 scripts/version_web_assets.py` before deployment and deploy index.html with the changed files. Immutable cache URLs depend on content hashes; never reuse an old hash for new content. Verify with `python3 scripts/version_web_assets.py --check`.
