# Проверка цен OZON и Wildberries

## Для сотрудников — готовая программа

Не клонируйте ветку с исходным кодом. Готовая версия публикуется отдельно в ветке `distribution`.

Команда для получения только готовой программы:

```bash
git clone --depth 1 --single-branch --branch distribution https://github.com/Kotic-tvoi/OZON_check_price.git PriceChecker
```

В ветке `distribution` находятся только:
- `PriceChecker.exe` — единственный файл запуска;
- `README.txt` — краткая инструкция;
- `_internal/` — библиотеки, необходимые для работы программы.

Папки `exports` и `user_data` создаются программой автоматически. Python и ручная установка зависимостей не нужны. На компьютере должен быть установлен Google Chrome.

## Для разработки

Исходный код и тесты хранятся в ветке `codex/wb-local-prototype`. Папка `tests` нужна GitHub Actions для проверки проекта перед публикацией. В готовую пользовательскую сборку она не попадает.

Сборки: https://github.com/Kotic-tvoi/OZON_check_price/actions
