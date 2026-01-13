import logging
import json
import os
import requests
import azure.functions as func
from azure.storage.blob import BlobServiceClient

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

APP_VERSION = '2026-01-13-admin-ui-1'

# Константы для работы с хранилищем
STORAGE_CONNECTION_STRING = os.getenv('AzureWebJobsStorage')
CONTAINER_NAME = 'botdata'
LINKS_BLOB_NAME = 'subscription_links.json'
MESSAGE_BLOB_NAME = 'welcome_message.txt'
STATE_BLOB_NAME = 'admin_state.json'
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
# Если true, бот автоматически одобряет заявки на вступление
AUTO_APPROVE_JOIN_REQUESTS = os.getenv('AUTO_APPROVE_JOIN_REQUESTS', 'false').strip().lower() in ('1', 'true', 'yes')
# (опционально) ограничить обработку заявок одним чатом: числовой chat_id или @username
TARGET_JOIN_CHAT = os.getenv('TARGET_JOIN_CHAT', '').strip()
# Список ID админов (через запятую)
ADMIN_IDS = {s.strip() for s in os.getenv('ADMIN_CHAT_ID', '').split(',') if s.strip()}


def is_admin(user_id: str) -> bool:
    """Проверяет, является ли пользователь админом"""
    return user_id.strip() in ADMIN_IDS


@app.route(route="Diag", methods=["GET"])
def Diag(req: func.HttpRequest) -> func.HttpResponse:
    """Диагностика конфигурации (без секретов)."""
    payload = {
        'ok': True,
        'version': APP_VERSION,
        'storage_set': bool(STORAGE_CONNECTION_STRING),
        'telegram_token_set': bool(TELEGRAM_BOT_TOKEN),
        'admin_ids': sorted([x for x in ADMIN_IDS if x]),
    }
    return func.HttpResponse(
        json.dumps(payload, ensure_ascii=False),
        mimetype="application/json",
        status_code=200,
    )


def _get_container_client():
    if not STORAGE_CONNECTION_STRING:
        raise RuntimeError('AzureWebJobsStorage is not set')
    blob_service_client = BlobServiceClient.from_connection_string(STORAGE_CONNECTION_STRING)
    container_client = blob_service_client.get_container_client(CONTAINER_NAME)
    try:
        container_client.create_container()
    except Exception:
        pass
    return container_client


def _download_json_blob(blob_name: str, default):
    container_client = _get_container_client()
    blob_client = container_client.get_blob_client(blob_name)
    if not blob_client.exists():
        return default
    blob_data = blob_client.download_blob().readall()
    return json.loads(blob_data.decode('utf-8'))


def _upload_json_blob(blob_name: str, value) -> None:
    container_client = _get_container_client()
    blob_client = container_client.get_blob_client(blob_name)
    blob_client.upload_blob(
        json.dumps(value, ensure_ascii=False, indent=2),
        overwrite=True,
    )


def _set_admin_awaiting_links(admin_id: str, awaiting: bool) -> None:
    state = _download_json_blob(STATE_BLOB_NAME, default={})
    admin_id = str(admin_id)
    state[admin_id] = {'awaiting_links': bool(awaiting)}
    _upload_json_blob(STATE_BLOB_NAME, state)


def _is_admin_awaiting_links(admin_id: str) -> bool:
    state = _download_json_blob(STATE_BLOB_NAME, default={})
    entry = state.get(str(admin_id), {})
    return bool(entry.get('awaiting_links'))


def _set_admin_awaiting_message(admin_id: str, awaiting: bool) -> None:
    state = _download_json_blob(STATE_BLOB_NAME, default={})
    admin_id = str(admin_id)
    if admin_id not in state:
        state[admin_id] = {}
    state[admin_id]['awaiting_message'] = bool(awaiting)
    _upload_json_blob(STATE_BLOB_NAME, state)


def _is_admin_awaiting_message(admin_id: str) -> bool:
    state = _download_json_blob(STATE_BLOB_NAME, default={})
    entry = state.get(str(admin_id), {})
    return bool(entry.get('awaiting_message'))


