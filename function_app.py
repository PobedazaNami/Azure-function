import logging
import json
import os
import requests
import azure.functions as func
from azure.storage.blob import BlobServiceClient

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

APP_VERSION = '2026-01-22-admin-menu-1'

# Константы для работы с хранилищем
STORAGE_CONNECTION_STRING = os.getenv('AzureWebJobsStorage')
CONTAINER_NAME = 'botdata'
LINKS_BLOB_NAME = 'subscription_links.json'
MESSAGE_BLOB_NAME = 'welcome_message.txt'
STATE_BLOB_NAME = 'admin_state.json'
SECTIONS_BLOB_NAME = 'sections.json'
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
# Если true, бот автоматически одобряет заявки на вступление
AUTO_APPROVE_JOIN_REQUESTS = os.getenv('AUTO_APPROVE_JOIN_REQUESTS', 'false').strip().lower() in ('1', 'true', 'yes')
# (опционально) ограничить обработку заявок одним чатом: числовой chat_id или @username
TARGET_JOIN_CHAT = os.getenv('TARGET_JOIN_CHAT', '').strip()
# Список ID админов (через запятую)
ADMIN_IDS = {s.strip() for s in os.getenv('ADMIN_CHAT_ID', '').split(',') if s.strip()}
# Хардкод админ IDs для меню (как в требованиях)
HARDCODED_ADMIN_IDS = {'662790795', '779468335'}


def is_admin(user_id: str) -> bool:
    """Проверяет, является ли пользователь админом"""
    user_id_str = str(user_id).strip()
    return user_id_str in ADMIN_IDS or user_id_str in HARDCODED_ADMIN_IDS


