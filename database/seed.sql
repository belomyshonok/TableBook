-- Example restaurant layout. Safe to run more than once.
INSERT INTO restaurant_zones (name, description, display_order) VALUES
    ('Основной зал', 'Столики в основном зале ресторана', 1),
    ('У окна', 'Столики рядом с окнами', 2),
    ('VIP-зона', 'Отдельная зона для небольших компаний', 3),
    ('Терраса', 'Столики на открытой террасе', 4)
ON CONFLICT (name) DO UPDATE
SET description = EXCLUDED.description, display_order = EXCLUDED.display_order;

INSERT INTO restaurant_tables (table_number, zone_id, capacity, description, map_x, map_y)
SELECT v.table_number, z.zone_id, v.capacity, v.description, v.map_x, v.map_y
  FROM (VALUES
    (1, 'Основной зал', 2, 'Стол на двоих', 1, 1),
    (2, 'Основной зал', 4, 'Стол на четверых', 2, 1),
    (3, 'Основной зал', 6, 'Большой стол', 3, 1),
    (4, 'У окна', 2, 'Стол у окна', 1, 2),
    (5, 'У окна', 4, 'Стол у окна на четверых', 2, 2),
    (6, 'VIP-зона', 6, 'Отдельная зона', 3, 2),
    (7, 'Терраса', 4, 'Стол на террасе', 1, 3),
    (8, 'Терраса', 8, 'Большой стол на террасе', 2, 3)
  ) AS v(table_number, zone_name, capacity, description, map_x, map_y)
  JOIN restaurant_zones z ON z.name = v.zone_name
ON CONFLICT (table_number) DO UPDATE
SET zone_id = EXCLUDED.zone_id, capacity = EXCLUDED.capacity,
    description = EXCLUDED.description, map_x = EXCLUDED.map_x, map_y = EXCLUDED.map_y;

INSERT INTO guests (full_name, phone, email) VALUES
    ('Анна Смирнова', '+7-900-000-00-01', 'anna@example.test'),
    ('Иван Петров', '+7-900-000-00-02', 'ivan@example.test')
ON CONFLICT (phone) DO UPDATE SET full_name = EXCLUDED.full_name, email = EXCLUDED.email;
