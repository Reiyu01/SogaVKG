-- FactoryTwin supply-chain demo: supplier and MES-side data for PostgreSQL.
CREATE TABLE IF NOT EXISTS ft_demo_suppliers (
    supplier_code TEXT PRIMARY KEY,
    supplier_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ft_demo_supplier_materials (
    supplier_material_id TEXT PRIMARY KEY,
    supplier_code TEXT NOT NULL REFERENCES ft_demo_suppliers(supplier_code),
    material_code TEXT NOT NULL,
    lead_time_days INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ft_demo_work_orders (
    work_order_no TEXT PRIMARY KEY,
    product_code TEXT NOT NULL,
    material_code TEXT NOT NULL,
    planned_qty INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('planned', 'released', 'in_progress', 'completed')),
    due_date DATE NOT NULL
);

INSERT INTO ft_demo_suppliers VALUES
    ('SUP-A', '宏泰電子'),
    ('SUP-B', '備援精密')
ON CONFLICT (supplier_code) DO NOTHING;
INSERT INTO ft_demo_supplier_materials VALUES
    ('SM-001', 'SUP-A', 'MAT-CTRL-01', 21),
    ('SM-002', 'SUP-A', 'MAT-SENS-02', 35),
    ('SM-003', 'SUP-B', 'MAT-CTRL-01', 28)
ON CONFLICT (supplier_material_id) DO NOTHING;
INSERT INTO ft_demo_work_orders VALUES
    ('WO-2026-301', 'PROD-EDGE-01', 'MAT-CTRL-01', 80, 'released', '2026-10-28'),
    ('WO-2026-302', 'PROD-LIDAR-02', 'MAT-CTRL-01', 45, 'planned', '2026-11-03'),
    ('WO-2026-303', 'PROD-LIDAR-02', 'MAT-SENS-02', 40, 'released', '2026-11-06'),
    ('WO-2026-304', 'PROD-EDGE-01', 'MAT-CASE-03', 90, 'in_progress', '2026-10-30'),
    ('WO-2026-305', 'PROD-LIDAR-02', 'MAT-SENS-02', 20, 'completed', '2026-10-18')
ON CONFLICT (work_order_no) DO NOTHING;
