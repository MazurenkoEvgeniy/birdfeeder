'use strict';

const info = document.querySelector('#review-status');
const fragment = location.hash.slice(1);
if (/^[a-zA-Z0-9_-]{43}$/.test(fragment)) {
  sessionStorage.setItem('feeder-review-key', fragment);
}
if (fragment) history.replaceState(null, '', location.pathname);

const captions = {pending: 'Ждёт решения', approved: 'Подтверждён', rejected: 'Отклонён'};
const dateFormat = new Intl.DateTimeFormat('ru-RU', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Moscow'
});
function dateAt(value) {
  return dateFormat.format(new Date(value * 1000));
}
function textTag(tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  return element;
}
function render(container, reviews) {
  if (!reviews.length) return;
  const section = document.querySelector(container);
  const list = section.querySelector('ul');
  for (const review of reviews) {
    const item = textTag('li', '');
    item.append(textTag('h3', review.name));
    item.append(textTag('p', `${captions[review.status]} · ${dateAt(review.decided || review.created)} МСК`));
    const videos = document.createElement('ul');
    for (const record of review.evidence) {
      const row = textTag('li', `${dateAt(record.at)} МСК · ${Math.round(record.score * 100)}%${record.rejected ? ' · метка отклонена' : ''} · `);
      if (typeof record.video === 'string' && /^https:\/\/t\.me\/[a-zA-Z0-9_]+\/[0-9]+$/.test(record.video)) {
        const link = textTag('a', 'Смотреть ролик');
        link.href = record.video;
        link.rel = 'noreferrer';
        row.append(link);
      } else {
        row.append('Ролик пока недоступен');
      }
      videos.append(row);
    }
    item.append(videos);
    list.append(item);
  }
  section.hidden = false;
}

async function load() {
  const key = sessionStorage.getItem('feeder-review-key');
  if (!key) {
    info.textContent = 'Открой эту страницу по кнопке «История проверок» в личном сообщении бота.';
    return;
  }
  try {
    const response = await fetch('/reviews/data', {headers: {Authorization: 'Bearer ' + key}, cache: 'no-store'});
    if (response.status === 401) {
      sessionStorage.removeItem('feeder-review-key');
      info.textContent = 'Открой свежую ссылку из личного сообщения бота.';
      return;
    }
    if (!response.ok) throw new Error('Review request failed');
    const {reviews} = await response.json();
    info.textContent = reviews.length ? 'Подтверждай или отклоняй определения в Telegram.' : 'Заявок пока нет.';
    render('#pending', reviews.filter(row => row.status === 'pending'));
    render('#history', reviews.filter(row => row.status !== 'pending'));
  } catch {
    info.textContent = 'Не удалось загрузить заявки. Обнови страницу чуть позже.';
  }
}
load();
