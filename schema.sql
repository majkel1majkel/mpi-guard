-- ============================================================================
-- MPI GUARD v1.0 - PostgreSQL Database Schema
-- Serwis monitoringu IT dla małych/średnich firm
-- ============================================================================

CREATE DATABASE serwis_db;
\c serwis_db;

-- ============================================================================
-- 1. FIRMY (Klienci - tabela główna)
-- ============================================================================
CREATE TABLE firmy (
    firma_id SERIAL PRIMARY KEY,
    nazwa VARCHAR(100) NOT NULL,
    nip VARCHAR(13) UNIQUE,
    adres TEXT,
    kontakt_email VARCHAR(100),
    api_key VARCHAR(255) NOT NULL UNIQUE,  -- bcrypt hashed
    max_stanowisk INT NOT NULL DEFAULT 10,
    data_rejestracji DATE DEFAULT CURRENT_DATE,
    oplata_jednorazowa DECIMAL(8,2) DEFAULT 500.00,
    oplata_miesieczna DECIMAL(8,2) DEFAULT 399.00,
    status VARCHAR(20) DEFAULT 'aktywna',  -- aktywna, zawieszony, zamkniety
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- ============================================================================
-- 2. KOMPUTERY (Urządzenia klientów - Primary Key: HWID)
-- ============================================================================
CREATE TABLE komputery (
    hwid VARCHAR(64) PRIMARY KEY,  -- SHA256 hash
    firma_id INT NOT NULL REFERENCES firmy(firma_id) ON DELETE CASCADE,
    hostname VARCHAR(100),
    cpu_model VARCHAR(100),
    ram_gb INT,
    dysk_c_gb INT,
    windows_version VARCHAR(50),
    mac_address VARCHAR(17),
    cpu_serial VARCHAR(64),
    motherboard_serial VARCHAR(64),
    security_score INT DEFAULT 0,
    status VARCHAR(20) DEFAULT 'online',  -- online, offline, suspended
    last_seen TIMESTAMP DEFAULT NOW(),
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- ============================================================================
-- 3. DRUKARKI (Sieciowe drukarki - auto-discovery SNMP)
-- ============================================================================
CREATE TABLE drukarki (
    drukarka_id SERIAL PRIMARY KEY,
    firma_id INT NOT NULL REFERENCES firmy(firma_id) ON DELETE CASCADE,
    ip_address INET UNIQUE NOT NULL,
    model VARCHAR(100),
    manufacturer VARCHAR(50),  -- Epson, HP, Brother, Canon, etc
    cyan_level INT DEFAULT 100,
    magenta_level INT DEFAULT 100,
    yellow_level INT DEFAULT 100,
    black_level INT DEFAULT 100,
    status VARCHAR(20) DEFAULT 'online',  -- online, offline, error
    page_count INT DEFAULT 0,
    toner_oid VARCHAR(100),  -- OID string dla tuszu (auto-detect)
    last_scan TIMESTAMP DEFAULT NOW(),
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- ============================================================================
-- 4. ZGŁOSZENIA (Service tickets - typy custom)
-- ============================================================================
CREATE TABLE zgloszenia (
    zgloszenie_id SERIAL PRIMARY KEY,
    firma_id INT NOT NULL REFERENCES firmy(firma_id) ON DELETE CASCADE,
    hwid VARCHAR(64) REFERENCES komputery(hwid),
    drukarka_id INT REFERENCES drukarki(drukarka_id),
    typ VARCHAR(100) NOT NULL,  -- Custom text (awaria, tusz, wolne_pc, etc)
    opis TEXT,
    priorytet INT CHECK (priorytet BETWEEN 1 AND 5),
    status VARCHAR(20) DEFAULT 'nowe',  -- nowe, w_trakcie, zakonczone, zamkniete
    technik_note TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    updated_at TIMESTAMP DEFAULT NOW()
);

-- ============================================================================
-- 5. ZAPOTRZEBOWANIA (Zamówienia - typy custom)
-- ============================================================================
CREATE TABLE zapotrzebowania (
    zapotrzebowanie_id SERIAL PRIMARY KEY,
    firma_id INT NOT NULL REFERENCES firmy(firma_id) ON DELETE CASCADE,
    hwid VARCHAR(64),  -- Optional link to komputery
    typ VARCHAR(100) NOT NULL,  -- Custom text (Tusze, Papier, Dyski, RAM, etc)
    model VARCHAR(100),
    opis TEXT,
    ilosc INT NOT NULL,
    status VARCHAR(20) DEFAULT 'oczekuje',  -- oczekuje, wysłane, dostarczone, anulowe
    created_at TIMESTAMP DEFAULT NOW(),
    delivered_at TIMESTAMP,
    reference VARCHAR(20) UNIQUE NOT NULL,  -- Numer referencyjny
    updated_at TIMESTAMP DEFAULT NOW()
);

-- ============================================================================
-- 6. LICENCJE_PC (JWT tokens - wariantów per PC)
-- ============================================================================
CREATE TABLE licencje_pc (
    licencja_id SERIAL PRIMARY KEY,
    hwid VARCHAR(64) NOT NULL REFERENCES komputery(hwid) ON DELETE CASCADE,
    jwt_token TEXT NOT NULL,
    issued_at TIMESTAMP DEFAULT NOW(),
    expires_at TIMESTAMP NOT NULL,
    valid BOOLEAN DEFAULT TRUE,
    grace_period_days INT DEFAULT 7,
    last_refreshed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT NOW()
);

-- ============================================================================
-- 7. MONITORING_CPU (Time-series data dla trendów)
-- ============================================================================
CREATE TABLE monitoring_cpu (
    id SERIAL PRIMARY KEY,
    time TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    hwid VARCHAR(64) NOT NULL REFERENCES komputery(hwid) ON DELETE CASCADE,
    firma_id INT NOT NULL REFERENCES firmy(firma_id) ON DELETE CASCADE,
    cpu_usage FLOAT,
    ram_usage_gb FLOAT,
    disk_c_free_gb FLOAT,
    network_latency_ms INT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- ============================================================================
-- 8. ANOMALY_ALERTS (ML anomaly detection - OSOBNA TABELA)
-- ============================================================================
CREATE TABLE anomaly_alerts (
    alert_id SERIAL PRIMARY KEY,
    hwid VARCHAR(64) REFERENCES komputery(hwid),
    firma_id INT REFERENCES firmy(firma_id),
    anomaly_type VARCHAR(50),  -- cpu_high, ram_high, disk_low, toner_low
    risk_score NUMERIC(5,2),  -- 0-100
    description TEXT,
    action_taken VARCHAR(50),  -- alert_sent, email_sent, ticket_created
    email_sent BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT NOW(),
    resolved_at TIMESTAMP,
    updated_at TIMESTAMP DEFAULT NOW()
);

-- ============================================================================
-- 9. SECURITY_AUDIT (Immutable audit log - PEŁNE LOGI)
-- ============================================================================
CREATE TABLE security_audit (
    audit_id SERIAL PRIMARY KEY,
    hwid VARCHAR(64),
    firma_id INT,
    action VARCHAR(100),  -- register_pc, status_update, zgloszenie_created, etc
    ip_address INET,
    user_agent TEXT,
    status_code INT,
    details JSONB,  -- Pełne detale (request body, error message, etc)
    created_at TIMESTAMP DEFAULT NOW()
);

-- ============================================================================
-- INDEXES (Performance optimization)
-- ============================================================================

-- Komputery indexes
CREATE INDEX idx_komputery_firma ON komputery(firma_id);
CREATE INDEX idx_komputery_status ON komputery(status);
CREATE INDEX idx_komputery_hwid_firma ON komputery(hwid, firma_id);
CREATE INDEX idx_komputery_last_seen ON komputery(last_seen DESC);

-- Drukarki indexes
CREATE INDEX idx_drukarki_firma ON drukarki(firma_id);
CREATE INDEX idx_drukarki_status ON drukarki(status);
CREATE INDEX idx_drukarki_ip ON drukarki(ip_address);

-- Zgłoszenia indexes
CREATE INDEX idx_zgloszenia_firma ON zgloszenia(firma_id);
CREATE INDEX idx_zgloszenia_status ON zgloszenia(status, created_at DESC);
CREATE INDEX idx_zgloszenia_hwid ON zgloszenia(hwid);
CREATE INDEX idx_zgloszenia_created ON zgloszenia(created_at DESC);

-- Zapotrzebowania indexes
CREATE INDEX idx_zapotrzebowania_firma ON zapotrzebowania(firma_id);
CREATE INDEX idx_zapotrzebowania_status ON zapotrzebowania(status);
CREATE INDEX idx_zapotrzebowania_reference ON zapotrzebowania(reference);

-- Licencje indexes
CREATE INDEX idx_licencje_hwid ON licencje_pc(hwid);
CREATE INDEX idx_licencje_expires ON licencje_pc(expires_at);

-- Monitoring indexes
CREATE INDEX idx_monitoring_hwid_time ON monitoring_cpu(hwid, time DESC);
CREATE INDEX idx_monitoring_firma_time ON monitoring_cpu(firma_id, time DESC);
CREATE INDEX idx_monitoring_time ON monitoring_cpu(time DESC);

-- Alerts indexes
CREATE INDEX idx_anomaly_hwid ON anomaly_alerts(hwid);
CREATE INDEX idx_anomaly_firma ON anomaly_alerts(firma_id);
CREATE INDEX idx_anomaly_created ON anomaly_alerts(created_at DESC);

-- Audit indexes
CREATE INDEX idx_audit_action ON security_audit(action);
CREATE INDEX idx_audit_created ON security_audit(created_at DESC);
CREATE INDEX idx_audit_firma ON security_audit(firma_id);
CREATE INDEX idx_audit_hwid ON security_audit(hwid);

-- ============================================================================
-- CONSTRAINTS
-- ============================================================================

-- Zapobiegaj dodawaniu więcej PC niż max_stanowisk
ALTER TABLE komputery
ADD CONSTRAINT check_max_stanowisk
CHECK (
    (SELECT COUNT(*) FROM komputery k2 WHERE k2.firma_id = firma_id) <= 
    (SELECT max_stanowisk FROM firmy f WHERE f.firma_id = firma_id)
);

-- ============================================================================
-- VIEWS (Pomocne widoki)
-- ============================================================================

-- Widok: Status firm z liczbą PC i drukarek
CREATE VIEW firma_summary AS
SELECT 
    f.firma_id,
    f.nazwa,
    f.status,
    COUNT(DISTINCT k.hwid) as pc_count,
    COUNT(DISTINCT d.drukarka_id) as printer_count,
    COUNT(DISTINCT CASE WHEN k.status = 'online' THEN k.hwid END) as pc_online,
    MAX(k.last_seen) as last_activity
FROM firmy f
LEFT JOIN komputery k ON f.firma_id = k.firma_id
LEFT JOIN drukarki d ON f.firma_id = d.firma_id
GROUP BY f.firma_id, f.nazwa, f.status;

-- Widok: Open tickets
CREATE VIEW open_tickets AS
SELECT 
    z.zgloszenie_id,
    z.firma_id,
    f.nazwa as firma_nazwa,
    z.hwid,
    k.hostname,
    z.typ,
    z.priorytet,
    z.status,
    z.created_at,
    EXTRACT(EPOCH FROM (NOW() - z.created_at)) / 3600 as hours_open
FROM zgloszenia z
JOIN firmy f ON z.firma_id = f.firma_id
LEFT JOIN komputery k ON z.hwid = k.hwid
WHERE z.status IN ('nowe', 'w_trakcie')
ORDER BY z.priorytet DESC, z.created_at ASC;

-- Widok: Pending orders
CREATE VIEW pending_orders AS
SELECT 
    zp.zapotrzebowanie_id,
    zp.firma_id,
    f.nazwa as firma_nazwa,
    zp.typ,
    zp.model,
    zp.ilosc,
    zp.status,
    zp.reference,
    zp.created_at
FROM zapotrzebowania zp
JOIN firmy f ON zp.firma_id = f.firma_id
WHERE zp.status IN ('oczekuje', 'wysłane')
ORDER BY zp.created_at ASC;

-- Widok: Low toner alerts
CREATE VIEW low_toner_printers AS
SELECT 
    d.drukarka_id,
    d.firma_id,
    f.nazwa as firma_nazwa,
    d.ip_address,
    d.model,
    d.cyan_level,
    d.magenta_level,
    d.yellow_level,
    d.black_level,
    CASE 
        WHEN d.cyan_level < 15 OR d.magenta_level < 15 OR d.yellow_level < 15 OR d.black_level < 15 
        THEN TRUE ELSE FALSE 
    END as needs_toner
FROM drukarki d
JOIN firmy f ON d.firma_id = f.firma_id
WHERE d.status = 'online' AND (d.cyan_level < 15 OR d.magenta_level < 15 OR d.yellow_level < 15 OR d.black_level < 15);

-- ============================================================================
-- INITIAL DATA (Example)
-- ============================================================================

-- Przykładowa firma (API key będzie bcrypt hashed w aplikacji)
-- INSERT INTO firmy (nazwa, nip, api_key, max_stanowisk, status)
-- VALUES ('Przykładowa Firma Sp. z o.o.', '1234567890', 'sk_live_example_key', 10, 'aktywna');

-- ============================================================================
-- END OF SCHEMA
-- ============================================================================