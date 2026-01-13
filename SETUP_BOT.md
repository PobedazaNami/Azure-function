# 🤖 Инструкция по настройке Telegram бота

## ✅ Что уже готово:

1. **Azure Function с эндпоинтами:**
   - `/api/TelegramWebhook` — принимает события от Telegram
   - `/api/AdminSetLinks` — API для изменения ссылок (опционально)

2. **Функции бота:**
   - ✅ Админ видит кнопки "Обновить ссылки" и "Показать текущие"
   - ✅ Новые подписчики автоматически получают ссылки
   - ✅ Ссылки хранятся в Azure Blob Storage

---

## 🚀 Шаги для запуска:

### 1️⃣ Запустите функцию локально (для теста)

```powershell
func host start
```

Должны появиться эндпоинты:
```
AdminSetLinks: [POST] http://localhost:7071/api/AdminSetLinks
TelegramWebhook: [POST] http://localhost:7071/api/TelegramWebhook
```

---

### 2️⃣ Настройте webhook для Telegram бота

**Вариант A: Локальный тест (через ngrok)**

1. Скачайте [ngrok](https://ngrok.com/download)
2. Запустите туннель:
   ```powershell
   ngrok http 7071
   ```
3. Скопируйте URL (например: `https://abc123.ngrok.io`)
4. Установите webhook:
   ```powershell
   curl "https://api.telegram.org/bot<YOUR_TOKEN>/setWebhook?url=https://abc123.ngrok.io/api/TelegramWebhook"
   ```

**Вариант B: После деплоя в Azure**

1. Задеплойте функцию в Azure (через VS Code: F1 → Deploy to Function App)
2. Скопируйте URL вашей функции (например: `https://yourapp.azurewebsites.net`)
3. Установите webhook:
   ```powershell
   curl.exe --ssl-no-revoke "https://api.telegram.org/bot<YOUR_TOKEN>/setWebhook?url=https://lvivorenda-bwe7gjfyb3cpb0c3.canadacentral-01.azurewebsites.net/api/TelegramWebhook"
   ```

---

### 3️⃣ Включите нужные типы обновлений

Для админ-кнопок достаточно `message` и `callback_query`.

```powershell
$body = @{
    url = "https://lvivorenda-bwe7gjfyb3cpb0c3.canadacentral-01.azurewebsites.net/api/TelegramWebhook"
   allowed_updates = @("message", "callback_query", "chat_member", "my_chat_member", "chat_join_request")
} | ConvertTo-Json

# На Windows иногда падает TLS/keep-alive. Самый надёжный вариант — curl.exe:
curl.exe --ssl-no-revoke -X POST "https://api.telegram.org/bot<YOUR_TOKEN>/setWebhook" `
   -H "Content-Type: application/json" `
   -d $body

# Если хотите именно Invoke-RestMethod, сначала включите TLS 1.2:
# [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
# Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot<YOUR_TOKEN>/setWebhook" -ContentType "application/json" -Body $body
```

---

### 4️⃣ Протестируйте бота

1. **Как админ:**
   - Откройте бота в Telegram
   - Отправьте `/start`
   - Должны появиться кнопки:
     - ✏️ Обновить ссылки
     - 📋 Показать текущие ссылки

2. **Обновление ссылок:**
   - Нажмите "✏️ Обновить ссылки"
   - Отправьте список в формате:
     ```
     📚 Наш канал | https://t.me/yourchannel
     💎 Курсы | https://example.com/courses
     🎁 PDF | https://example.com/file.pdf
     ```

3. **Тест для нового пользователя:**
   - Попросите кого-то подписаться на ваш канал
   - Бот автоматически отправит ссылки в личку

---

## ⚠️ Важно для продакшена:

1. **Задеплойте в Azure:**
   - В VS Code: `F1` → `Azure Functions: Deploy to Function App`
   - Выберите вашу подписку и Function App

2. **Добавьте переменные в Azure:**
   - `TELEGRAM_BOT_TOKEN` = `<YOUR_TOKEN>`
   - `ADMIN_CHAT_ID` = `<ADMIN_ID_1,ADMIN_ID_2>`
   - `AzureWebJobsStorage` = (уже есть)

3. **Установите webhook на Azure URL** (см. Вариант B выше)

---

## 🛠️ Если что-то не работает:

1. **Проверьте webhook:**
   ```powershell
   curl "https://api.telegram.org/bot<YOUR_TOKEN>/getWebhookInfo"
   ```

2. **Посмотрите логи в Azure:**
   - Portal → Function App → Log stream

3. **Локальные логи:**
   - Смотрите вывод `func host start`

---

## ✅ Готово!

Теперь у вас полноценный бот с админкой! 🎉
