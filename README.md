# Подбор музыки по описанию настроения

MVP веб-сервиса: пользователь описывает настроение или ситуацию и получает подборку треков.

## Запуск

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Откройте http://127.0.0.1:5000. Демо-вход администратора: `admin` / `admin`
(другой пароль задаётся переменной окружения `ADMIN_PASSWORD`).

Тесты: `python -m unittest discover -s tests`

## Возможности

- подбор по настроению, жанру, исполнителю и языку исполнения;
- уточнение запроса, оценка подборки, история;
- каталог треков и статистика для администратора.

## Как устроено

Структура кода повторяет проектную диаграмму классов.

| Пакет или файл | Содержимое |
|---|---|
| `musicselector/model.py` | User, Request, Tag, RequestTag, TrackTag, Track, Artist, Recommendation, SelectionContext |
| `musicselector/abstract.py` | IAiProvider, ICatalogProvider, IMessageController, ISelectionStage, ISelectionTask |
| `musicselector/providers.py` | LlmProvider, CatalogDbProvider, MessageSourceProvider, ConfigurationProvider |
| `musicselector/selection.py` | MusicSelectionTask и четыре этапа подбора |
| `musicselector/processor.py` | SelectionProcessor |
| `app.py` | веб-интерфейс (Flask) |

## Ограничения MVP

- `LlmProvider` разбирает запрос по словарю: языковая модель и векторный поиск не подключены.
- Темп, энергичность и позитивность в каталоге заданы приблизительно, для демонстрации.
- Кнопка прослушивания открывает поиск трека в Яндекс Музыке.
- Сервер предназначен для локального запуска.

## Скриншоты

### Подборка треков

![Подборка треков](docs/screenshots/01_selection.png)

### Оценка подборки

![Оценка подборки](docs/screenshots/02_rating.png)

### Уточнение запроса

![Уточнение запроса](docs/screenshots/03_clarify.png)

### История запросов

![История запросов](docs/screenshots/04_history.png)

### Каталог треков

![Каталог треков](docs/screenshots/05_catalog.png)

### Редактирование трека

![Редактирование трека](docs/screenshots/06_edit_track.png)

### Статистика

![Статистика](docs/screenshots/07_stats.png)

