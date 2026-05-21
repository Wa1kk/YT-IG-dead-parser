# YouTube -> Instagram Dead Profile Parser

Парсер проверяет YouTube-каналы из `input.txt`, находит Instagram-ссылку в разделе `/about` и сохраняет каналы, где Instagram-профиль недоступен.

## Что нужно в папке

- `parser.py` - основной скрипт парсера
- `gui.py` - графический интерфейс (новое!)
- `input.txt` - список ссылок YouTube (по 1 ссылке на строку)
- `ig_cookies.json` - cookies Instagram (опционально, но желательно)
- `output.txt` - создается/дополняется автоматически

## Установка

```bash
python3 -m venv venv
source venv/bin/activate  # или "venv\Scripts\activate" на Windows
pip install -r requirements.txt
playwright install chromium
```

## Запуск

### Вариант 1: Графический интерфейс (рекомендуется)

```bash
python gui.py
```

Откроется красивое окно с:
- ✅ Выбором файлов входа/выхода
- ✅ Настройками парсера (workers, max channels)
- ✅ **Конфигурацией SOCKS5 прокси** (host, port, username, password)
- ✅ Кнопками Start/Stop
- ✅ Выводом логов в реальном времени

### Вариант 2: Командная строка

```bash
python parser.py
```

### Полезные аргументы (командная строка)

- `--headful` - запуск с видимым браузером
- `--max 50` - обработать только первые 50 каналов
- `--input my_input.txt` - свой файл входа
- `--output my_output.txt` - свой файл результатов
- `--cookies my_cookies.json` - свой файл cookies
- `--workers 5` - количество параллельных браузеров

**Новое: Поддержка SOCKS5 прокси:**
- `--proxy-enabled` - включить использование SOCKS5 прокси
- `--proxy-host 127.0.0.1` - адрес SOCKS5 прокси-сервера
- `--proxy-port 1080` - порт прокси (по умолчанию 1080)

Пример:

```bash
python parser.py --headful --max 30 --proxy-enabled --proxy-host 93.157.105.184 --proxy-port 12866
```

## Формат результата (`output.txt`)

Каждая строка:

`youtube_url | @instagram_username | instagram_url`

## Важно

- Без cookies Instagram может чаще отдавать ограничения/проверки.
- Стабильность зависит от изменений верстки YouTube/Instagram.
- **SOCKS5 прокси** полезен для избежания блокировок при обработке больших количеств каналов
- Playwright имеет ограничение: SOCKS5 прокси работает без аутентификации (это ограничение Chromium)
- GUI автоматически преобразует введенные данные в комманды для парсера.