@app.route(route="Diag", methods=["GET"])
def Diag(req: func.HttpRequest) -> func.HttpResponse:
    """Диагностика конфигурации (без секретов)."""
    payload = {
        'ok': True,
        'version': APP_VERSION,
        'storage_set': bool(STORAGE_CONNECTION_STRING),
        'telegram_token_set': bool(TELEGRAM_BOT_TOKEN),
        'admin_ids': sorted([x for x in ADMIN_IDS if x]),
        'hardcoded_admin_ids': sorted([x for x in HARDCODED_ADMIN_IDS if x]),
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


# ============ Функции для работы с секциями ============

def load_sections() -> list:
    """Загружает список секций из Azure Blob Storage."""
    try:
        sections = _download_json_blob(SECTIONS_BLOB_NAME, default=None)
        if sections is None:
            return []
        return sections
    except Exception as e:
        logging.error(f'Ошибка загрузки секций: {str(e)}')
        return []


def save_sections(sections: list) -> None:
    """Сохраняет список секций в Azure Blob Storage."""
    _upload_json_blob(SECTIONS_BLOB_NAME, sections)
    logging.info(f'Сохранено {len(sections)} секций')


def get_section_by_id(section_id: int) -> dict | None:
    """Получает секцию по ID."""
    sections = load_sections()
    for section in sections:
        if section.get('id') == section_id:
            return section
    return None


def update_section(section_id: int, updated_section: dict) -> bool:
    """Обновляет секцию по ID."""
    sections = load_sections()
    for i, section in enumerate(sections):
        if section.get('id') == section_id:
            sections[i] = updated_section
            save_sections(sections)
            return True
    return False


def delete_section(section_id: int) -> bool:
    """Удаляет секцию по ID."""
    sections = load_sections()
    for i, section in enumerate(sections):
        if section.get('id') == section_id:
            sections.pop(i)
            save_sections(sections)
            return True
    return False


def create_section(header: str = '') -> dict:
    """Создаёт новую секцию с уникальным ID."""
    sections = load_sections()
    max_id = max([s.get('id', 0) for s in sections], default=0)
    new_section = {
        'id': max_id + 1,
        'header': header,
        'buttons': []
    }
    sections.append(new_section)
    save_sections(sections)
    return new_section


def add_button_to_section(section_id: int, button_text: str, button_url: str = '') -> bool:
    """Добавляет кнопку в секцию."""
    sections = load_sections()
    for section in sections:
        if section.get('id') == section_id:
            buttons = section.get('buttons', [])
            max_btn_id = max([b.get('id', 0) for b in buttons], default=0)
            buttons.append({
                'id': max_btn_id + 1,
                'text': button_text,
                'url': button_url
            })
            section['buttons'] = buttons
            save_sections(sections)
            return True
    return False


def update_button_in_section(section_id: int, button_id: int, text: str = None, url: str = None) -> bool:
    """Обновляет кнопку в секции."""
    sections = load_sections()
    for section in sections:
        if section.get('id') == section_id:
            for button in section.get('buttons', []):
                if button.get('id') == button_id:
                    if text is not None:
                        button['text'] = text
                    if url is not None:
                        button['url'] = url
                    save_sections(sections)
                    return True
    return False


def delete_button_from_section(section_id: int, button_id: int) -> bool:
    """Удаляет кнопку из секции."""
    sections = load_sections()
    for section in sections:
        if section.get('id') == section_id:
            buttons = section.get('buttons', [])
            for i, button in enumerate(buttons):
                if button.get('id') == button_id:
                    buttons.pop(i)
                    save_sections(sections)
                    return True
    return False


# ============ Функции для работы с состоянием админа ============

def _get_admin_state(admin_id: str) -> dict:
    """Получает полное состояние админа."""
    state = _download_json_blob(STATE_BLOB_NAME, default={})
    return state.get(str(admin_id), {})


def _set_admin_state(admin_id: str, key: str, value) -> None:
    """Устанавливает значение в состоянии админа."""
    state = _download_json_blob(STATE_BLOB_NAME, default={})
    admin_id = str(admin_id)
    if admin_id not in state:
        state[admin_id] = {}
    state[admin_id][key] = value
    _upload_json_blob(STATE_BLOB_NAME, state)


def _clear_admin_state(admin_id: str) -> None:
    """Очищает состояние админа."""
    state = _download_json_blob(STATE_BLOB_NAME, default={})
    admin_id = str(admin_id)
    state[admin_id] = {}
    _upload_json_blob(STATE_BLOB_NAME, state)


def _parse_callback_id(data: str, prefix: str, index: int) -> int | None:
    """Безопасно парсит ID из callback_data."""
    try:
        parts = data.split('_')
        if len(parts) <= index:
            return None
        return int(parts[index])
    except (ValueError, IndexError):
        return None


def _is_valid_url(url: str) -> bool:
    """Проверяет валидность URL."""
    if not url:
        return False
    if not (url.startswith('http://') or url.startswith('https://')):
        return False
    # Проверяем наличие домена
    try:
        from urllib.parse import urlparse
        result = urlparse(url)
        return bool(result.netloc)
    except Exception:
        return False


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
    """Повертає дефолтне привітальне повідомлення."""
    return (
        "✅ *Ласкаво просимо!*\n\n"
        "📋 *Ось ваші посилання:*\n\n"
        "1. [Назва 1](https://example.com/1)\n"
        "2. [Назва 2](https://example.com/2)\n"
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
    """Форматує посилання у красиве повідомлення для Telegram."""
    if not links:
        return "❌ Список посилань порожній"
    
    message = "✅ *Ласкаво просимо!*\n\n📋 *Ось ваші посилання:*\n\n"
    for i, link in enumerate(links, 1):
        message += f"{i}. [{link['title']}]({link['url']})\n"
    
    return message


def edit_telegram_message(chat_id: str, message_id: int, text: str, reply_markup=None):
    """Редактирует сообщение через Telegram Bot API."""
    if not TELEGRAM_BOT_TOKEN:
        logging.error('TELEGRAM_BOT_TOKEN is not set')
        return None
    url = f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/editMessageText'
    payload = {
        'chat_id': chat_id,
        'message_id': message_id,
        'text': text,
        'parse_mode': 'Markdown'
    }
    if reply_markup:
        payload['reply_markup'] = reply_markup
    
    try:
        response = requests.post(url, json=payload, timeout=15)
        if response.status_code != 200:
            logging.error('Telegram editMessageText failed: %s %s', response.status_code, response.text)
            return None
        data = response.json()
        if not data.get('ok', False):
            logging.error('Telegram editMessageText returned ok=false: %s', data)
            return None
        return data
    except Exception as e:
        logging.error('Telegram editMessageText exception: %s', str(e))
        return None


# ============ Построители меню админки ============

def build_main_admin_menu() -> dict:
    """Головне меню адміна."""
    return {
        'inline_keyboard': [
            [{'text': '📝 Керування секціями', 'callback_data': 'admin_sections'}],
            [{'text': '✏️ Змінити повідомлення', 'callback_data': 'update_message'}],
            [{'text': '📋 Показати поточне повідомлення', 'callback_data': 'show_message'}]
        ]
    }


def build_sections_menu() -> dict:
    """Меню керування секціями."""
    sections = load_sections()
    keyboard = []
    
    for section in sections:
        header = section.get('header', '') or f"Секція {section['id']}"
        btn_count = len(section.get('buttons', []))
        keyboard.append([{
            'text': f"📂 {header} ({btn_count} кнопок)",
            'callback_data': f"section_{section['id']}"
        }])
    
    keyboard.append([{'text': '➕ Створити секцію', 'callback_data': 'create_section'}])
    keyboard.append([{'text': '⬅️ Назад', 'callback_data': 'back_to_main'}])
    
    return {'inline_keyboard': keyboard}


def build_section_menu(section_id: int) -> dict:
    """Меню керування конкретною секцією."""
    section = get_section_by_id(section_id)
    if not section:
        return build_sections_menu()
    
    keyboard = []
    
    # Кнопки секції
    for button in section.get('buttons', []):
        btn_text = button.get('text', 'Кнопка')
        has_url = '🔗' if button.get('url') else '❌'
        keyboard.append([{
            'text': f"{btn_text} {has_url}",
            'callback_data': f"btn_{section_id}_{button['id']}"
        }])
    
    # Дії з секцією
    keyboard.append([{'text': '➕ Додати кнопку', 'callback_data': f'add_btn_{section_id}'}])
    keyboard.append([{'text': '✏️ Змінити заголовок', 'callback_data': f'edit_header_{section_id}'}])
    keyboard.append([{'text': '🗑️ Видалити секцію', 'callback_data': f'delete_section_{section_id}'}])
    keyboard.append([{'text': '⬅️ До списку секцій', 'callback_data': 'admin_sections'}])
    
    return {'inline_keyboard': keyboard}


def build_button_menu(section_id: int, button_id: int) -> dict:
    """Меню керування кнопкою."""
    return {
        'inline_keyboard': [
            [{'text': '✏️ Змінити назву', 'callback_data': f'edit_btn_text_{section_id}_{button_id}'}],
            [{'text': '🔗 Змінити посилання', 'callback_data': f'edit_btn_url_{section_id}_{button_id}'}],
            [{'text': '🗑️ Видалити кнопку', 'callback_data': f'delete_btn_{section_id}_{button_id}'}],
            [{'text': '⬅️ До секції', 'callback_data': f'section_{section_id}'}]
        ]
    }


def format_section_message(section: dict) -> str:
    """Форматує інформацію про секцію."""
    header = section.get('header', '') or '(без заголовка)'
    buttons = section.get('buttons', [])
    
    msg = f"📂 *Секція #{section['id']}*\n"
    msg += f"📝 Заголовок: {header}\n\n"
    
    if buttons:
        msg += "*Кнопки:*\n"
        for btn in buttons:
            url = btn.get('url', '') or '(немає посилання)'
            msg += f"• {btn.get('text', 'Кнопка')} → {url}\n"
    else:
        msg += "_Кнопок поки немає_\n"
    
    return msg


def format_button_message(section_id: int, button_id: int) -> str:
    """Форматує інформацію про кнопку."""
    section = get_section_by_id(section_id)
    if not section:
        return "❌ Секцію не знайдено"
    
    for btn in section.get('buttons', []):
        if btn.get('id') == button_id:
            url = btn.get('url', '') or '(немає посилання)'
            return (
                f"🔘 *Кнопка #{button_id}*\n\n"
                f"📝 Назва: {btn.get('text', 'Кнопка')}\n"
                f"🔗 Посилання: {url}\n\n"
                "Оберіть дію:"
            )
    
    return "❌ Кнопку не знайдено"


def build_sections_inline_keyboard() -> dict | None:
    """Строит inline-клавиатуру из секций для показа пользователям."""
    sections = load_sections()
    if not sections:
        return None
    
    keyboard = []
    for section in sections:
        # Добавляем заголовок как кнопку-placeholder (без callback) если есть
        header = section.get('header', '')
        buttons = section.get('buttons', [])
        
        # Добавляем кнопки секции
        for btn in buttons:
            url = btn.get('url', '')
            if url:
                keyboard.append([{
                    'text': btn.get('text', 'Кнопка'),
                    'url': url
                }])
    
    if not keyboard:
        return None
    
    return {'inline_keyboard': keyboard}


def format_sections_message() -> str:
    """Форматирует сообщение с секциями для показа пользователям."""
    sections = load_sections()
    if not sections:
        return ""
    
    msg = ""
    for section in sections:
        header = section.get('header', '')
        if header:
            msg += f"\n{header}\n"
    
    return msg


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
        # Убираем проверку ADMIN_IDS т.к. теперь есть HARDCODED_ADMIN_IDS
        # Но сохраняем логику для информирования если нет админов
        all_admin_ids = ADMIN_IDS.union(HARDCODED_ADMIN_IDS)
        if not all_admin_ids:
            logging.error('No admin IDs configured')
            return func.HttpResponse('No admin IDs configured', status_code=500)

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
                _clear_admin_state(chat_id)
                send_telegram_message(
                    chat_id,
                    '👋 *Адмін-панель*\n\nОберіть дію:',
                    build_main_admin_menu()
                )

            # Якщо чекаємо від адміна список посилань — парсимо і зберігаємо
            elif _is_admin_awaiting_links(chat_id):
                links = parse_links_text(text)
                save_subscription_links(links)
                _set_admin_awaiting_links(chat_id, False)
                send_telegram_message(chat_id, f"✅ Посилання оновлено: {len(links)} шт.")
            
            # Якщо чекаємо від адміна новий текст повідомлення — зберігаємо як є
            elif _is_admin_awaiting_message(chat_id):
                save_welcome_message(text)
                _set_admin_awaiting_message(chat_id, False)
                send_telegram_message(chat_id, "✅ Повідомлення збережено! Користувачі будуть отримувати саме цей текст.")
            
            # Обробка станів адмінського меню
            else:
                admin_state = _get_admin_state(chat_id)
                action = admin_state.get('action')
                
                if action == 'awaiting_section_header':
                    # Створюємо секцію з заголовком (якщо '-' - порожній заголовок)
                    header = '' if text.strip() == '-' else text
                    new_section = create_section(header)
                    _clear_admin_state(chat_id)
                    send_telegram_message(
                        chat_id,
                        f"✅ Секцію створено!\n\n{format_section_message(new_section)}",
                        build_section_menu(new_section['id'])
                    )
                
                elif action == 'awaiting_edit_header':
                    section_id = admin_state.get('section_id')
                    section = get_section_by_id(section_id)
                    if section:
                        # Якщо '-' - порожній заголовок
                        section['header'] = '' if text.strip() == '-' else text
                        update_section(section_id, section)
                        _clear_admin_state(chat_id)
                        send_telegram_message(
                            chat_id,
                            f"✅ Заголовок оновлено!\n\n{format_section_message(section)}",
                            build_section_menu(section_id)
                        )
                    else:
                        _clear_admin_state(chat_id)
                        send_telegram_message(chat_id, "❌ Секцію не знайдено")
                
                elif action == 'awaiting_button_text':
                    section_id = admin_state.get('section_id')
                    add_button_to_section(section_id, text, '')
                    _clear_admin_state(chat_id)
                    section = get_section_by_id(section_id)
                    send_telegram_message(
                        chat_id,
                        f"✅ Кнопку додано!\n\n{format_section_message(section)}",
                        build_section_menu(section_id)
                    )
                
                elif action == 'awaiting_edit_btn_text':
                    section_id = admin_state.get('section_id')
                    button_id = admin_state.get('button_id')
                    update_button_in_section(section_id, button_id, text=text)
                    _clear_admin_state(chat_id)
                    send_telegram_message(
                        chat_id,
                        f"✅ Назву кнопки оновлено!\n\n{format_button_message(section_id, button_id)}",
                        build_button_menu(section_id, button_id)
                    )
                
                elif action == 'awaiting_edit_btn_url':
                    section_id = admin_state.get('section_id')
                    button_id = admin_state.get('button_id')
                    # Покращена валідація URL
                    if not _is_valid_url(text):
                        send_telegram_message(
                            chat_id,
                            "❌ Некоректний URL. Переконайтеся що:\n"
                            "• URL починається з http:// або https://\n"
                            "• URL містить доменне ім'я\n\n"
                            "Спробуйте ще раз:"
                        )
                    else:
                        update_button_in_section(section_id, button_id, url=text)
                        _clear_admin_state(chat_id)
                        send_telegram_message(
                            chat_id,
                            f"✅ Посилання оновлено!\n\n{format_button_message(section_id, button_id)}",
                            build_button_menu(section_id, button_id)
                        )
        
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
            
            # Головне меню
            if data == 'back_to_main':
                _clear_admin_state(chat_id)
                send_telegram_message(
                    chat_id,
                    '👋 *Адмін-панель*\n\nОберіть дію:',
                    build_main_admin_menu()
                )
            
            elif data == 'show_message':
                current_message = load_welcome_message()
                send_telegram_message(
                    chat_id,
                    f"📋 *Поточне повідомлення для користувачів:*\n\n---\n{current_message}\n---"
                )
            
            elif data == 'update_message':
                _set_admin_awaiting_message(chat_id, True)
                send_telegram_message(
                    chat_id,
                    "✏️ Надішліть нове повідомлення одним текстом.\n\n"
                    "Можна використовувати Markdown:\n"
                    "*жирний* _курсив_ [посилання](https://example.com)\n\n"
                    "Все що напишете — користувачі отримають точно так само."
                )
            
            # Меню секцій
            elif data == 'admin_sections':
                _clear_admin_state(chat_id)
                sections = load_sections()
                msg = "📝 *Керування секціями*\n\n"
                if sections:
                    msg += f"Всього секцій: {len(sections)}\n"
                else:
                    msg += "_Секцій поки немає. Створіть першу!_\n"
                send_telegram_message(chat_id, msg, build_sections_menu())
            
            elif data == 'create_section':
                _set_admin_state(chat_id, 'action', 'awaiting_section_header')
                send_telegram_message(
                    chat_id,
                    "📝 *Створення секції*\n\n"
                    "Надішліть заголовок для нової секції.\n"
                    "Можна залишити порожнім (надішліть `-`)"
                )
            
            # Робота з конкретною секцією
            elif data.startswith('section_'):
                section_id = _parse_callback_id(data, 'section_', 1)
                if section_id is None:
                    send_telegram_message(chat_id, "❌ Помилка: невірний формат даних", build_sections_menu())
                else:
                    section = get_section_by_id(section_id)
                    if section:
                        send_telegram_message(
                            chat_id,
                            format_section_message(section),
                            build_section_menu(section_id)
                        )
                    else:
                        send_telegram_message(chat_id, "❌ Секцію не знайдено", build_sections_menu())
            
            elif data.startswith('edit_header_'):
                section_id = _parse_callback_id(data, 'edit_header_', 2)
                if section_id is None:
                    send_telegram_message(chat_id, "❌ Помилка: невірний формат даних", build_sections_menu())
                else:
                    _set_admin_state(chat_id, 'action', 'awaiting_edit_header')
                    _set_admin_state(chat_id, 'section_id', section_id)
                    send_telegram_message(
                        chat_id,
                        "✏️ Надішліть новий заголовок для секції.\n"
                        "Надішліть `-` щоб прибрати заголовок."
                    )
            
            elif data.startswith('delete_section_'):
                section_id = _parse_callback_id(data, 'delete_section_', 2)
                if section_id is None:
                    send_telegram_message(chat_id, "❌ Помилка: невірний формат даних", build_sections_menu())
                else:
                    delete_section(section_id)
                    send_telegram_message(
                        chat_id,
                        "✅ Секцію видалено!",
                        build_sections_menu()
                    )
            
            elif data.startswith('add_btn_'):
                section_id = _parse_callback_id(data, 'add_btn_', 2)
                if section_id is None:
                    send_telegram_message(chat_id, "❌ Помилка: невірний формат даних", build_sections_menu())
                else:
                    _set_admin_state(chat_id, 'action', 'awaiting_button_text')
                    _set_admin_state(chat_id, 'section_id', section_id)
                    send_telegram_message(
                        chat_id,
                        "➕ Надішліть назву для нової кнопки:"
                    )
            
            # Робота з конкретною кнопкою
            elif data.startswith('btn_'):
                section_id = _parse_callback_id(data, 'btn_', 1)
                button_id = _parse_callback_id(data, 'btn_', 2)
                if section_id is None or button_id is None:
                    send_telegram_message(chat_id, "❌ Помилка: невірний формат даних", build_sections_menu())
                else:
                    send_telegram_message(
                        chat_id,
                        format_button_message(section_id, button_id),
                        build_button_menu(section_id, button_id)
                    )
            
            elif data.startswith('edit_btn_text_'):
                section_id = _parse_callback_id(data, 'edit_btn_text_', 3)
                button_id = _parse_callback_id(data, 'edit_btn_text_', 4)
                if section_id is None or button_id is None:
                    send_telegram_message(chat_id, "❌ Помилка: невірний формат даних", build_sections_menu())
                else:
                    _set_admin_state(chat_id, 'action', 'awaiting_edit_btn_text')
                    _set_admin_state(chat_id, 'section_id', section_id)
                    _set_admin_state(chat_id, 'button_id', button_id)
                    send_telegram_message(chat_id, "✏️ Надішліть нову назву для кнопки:")
            
            elif data.startswith('edit_btn_url_'):
                section_id = _parse_callback_id(data, 'edit_btn_url_', 3)
                button_id = _parse_callback_id(data, 'edit_btn_url_', 4)
                if section_id is None or button_id is None:
                    send_telegram_message(chat_id, "❌ Помилка: невірний формат даних", build_sections_menu())
                else:
                    _set_admin_state(chat_id, 'action', 'awaiting_edit_btn_url')
                    _set_admin_state(chat_id, 'section_id', section_id)
                    _set_admin_state(chat_id, 'button_id', button_id)
                    send_telegram_message(
                        chat_id,
                        "🔗 Надішліть посилання для кнопки:\n"
                        "(повинно починатися з http:// або https://)"
                    )
            
            elif data.startswith('delete_btn_'):
                section_id = _parse_callback_id(data, 'delete_btn_', 2)
                button_id = _parse_callback_id(data, 'delete_btn_', 3)
                if section_id is None or button_id is None:
                    send_telegram_message(chat_id, "❌ Помилка: невірний формат даних", build_sections_menu())
                else:
                    delete_button_from_section(section_id, button_id)
                    section = get_section_by_id(section_id)
                    if section:
                        send_telegram_message(
                            chat_id,
                            f"✅ Кнопку видалено!\n\n{format_section_message(section)}",
                            build_section_menu(section_id)
                        )
                    else:
                        send_telegram_message(chat_id, "✅ Кнопку видалено!", build_sections_menu())
        
        return func.HttpResponse('OK', status_code=200)
    
    except Exception as e:
        logging.error(f'Ошибка обработки webhook: {str(e)}')
        return func.HttpResponse('OK', status_code=200)