def save_welcome_message(text: str) -> None:
    """Сохраняет текст приветственного сообщения."""
    container_client = _get_container_client()
    blob_client = container_client.get_blob_client(MESSAGE_BLOB_NAME)
    blob_client.upload_blob(text, overwrite=True)
    logging.info('Сохранено приветственное сообщение')


def load_welcome_message() -> str:
    """Загружает текст приветственного сообщения."""
    try:
        container_client = _get_container_client()
        blob_client = container_client.get_blob_client(MESSAGE_BLOB_NAME)
        if blob_client.exists():
            return blob_client.download_blob().readall().decode('utf-8')
        else:
            return get_default_welcome_message()
    except Exception as e:
        logging.error(f'Ошибка загрузки сообщения: {str(e)}')
        return get_default_welcome_message()


def get_default_welcome_message() -> str:
    """Возвращает дефолтное приветственное сообщение."""
    return (
        "✅ *Добро пожаловать!*\n\n"
        "📋 *Вот ваши ссылки:*\n\n"
        "1. [Название 1](https://example.com/1)\n"
        "2. [Название 2](https://example.com/2)\n"
    )


@app.route(route="AdminSetLinks", methods=["POST"])
def AdminSetLinks(req: func.HttpRequest) -> func.HttpResponse:
    """
    Эндпоинт для админа: заменить список ссылок для подписчиков.
    Ожидается JSON:
    {
        "admin_id": "123456789",
        "links": [
            {"title": "Название", "url": "https://example.com"},
            ...
        ]
    }
    """
    logging.info('Админ-запрос на замену ссылок')

    try:
        req_body = req.get_json()
        admin_id = str(req_body.get('admin_id', ''))
        links = req_body.get('links', [])

        # Проверка прав админа
        if not is_admin(admin_id):
            return func.HttpResponse(
                json.dumps({
                    'success': False,
                    'error': 'Доступ запрещён: вы не админ'
                }, ensure_ascii=False),
                mimetype="application/json",
                status_code=403
            )

        # Валидация формата ссылок
        if not isinstance(links, list):
            raise ValueError("links должен быть массивом")

        for link in links:
            if not isinstance(link, dict) or 'title' not in link or 'url' not in link:
                raise ValueError("Каждая ссылка должна содержать 'title' и 'url'")

        # Сохраняем в Azure Blob Storage
        save_subscription_links(links)

        return func.HttpResponse(
            json.dumps({
                'success': True,
                'message': f'Сохранено {len(links)} ссылок для подписчиков',
                'links': links
            }, ensure_ascii=False),
            mimetype="application/json",
            status_code=200
        )

    except ValueError as e:
        logging.error(f'Ошибка валидации: {str(e)}')
        return func.HttpResponse(
            json.dumps({
                'success': False,
                'error': f'Неверный формат: {str(e)}'
            }, ensure_ascii=False),
            mimetype="application/json",
            status_code=400
        )
    except Exception as e:
        logging.error(f'Ошибка сервера: {str(e)}')
        return func.HttpResponse(
            json.dumps({
                'success': False,
                'error': 'Ошибка сервера'
            }, ensure_ascii=False),
            mimetype="application/json",
            status_code=500
        )


def save_subscription_links(links: list) -> None:
    """
    Сохраняет список ссылок в Azure Blob Storage.
    """
    _upload_json_blob(LINKS_BLOB_NAME, links)
    logging.info(f'Сохранено {len(links)} ссылок в хранилище')


def load_subscription_links() -> list:
    """
    Загружает список ссылок из Azure Blob Storage.
    """
    try:
        links = _download_json_blob(LINKS_BLOB_NAME, default=None)
        if links is None:
            logging.info('Файл ссылок не найден, используем дефолтные')
            return get_default_links()
        logging.info(f'Загружено {len(links)} ссылок из хранилища')
        return links
    
    except Exception as e:
        logging.error(f'Ошибка загрузки ссылок: {str(e)}')
        return get_default_links()


