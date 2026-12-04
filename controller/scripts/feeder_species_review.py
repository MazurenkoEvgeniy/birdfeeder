"""Private first-sighting review and evening reminders on Wiren Board."""
import asyncio
import fcntl
import hashlib
import html
import json
import re
import time
from datetime import datetime
from pathlib import Path

from feeder_http import request_json
from feeder_new_species import CATALOG, DB, caption, publish
from feeder_review_store import CONFIG, TZ, is_test_review, open_store, record_choice, reminder_date, seed

OFFSET = 'review:telegram-offset'
CALLBACK = re.compile(r'^fr:(yes|no|next):([a-f0-9]{16}):([a-f0-9-]{36})$')


def evidence_for(conn, ident, include_rejected=False):
    return conn.execute("""SELECT e.*,
        (SELECT message_id FROM telegram_messages
         WHERE clip_id=e.clip_id AND status='sent' AND message_id IS NOT NULL
         ORDER BY published_at DESC LIMIT 1) AS video
        FROM species_review_evidence e WHERE review_id=? AND (? OR rejected=0)
        ORDER BY observed, visit_id""", (ident,include_rejected)).fetchall()


def video_link(settings, evidence):
    return f"https://t.me/{settings['channel_username']}/{int(evidence['video'])}" if evidence['video'] else None


def render(settings, review, evidence, position=0, reminder=False):
    from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Keyboard

    current = evidence[position]
    video = video_link(settings, current)
    owner = int(settings['owner'])
    title = 'Напоминание · новый вид ждёт решения' if reminder else 'Возможный новый вид'
    name = html.escape(review['name'])
    when = datetime.fromtimestamp(current['observed'],TZ)
    text = (f'🔔 <b>{title}</b>\n\n<a href="tg://user?id={owner}">Владелец кормушки</a>, проверь ролик.\n\n'
            f'<b>{name}?</b> · оценка модели {current["score"]:.1%}\n'
            f'{when:%d.%m.%Y, %H:%M} МСК · ролик {position+1} из {len(evidence)}')
    if is_test_review(review):
        text += '\nТестовая заявка. Публикация отключена.'
    elif not video:
        text += '\nВидео пока недоступно.'
    controls = [[Button('▶ Посмотреть ролик', url=video)]] if video else []
    if len(evidence)>1:
        next_visit = evidence[(position+1)%len(evidence)]['visit_id']
        controls.append([Button('Следующий ролик →', callback_data=f"fr:next:{review['id']}:{next_visit}")])
    choice = []
    if video or is_test_review(review):
        choice.append(Button('✅ Подтвердить',callback_data=f"fr:yes:{review['id']}:{current['visit_id']}"))
    choice.append(Button('❌ Отклонить',callback_data=f"fr:no:{review['id']}:{current['visit_id']}"))
    controls.append(choice)
    if settings.get('web_url') and settings.get('web_key'):
        url = settings['web_url'].rstrip('/')+'/reviews#'+settings['web_key']
        controls.append([Button('История проверок', url=url)])
    return text, Keyboard(controls)


