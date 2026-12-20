# Telegram Booking Bot — бот онлайн-записи для малого бизнеса

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/Dependencies-Zero%20(stdlib)-22C55E)
![Database](https://img.shields.io/badge/Database-SQLite-003B57?logo=sqlite&logoColor=white)
![Tests](https://github.com/Derse123/tg-booking-bot/actions/workflows/ci.yml/badge.svg)
![License](https://img.shields.io/badge/License-MIT-blue)

Готовый Telegram-бот для круглосуточной онлайн-записи клиентов без сторонних библиотек и платных подписок (CRM/YCLIENTS). Написан на чистом Python 3 (стандартная библиотека + SQLite), перенастраивается под любой малый бизнес за 2 минуты через один JSON-файл.

**Интерактивное демо прямо в браузере (GitHub Pages):** [https://derse123.github.io/tg-booking-bot/](https://derse123.github.io/tg-booking-bot/)

## Что умеет бот

- **Запись в 5 кликов через инлайн-кнопки:** выбор услуги, мастера, даты (на 7 дней вперёд), свободного слота, ввод имени и телефона.
- **Защита от двойной записи на уровне SQLite:** уникальный индекс `idx_unique_active_slot` исключает запись двух клиентов к одному мастеру на одно время даже при одновременных кликах.
- **Личный кабинет клиента:** просмотр своих активных записей и отмена в 1 клик с мгновенным освобождением слота.
- **Админ-панель прямо в Telegram** (для владельца бизнеса):
  - мгновенные уведомления о новых записях и отменах;
  - `/today` и `/tomorrow` — расписание на сегодня и завтра;
  - `/stats` — статистика заявок и ожидаемая выручка;
  - `/export` — выгрузка базы в `CSV` (UTF-8-SIG, открывается в русском Microsoft Excel сразу по столбцам).
- **3 готовых шаблона бизнеса в комплекте:**
  - `business_config.json` — Барбершоп;
  - `presets/beauty_salon.json` — Студия маникюра и бровей;
  - `presets/auto_service.json` — Автосервис и шиномонтаж.

## Быстрый запуск за 3 шага

1. Создайте бота у `@BotFather` и получите `BOT_TOKEN`.
2. Скопируйте `.env.example` в `.env` и впишите `BOT_TOKEN` и ваш `ADMIN_CHAT_ID` (узнать ID можно у `@userinfobot`).
3. Запустите бота (установка пакетов через `pip` не требуется):

```bash
python run_bot.py
```

Запуск с другим шаблоном бизнеса (например, студия маникюра):

```bash
python run_bot.py --config presets/beauty_salon.json
```

## Запуск тестов

```bash
python -m unittest discover -s tests -v
```

## Структура проекта

```text
run_bot.py                 # Точка входа (long-polling + загрузка .env)
business_config.json       # Конфигурация услуг, мастеров и слотов
presets/                   # Шаблоны для салона красоты и автосервиса
booking_bot/
  config.py                # Валидация и типизация бизнес-конфига
  storage.py               # SQLite-хранилище, защита от овербукинга, экспорт CSV
  telegram_api.py          # Клиент Telegram Bot API (urllib + multipart sendDocument)
  handler.py               # Диалоговая логика (FSM) и админ-команды
docs/
  index.html               # Интерактивный веб-симулятор бота (GitHub Pages)
tests/
  test_booking_bot.py      # Unit и E2E тесты записи, отмены и админ-панели
.github/workflows/ci.yml   # Автоматический прогон тестов в GitHub Actions
```

## Адаптация под ваш бизнес

Нужен похожий бот с интеграцией в Google Таблицы, напоминаниями клиентам за 2 часа, онлайн-оплатой или переносом на сервер 24/7 — напишите в Telegram (контакт в профиле [Derse123](https://github.com/Derse123)).