def parse_links_text(text: str) -> list:
    """Парсит список ссылок из текста вида: Название | https://url"""
    links: list[dict] = []
    for raw_line in (text or '').splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if '|' not in line:
            raise ValueError("Каждая строка должна содержать '|' между названием и URL")
        title, url = [p.strip() for p in line.split('|', 1)]
        if not title or not url:
            raise ValueError("Название и URL не должны быть пустыми")
        if not (url.startswith('http://') or url.startswith('https://')):
            raise ValueError(f"URL должен начинаться с http(s)://: {url}")
        links.append({'title': title, 'url': url})
    if not links:
        raise ValueError('Список ссылок пуст')
    return links


def get_default_links() -> list:
    """Возвращает дефолтный список ссылок."""
    return [
        {'title': '🏠 Главная', 'url': 'https://example.com/'},
        {'title': '📖 О нас', 'url': 'https://example.com/about'}
    ]


def send_telegram_message(chat_id: str, text: str, reply_markup=None):
    """Отправляет сообщение через Telegram Bot API."""
    if not TELEGRAM_BOT_TOKEN:
        logging.error('TELEGRAM_BOT_TOKEN is not set')
        return None
    url = f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage'
    payload = {
        'chat_id': chat_id,
        'text': text,
        'parse_mode': 'Markdown'
    }
    if reply_markup:
        payload['reply_markup'] = reply_markup
    
    try:
        response = requests.post(url, json=payload, timeout=15)
        if response.status_code != 200:
            logging.error('Telegram sendMessage failed: %s %s', response.status_code, response.text)
            return None
        data = response.json()
        if not data.get('ok', False):
            logging.error('Telegram sendMessage returned ok=false: %s', data)
            return None
        return data
    except Exception as e:
        logging.error('Telegram sendMessage exception: %s', str(e))
        return None


def answer_callback_query(callback_query_id: str) -> None:
    if not TELEGRAM_BOT_TOKEN:
        return
    url = f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/answerCallbackQuery'
    try:
        requests.post(url, json={'callback_query_id': callback_query_id}, timeout=10)
    except Exception:
        pass


def _notify_admins(text: str) -> None:
    for admin_id in ADMIN_IDS:
        send_telegram_message(admin_id, text)


def approve_chat_join_request(chat_id, user_id) -> bool:
    if not TELEGRAM_BOT_TOKEN:
        return False
    url = f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/approveChatJoinRequest'
    payload = {'chat_id': chat_id, 'user_id': user_id}
    try:
        r = requests.post(url, json=payload, timeout=15)
        data = r.json() if r.content else {}
        ok = bool(data.get('ok'))
        if not ok:
            logging.error('approveChatJoinRequest failed: %s', data)
        return ok
    except Exception as e:
        logging.error('approveChatJoinRequest exception: %s', str(e))
        return False


def format_links_message(links: list) -> str:
    """Форматирует ссылки в красивое сообщение для Telegram."""
    if not links:
        return "❌ Список ссылок пуст"
    
    message = "✅ *Добро пожаловать!*\n\n📋 *Вот ваши ссылки:*\n\n"
    for i, link in enumerate(links, 1):
        message += f"{i}. [{link['title']}]({link['url']})\n"
    
    return message


