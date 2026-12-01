# Цифровая система управления складскими запасами

Итоговый проект, тема №7. Flask + SQLite.

## Возможности
- Учёт товаров (CRUD), поиск и фильтры
- Приход и списание с журналом, запрет списания больше остатка
- Отчёты и экспорт в CSV
- Роли: администратор и кладовщик

## Запуск

pip install -r requirements.txt
python app.py

Демо: admin / admin123, store / store123

## Тесты

python -m pytest -q

## Схема БД
- users(id, username, password_hash, role)
- products(id, sku, name, category, unit, price, quantity, min_stock)
- movements(id, product_id, user_id, type, quantity, comment, created_at)
