# Модель данных TableBook

## ER-модель

```mermaid
erDiagram
    RESTAURANT_ZONES ||--o{ RESTAURANT_TABLES : contains
    RESTAURANT_TABLES ||--o{ RESERVATIONS : assigned_to
    GUESTS ||--o{ RESERVATIONS : makes
    ADMINISTRATORS o|--o{ RESERVATIONS : manages
    RESERVATIONS ||--o{ RESERVATION_STATUS_HISTORY : records
    ADMINISTRATORS o|--o{ RESERVATION_STATUS_HISTORY : changes

    RESTAURANT_ZONES {
        bigint zone_id PK
        text name UK
        text description
        int display_order
    }
    RESTAURANT_TABLES {
        bigint table_id PK
        int table_number UK
        bigint zone_id FK
        smallint capacity
        int map_x
        int map_y
        boolean is_active
    }
    GUESTS {
        bigint guest_id PK
        text full_name
        text phone UK
        text email
    }
    ADMINISTRATORS {
        bigint administrator_id PK
        text full_name
        text login UK
        text password_hash
        text role
    }
    RESERVATIONS {
        bigint reservation_id PK
        bigint guest_id FK
        bigint table_id FK
        timestamptz starts_at
        timestamptz ends_at
        smallint guest_count
        text status
    }
    RESERVATION_STATUS_HISTORY {
        bigint history_id PK
        bigint reservation_id FK
        text old_status
        text new_status
        timestamptz changed_at
        bigint changed_by_admin_id FK
    }
```

## Бизнес-ограничения

1. Номер столика уникален; вместимость положительна; каждый столик закреплён за одной зоной.
2. У бронирования положительный интервал времени и положительное число гостей.
3. Число гостей не превышает вместимость выбранного активного столика.
4. Новую бронь нельзя создать или перенести на прошедшее время.
5. Для одного столика не могут пересекаться интервалы бронирований со статусом `pending` или `confirmed`. Проверка выполняется исключающим ограничением PostgreSQL, в том числе при конкурентных запросах.
6. Брони со статусами `cancelled`, `completed` и `no_show` столик не блокируют.
7. Каждая смена статуса регистрируется триггером в `reservation_status_history`.

## Формы данных

- Входная форма бронирования: имя, телефон, email при наличии, дата/время начала и окончания, число гостей, выбранный столик.
- Входная форма администрирования: номер столика, зона, вместимость, описание, координаты на схеме; для брони — новый статус и причина изменения.
- Выходные формы перечислены в README и реализованы пунктами консольного меню.
