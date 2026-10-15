-- Demonstration data derived from backend/data/lab.db.
-- It deliberately keeps asset_code so PostgreSQL maintenance tickets can be
-- joined to the SQLite Asset entity through a published relation rule.

CREATE TABLE IF NOT EXISTS maintenance_tickets (
    ticket_no TEXT PRIMARY KEY,
    asset_code TEXT NOT NULL,
    asset_name TEXT NOT NULL,
    issue_type TEXT NOT NULL,
    priority TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    status TEXT NOT NULL CHECK (status IN ('open', 'in_progress', 'resolved')),
    reported_at DATE NOT NULL,
    assigned_team TEXT NOT NULL,
    detail TEXT
);

TRUNCATE maintenance_tickets;

INSERT INTO maintenance_tickets
    (ticket_no, asset_code, asset_name, issue_type, priority, status, reported_at, assigned_team, detail)
VALUES
    ('MT-2026-001', 'PCB-001', 'ESP32-CAM', 'camera module check', 'high', 'open', '2026-04-10', 'IoT Lab', 'Camera stream is intermittent during the lab demonstration.'),
    ('MT-2026-002', '4050202-01-5000016', 'Zenfon 5z', 'battery replacement', 'medium', 'in_progress', '2026-04-12', 'Mobile Device Team', 'Battery health is below the lab loan threshold.'),
    ('MT-2026-003', 'UCL-SEN-001', '高階光達感測器', 'calibration', 'critical', 'open', '2026-04-14', 'Sensor Team', 'Distance readings require calibration before the next experiment.'),
    ('MT-2026-004', '60114-17-5000083', 'Jetson/nano', 'software image refresh', 'low', 'resolved', '2026-04-01', 'Edge AI Team', 'Updated the CUDA image and verification tests passed.'),
    ('MT-2026-005', '3140101-03-011704', 'ipad mini', 'screen inspection', 'medium', 'open', '2026-04-16', 'Mobile Device Team', 'Screen flickers after prolonged charging.'),
    ('MT-2026-006', 'OTH-009', '豆腐頭', 'safety inspection', 'high', 'in_progress', '2026-04-11', 'Lab Operations', 'Heat observed during charging; hold from loan pool.'),
    ('MT-2026-007', 'UCL-SEN-008', '高階光達感測器', 'mounting check', 'low', 'resolved', '2026-03-31', 'Sensor Team', 'Mounting bracket replaced and alignment verified.'),
    ('MT-2026-008', '4050202-01-5000019', 'Zenfon 5z', 'network test', 'medium', 'open', '2026-04-15', 'Mobile Device Team', 'Fails to join the isolated classroom Wi-Fi network.');