@app.route(route="TelegramWebhook", methods=["GET", "POST"])
def TelegramWebhook(req: func.HttpRequest) -> func.HttpResponse:
    """
    Webhook для обработки событий от Telegram бота.
    """
    try:
        # Healthcheck: чтобы можно было быстро проверить, что эндпоинт живой
        if req.method == 'GET':
            return func.HttpResponse('OK', status_code=200)

        # Явные ошибки конфигурации (иначе кажется, что "бот молчит")
        if not TELEGRAM_BOT_TOKEN:
            logging.error('TELEGRAM_BOT_TOKEN is not set')
            return func.HttpResponse('TELEGRAM_BOT_TOKEN is not set', status_code=500)
        if not ADMIN_IDS:
            logging.error('ADMIN_CHAT_ID is not set')
            return func.HttpResponse('ADMIN_CHAT_ID is not set', status_code=500)

        update = req.get_json()
        logging.info(f'Получен update от Telegram: {json.dumps(update)}')

        # 1) Заявка на вступление (join request) — именно это событие приходит при "доступ только после подтверждения"
        if 'chat_join_request' in update:
            join = update['chat_join_request']
            chat = join.get('chat', {})
            from_user = join.get('from', {})

            chat_id = chat.get('id')
            chat_username = chat.get('username')
            user_id = from_user.get('id')
            user_first_name = from_user.get('first_name', '')
            user_username = from_user.get('username', '')

            # (опционально) фильтр по конкретному чату
            if TARGET_JOIN_CHAT:
                target = TARGET_JOIN_CHAT
                matches = False
                if str(target).lstrip('@').isdigit() and str(chat_id) == str(target):
                    matches = True
                if chat_username and ('@' + chat_username).lower() == target.lower():
                    matches = True
                if not matches:
                    return func.HttpResponse('OK', status_code=200)

            _notify_admins(
                "📝 *Новая заявка на вступление*\n"
                f"Чат: {chat.get('title', '')} (id: {chat_id})\n"
                f"Пользователь: {user_first_name} @{user_username} (id: {user_id})\n"
                f"Авто-одобрение: {AUTO_APPROVE_JOIN_REQUESTS}"
            )

            if AUTO_APPROVE_JOIN_REQUESTS and chat_id and user_id:
                approve_chat_join_request(chat_id, user_id)

            # Попытка отправить приветственное сообщение в личку: сработает только если пользователь уже нажал Start у бота
            if user_id:
                message_text = load_welcome_message()
                sent = send_telegram_message(str(user_id), message_text)
                if not sent:
                    _notify_admins(
                        "ℹ️ Не смог отправить ссылки пользователю в личку.\n"
                        "Telegram запрещает писать первым — пользователь должен сначала открыть бота и нажать /start."
                    )

            return func.HttpResponse('OK', status_code=200)
        
        # Обработка текстовых сообщений/команд
        if 'message' in update:
            message = update['message']
            chat_id = str(message['chat']['id'])
            text = message.get('text', '')

            # В боте есть функционал только для админа
            if not is_admin(chat_id):
                return func.HttpResponse('OK', status_code=200)
            
            # Команда /start для админа - показываем меню
            if text == '/start':
                keyboard = {
                    'inline_keyboard': [
                        [{'text': '✏️ Изменить сообщение', 'callback_data': 'update_message'}],
                        [{'text': '📋 Показать текущее сообщение', 'callback_data': 'show_message'}]
                    ]
                }
                send_telegram_message(
                    chat_id,
                    '👋 *Админ-панель*\n\nВыберите действие:',
                    keyboard
                )

            # Если ждём от админа список ссылок — парсим и сохраняем
            elif _is_admin_awaiting_links(chat_id):
                links = parse_links_text(text)
                save_subscription_links(links)
                _set_admin_awaiting_links(chat_id, False)
                send_telegram_message(chat_id, f"✅ Ссылки обновлены: {len(links)} шт.")
            
            # Если ждём от админа новый текст сообщения — сохраняем как есть
            elif _is_admin_awaiting_message(chat_id):
                save_welcome_message(text)
                _set_admin_awaiting_message(chat_id, False)
                send_telegram_message(chat_id, "✅ Сообщение сохранено! Юзеры будут получать именно этот текст.")
        
        # Обработка нажатий на кнопки
        elif 'callback_query' in update:
            callback = update['callback_query']
            chat_id = str(callback['from']['id'])
            data = callback['data']
            callback_id = callback.get('id')

            if callback_id:
                answer_callback_query(callback_id)
            
            if not is_admin(chat_id):
                return func.HttpResponse('OK', status_code=200)
            
            if data == 'show_message':
                current_message = load_welcome_message()
                send_telegram_message(
                    chat_id,
                    f"📋 *Текущее сообщение для юзеров:*\n\n---\n{current_message}\n---"
                )
            
            elif data == 'update_message':
                _set_admin_awaiting_message(chat_id, True)
                send_telegram_message(
                    chat_id,
                    "✏️ Отправьте новое сообщение одним текстом.\n\n"
                    "Можно использовать Markdown:\n"
                    "*жирный* _курсив_ [ссылка](https://example.com)\n\n"
                    "Всё что напишете — юзеры получат точно так же."
                )
        
        return func.HttpResponse('OK', status_code=200)
    
    except Exception as e:
        logging.error(f'Ошибка обработки webhook: {str(e)}')
        return func.HttpResponse('OK', status_code=200)