async def handle(conn, bot, settings, callback):
    owner = int(settings['owner'])
    parsed = CALLBACK.fullmatch(callback.data or '')
    if callback.data in ('feeder-review-demo:yes','feeder-review-demo:no') and callback.message and callback.from_user.id == owner and callback.message.chat.id == owner:
        label = 'Подтверждено' if callback.data.endswith(':yes') else 'Отклонено'
        await callback.answer('Тестовое решение принято')
        await callback.edit_message_text(f'Тест проверки вида · {label}. Статистика не изменилась.')
        return
    if not parsed or not callback.message or callback.from_user.id != owner or callback.message.chat.id != owner:
        if parsed:
            await callback.answer('Доступно только владельцу кормушки.')
        return
    action, ident, visit = parsed.groups()
    review = conn.execute('SELECT * FROM species_reviews WHERE id=?',(ident,)).fetchone()
    evidence = evidence_for(conn, ident)
    position = next((i for i, row in enumerate(evidence) if row['visit_id']==visit), None)
    if not review or review['status']!='pending' or position is None:
        await callback.answer('Заявка уже закрыта.')
        return
    if action=='next':
        text, keyboard = render(settings,review,evidence,position)
        await callback.answer()
        await callback.edit_message_text(text,parse_mode='HTML',reply_markup=keyboard)
        return
    if action=='yes' and not evidence[position]['video'] and not is_test_review(review):
        await callback.answer('Сначала дождись ролика.',show_alert=True)
        return
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        saved = record_choice(conn,ident,visit,action=='yes')
    if saved:
        remaining = evidence_for(conn, ident) if action=='no' else []
        if remaining:
            text, keyboard = render(settings,review,remaining)
            await callback.answer('Метка на этом ролике отклонена.')
            await callback.edit_message_text(text,parse_mode='HTML',reply_markup=keyboard)
            return
        status = '❌ Метка отклонена'
        if action == 'yes':
            status = '✅ Тест подтверждён' if is_test_review(review) else '✅ Подтверждено · готовится пост'
        await callback.answer('Решение сохранено.')
        await callback.edit_message_text(f'<b>{html.escape(review["name"])}</b>\n{status}',parse_mode='HTML')
    else:
        await callback.answer('Заявка уже закрыта.')


async def process_telegram(conn, settings, demo=False):
    from telegram import Bot
    from telegram.error import BadRequest
    from telegram.request import HTTPXRequest
    from tapo_feeder_stats import config

    actual = json.loads(Path('/config/.storage/tapo-feeder-telegram.json').read_text())
    proxy = config()['proxy_url']
    async with Bot(actual['token'],request=HTTPXRequest(proxy=proxy, connect_timeout=20, read_timeout=45, write_timeout=45),get_updates_request=HTTPXRequest(proxy=proxy, connect_timeout=20, read_timeout=45, write_timeout=45)) as bot:
        if (await bot.get_webhook_info()).url:
            raise RuntimeError('review bot already uses a webhook')
        if demo:
            from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Keyboard
            owner = int(settings['owner'])
            text = (f'🔔 <b>Тест · возможный новый вид</b>\n\n'
                    f'<a href="tg://user?id={owner}">Владелец кормушки</a>, проверь ролик.\n'
                    'Обе кнопки работают в тестовом режиме. Публичный пост они не создадут.')
            keyboard = Keyboard([[Button('✅ Подтвердить',callback_data='feeder-review-demo:yes'),
                                  Button('❌ Отклонить',callback_data='feeder-review-demo:no')]])
            msg = await bot.send_message(owner,text,parse_mode='HTML',reply_markup=keyboard,disable_notification=False)
            print('REVIEW_DEMO_SENT',msg.message_id,flush=True)
            return
        offset = conn.execute('SELECT v FROM meta WHERE k=?',(OFFSET,)).fetchone()
        updates = await bot.get_updates(offset=int(offset[0]) if offset else None,timeout=0)
        for update in updates:
            if update.callback_query:
                try:
                    await handle(conn, bot, settings, update.callback_query)
                except BadRequest:
                    # An expired callback or an edited message must not block newer requests.
                    print('REVIEW_CALLBACK_EXPIRED',flush=True)
            with conn:
                conn.execute('INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)',(OFFSET,str(update.update_id+1)))
        for review in conn.execute("SELECT * FROM species_reviews WHERE status='pending' ORDER BY created").fetchall():
            now = datetime.now(TZ)
            due = reminder_date(review['created'],review['announced'],review['reminded_on'],now)
            if review['announced'] and (is_test_review(review) or not due):
                continue
            evidence = evidence_for(conn, review['id'])
            if not evidence:
                continue
            position = next((i for i,row in enumerate(evidence) if row['video']),0)
            text, keyboard = render(settings,review,evidence,position,reminder=bool(due))
            await bot.send_message(settings['owner'],text,parse_mode='HTML',reply_markup=keyboard,disable_notification=False)
            with conn:
                conn.execute('UPDATE species_reviews SET announced=COALESCE(announced,?),reminded_on=COALESCE(?,reminded_on) WHERE id=?',
                             (int(now.timestamp()),due,review['id']))


