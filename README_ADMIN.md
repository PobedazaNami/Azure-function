# 🔧 Админка бота — Инструкция

## 📋 Как это работает

Теперь у вас есть **административная панель** для управления ссылками, которые получают новые подписчики.

### Доступные эндпоинты:

1. **`POST /api/AdminSetLinks`** — Сохранить список ссылок
2. **`GET /api/AdminGetLinks`** — Получить текущий список ссылок
3. **`POST /api/ProcessRequest`** — Основной эндпоинт для пользователей (возвращает сохранённые ссылки)

---

## 🔑 Настройка админа

В файле `local.settings.json` (или в настройках Azure Function) укажите:

```json
{
  "ADMIN_CHAT_ID": "662790795"
}
```

Где `123456789` — это **ваш Telegram ID** (chat_id). Его можно узнать через бота [@userinfobot](https://t.me/userinfobot).

---

## 🚀 Примеры использования

### 1️⃣ Сохранить список ссылок (только для админа)

**Запрос:**
```bash
curl -X POST "http://localhost:7071/api/AdminSetLinks" \
  -H "Content-Type: application/json" \
  -d '{
    "admin_id": "123456789",
    "links": [
      {
        "title": "📚 Наш канал",
        "url": "https://t.me/yourchannel"
      },
      {
        "title": "💎 Платные курсы",
        "url": "https://example.com/courses"
      },
      {
        "title": "🎁 Бесплатный PDF",
        "url": "https://example.com/free.pdf"
      }
    ]
  }'
```

**PowerShell:**
```powershell
$body = @{
    admin_id = "123456789"
    links = @(
        @{ title = "📚 Наш канал"; url = "https://t.me/yourchannel" },
        @{ title = "💎 Платные курсы"; url = "https://example.com/courses" },
        @{ title = "🎁 Бесплатный PDF"; url = "https://example.com/free.pdf" }
    )
} | ConvertTo-Json -Depth 3

Invoke-RestMethod -Method Post `
  -Uri "http://localhost:7071/api/AdminSetLinks" `
  -ContentType "application/json" `
  -Body $body
```

**Ответ (успех):**
```json
{
  "success": true,
  "message": "Сохранено 3 ссылок для подписчиков",
  "links": [...]
}
```

---

### 2️⃣ Получить текущий список ссылок

**Запрос:**
```bash
curl "http://localhost:7071/api/AdminGetLinks?admin_id=123456789"
```

**PowerShell:**
```powershell
Invoke-RestMethod -Uri "http://localhost:7071/api/AdminGetLinks?admin_id=123456789"
```

**Ответ:**
```json
{
  "success": true,
  "links": [
    {
      "title": "📚 Наш канал",
      "url": "https://t.me/yourchannel"
    },
    ...
  ]
}
```

---

### 3️⃣ Что получают обычные пользователи

Когда пользователь подписывается на бота, он отправляет запрос на `/api/ProcessRequest`:

**Запрос:**
```bash
curl -X POST "http://localhost:7071/api/ProcessRequest" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "987654321", "message": "подписался"}'
```

**Ответ:**
```json
{
  "success": true,
  "user_id": "987654321",
  "links": [
    {"title": "📚 Наш канал", "url": "https://t.me/yourchannel"},
    {"title": "💎 Платные курсы", "url": "https://example.com/courses"},
    {"title": "🎁 Бесплатный PDF", "url": "https://example.com/free.pdf"}
  ],
  "message": "✅ *Ваша заявка обработана!*\n\n📋 *Вот ваши ссылки:*\n\n1. [📚 Наш канал](https://t.me/yourchannel)\n2. [💎 Платные курсы](https://example.com/courses)\n3. [🎁 Бесплатный PDF](https://example.com/free.pdf)\n\n_Если нужна дополнительная помощь, напишите в поддержку._"
}
```

---

## ⚠️ Безопасность

- **Доступ к админским методам защищён** через проверку `ADMIN_CHAT_ID`.
- Если `admin_id` не совпадает, будет ошибка **403 Forbidden**.
- В продакшене рекомендуется добавить дополнительную авторизацию (например, через API-ключ).

---

## 📦 Где хранятся данные?

Ссылки сохраняются в **Azure Blob Storage**:
- Контейнер: `botdata`
- Файл: `subscription_links.json`

Если хранилище недоступно или файл не создан, функция вернёт дефолтные ссылки из кода.

---

## 🛠️ Локальный запуск

1. **Запустите Functions host:**
   ```powershell
   func host start
   ```

2. **Убедитесь, что в `local.settings.json` указан `ADMIN_CHAT_ID`:**
   ```json
   {
     "ADMIN_CHAT_ID": "ваш_telegram_id"
   }
   ```

3. **Протестируйте эндпоинты** с помощью curl/PowerShell (см. примеры выше).

---

## ✅ Готово!

Теперь вы можете управлять ссылками через API, а новые подписчики будут получать актуальный список автоматически! 🎉
