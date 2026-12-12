-- TableBook: PostgreSQL schema for restaurant table reservations.
-- Run while connected to the target database as a role allowed to create extensions.

CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE IF NOT EXISTS restaurant_zones (
    zone_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          text NOT NULL UNIQUE,
    description   text,
    display_order integer NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS restaurant_tables (
    table_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    table_number  integer NOT NULL UNIQUE CHECK (table_number > 0),
    zone_id       bigint NOT NULL REFERENCES restaurant_zones(zone_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    capacity      smallint NOT NULL CHECK (capacity > 0),
    description   text,
    map_x         integer NOT NULL DEFAULT 0 CHECK (map_x >= 0),
    map_y         integer NOT NULL DEFAULT 0 CHECK (map_y >= 0),
    is_active     boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS guests (
    guest_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name    text NOT NULL CHECK (length(trim(full_name)) > 0),
    phone        text NOT NULL UNIQUE CHECK (length(trim(phone)) >= 5),
    email        text CHECK (email IS NULL OR position('@' IN email) > 1),
    created_at   timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS administrators (
    administrator_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name        text NOT NULL CHECK (length(trim(full_name)) > 0),
    login            text NOT NULL UNIQUE CHECK (length(trim(login)) >= 3),
    password_hash    text NOT NULL,
    role             text NOT NULL DEFAULT 'admin' CHECK (role IN ('admin', 'manager')),
    is_active        boolean NOT NULL DEFAULT true,
    created_at       timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reservations (
    reservation_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    guest_id             bigint NOT NULL REFERENCES guests(guest_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    table_id             bigint NOT NULL REFERENCES restaurant_tables(table_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    starts_at            timestamptz NOT NULL,
    ends_at              timestamptz NOT NULL,
    guest_count          smallint NOT NULL CHECK (guest_count > 0),
    status               text NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'confirmed', 'cancelled', 'completed', 'no_show')),
    note                 text,
    created_at           timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    changed_by_admin_id  bigint REFERENCES administrators(administrator_id) ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT reservation_valid_interval CHECK (ends_at > starts_at),
    CONSTRAINT reservation_no_overlap
        EXCLUDE USING gist (
            table_id WITH =,
            tstzrange(starts_at, ends_at, '[)') WITH &&
        ) WHERE (status IN ('pending', 'confirmed'))
);

CREATE TABLE IF NOT EXISTS reservation_status_history (
    history_id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reservation_id      bigint NOT NULL REFERENCES reservations(reservation_id) ON DELETE CASCADE,
    old_status          text,
    new_status          text NOT NULL,
    changed_at          timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    changed_by_admin_id bigint REFERENCES administrators(administrator_id) ON DELETE SET NULL,
    reason              text
);

CREATE INDEX IF NOT EXISTS reservations_guest_time_idx ON reservations (guest_id, starts_at DESC);
CREATE INDEX IF NOT EXISTS reservations_status_time_idx ON reservations (status, starts_at);
CREATE INDEX IF NOT EXISTS restaurant_tables_zone_capacity_idx ON restaurant_tables (zone_id, capacity) WHERE is_active;
CREATE INDEX IF NOT EXISTS reservation_history_reservation_idx ON reservation_status_history (reservation_id, changed_at DESC);

CREATE OR REPLACE FUNCTION validate_reservation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    table_capacity smallint;
    table_is_active boolean;
BEGIN
    SELECT capacity, is_active
      INTO table_capacity, table_is_active
      FROM restaurant_tables
     WHERE table_id = NEW.table_id;

    IF NOT FOUND OR NOT table_is_active THEN
        RAISE EXCEPTION 'Столик не найден или отключен';
    END IF;

    IF NEW.guest_count > table_capacity THEN
        RAISE EXCEPTION 'Количество гостей (%) превышает вместимость столика (%)', NEW.guest_count, table_capacity;
    END IF;

    IF TG_OP = 'INSERT'
       OR (NEW.starts_at, NEW.ends_at) IS DISTINCT FROM (OLD.starts_at, OLD.ends_at) THEN
        IF NEW.starts_at <= CURRENT_TIMESTAMP THEN
            RAISE EXCEPTION 'Нельзя создать или перенести бронь на прошедшее время';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS reservations_validate_insert ON reservations;
CREATE TRIGGER reservations_validate_insert
BEFORE INSERT ON reservations
FOR EACH ROW EXECUTE FUNCTION validate_reservation();

DROP TRIGGER IF EXISTS reservations_validate_update ON reservations;
CREATE TRIGGER reservations_validate_update
BEFORE UPDATE OF table_id, starts_at, ends_at, guest_count ON reservations
FOR EACH ROW EXECUTE FUNCTION validate_reservation();

CREATE OR REPLACE FUNCTION record_reservation_status()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO reservation_status_history (reservation_id, old_status, new_status, changed_by_admin_id, reason)
        VALUES (NEW.reservation_id, NULL, NEW.status, NEW.changed_by_admin_id, 'Создание бронирования');
    ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
        INSERT INTO reservation_status_history (reservation_id, old_status, new_status, changed_by_admin_id, reason)
        VALUES (NEW.reservation_id, OLD.status, NEW.status, NEW.changed_by_admin_id, 'Изменение статуса');
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS reservations_status_insert ON reservations;
CREATE TRIGGER reservations_status_insert
AFTER INSERT ON reservations
FOR EACH ROW EXECUTE FUNCTION record_reservation_status();

DROP TRIGGER IF EXISTS reservations_status_update ON reservations;
CREATE TRIGGER reservations_status_update
AFTER UPDATE OF status ON reservations
FOR EACH ROW EXECUTE FUNCTION record_reservation_status();

CREATE OR REPLACE VIEW v_reservations AS
SELECT r.reservation_id, r.starts_at, r.ends_at, r.guest_count, r.status, r.note, r.created_at,
       g.full_name AS guest_name, g.phone, g.email,
       t.table_number, t.capacity, z.name AS zone_name
  FROM reservations r
  JOIN guests g ON g.guest_id = r.guest_id
  JOIN restaurant_tables t ON t.table_id = r.table_id
  JOIN restaurant_zones z ON z.zone_id = t.zone_id;