def process_publications(conn):
    channel = int(json.loads(Path('/config/.storage/tapo-feeder-telegram.json').read_text())['chat_id'])
    catalog = {row['scientific_name']:row for row in json.loads(CATALOG.read_text())['species']}
    for review in conn.execute("SELECT * FROM species_reviews WHERE publication='ready' ORDER BY decided").fetchall():
        if is_test_review(review):
            continue
        evidence = next((row for row in evidence_for(conn,review['id']) if row['visit_id']==review['selected']),None)
        entry = catalog.get(review['scientific_name'])
        if not evidence or not evidence['video'] or not entry:
            continue
        total = conn.execute("SELECT count(*) FROM meta WHERE k LIKE 'review:known:%'").fetchone()[0]
        text = caption({'started_at':evidence['observed']}, entry,total)
        with conn:
            conn.execute("UPDATE species_reviews SET publication='sending' WHERE id=?",(review['id'],))
        try:
            mid = asyncio.run(publish({'chat_id':channel,'message_id':evidence['video']},text))
        except Exception as exc:
            with conn:
                conn.execute("UPDATE species_reviews SET publication='check_required',public_message=? WHERE id=?",
                             (getattr(exc,'message_id',None),review['id']))
            print('REVIEW_PUBLICATION_CHECK',review['id'],type(exc).__name__,flush=True)
            continue
        with conn:
            conn.execute("UPDATE species_reviews SET publication='sent',public_message=? WHERE id=?",(mid,review['id']))
            conn.execute('INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)',
                         ('new-species:'+review['species_id'],json.dumps({'status':'sent','message_id':mid,'visit_id':review['selected'],'at':time.time()})))


def sync_history(conn, settings):
    if not settings.get('web_url') or not settings.get('web_key'):
        return
    rows = []
    for review in conn.execute('SELECT * FROM species_reviews ORDER BY created DESC'):
        if is_test_review(review):
            continue
        row = {key:review[key] for key in ('id','name','status','created','decided','publication')}
        row['evidence'] = [{'at':e['observed'],'score':e['score'],'video':video_link(settings,e),'rejected':bool(e['rejected'])}
                           for e in evidence_for(conn,review['id'],include_rejected=True)]
        rows.append(row)
    data = {'revision':int(time.time()),'key_hash':hashlib.sha256(settings['web_key'].encode()).hexdigest(),'reviews':rows}
    sync = json.loads(Path('/config/.storage/birdfeeder-site-sync.json').read_text())
    archive_url = settings['web_url'].rstrip('/')
    if archive_url != sync['url'].rstrip('/'):
        sync = dict(sync, url=archive_url, fallback_ips=[])
    request_json(sync, '/sync/reviews', data, timeout=12)


def main():
    if not CONFIG.exists():
        return
    settings = json.loads(CONFIG.read_text())
    with open(CONFIG.with_suffix('.lock'),'w') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with open_store(DB) as conn:
            try:
                asyncio.run(process_telegram(conn,settings))
            finally:
                try:
                    process_publications(conn)
                finally:
                    sync_history(conn,settings)


if __name__ == '__main__':
    import sys
    try:
        if '--initialize' in sys.argv:
            with open_store(DB) as conn:
                seed(conn)
        elif '--demo' in sys.argv:
            with open_store(DB) as conn:
                asyncio.run(process_telegram(conn, json.loads(CONFIG.read_text()), demo=True))
        else:
            main()
    except Exception as exc:
        print('REVIEW_FAILED',type(exc).__name__,flush=True)
        raise SystemExit(1)
