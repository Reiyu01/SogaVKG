-- FactoryTwin supply-chain demo: ERP-side data for SQLite.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS ft_demo_materials (
    material_code TEXT PRIMARY KEY,
    material_name TEXT NOT NULL,
    criticality TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ft_demo_inventory (
    material_code TEXT PRIMARY KEY REFERENCES ft_demo_materials(material_code),
    on_hand_qty INTEGER NOT NULL,
    safety_stock_qty INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ft_demo_products (
    product_code TEXT PRIMARY KEY,
    product_name TEXT NOT NULL,
    production_line TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ft_demo_bom (
    bom_id TEXT PRIMARY KEY,
    product_code TEXT NOT NULL REFERENCES ft_demo_products(product_code),
    material_code TEXT NOT NULL REFERENCES ft_demo_materials(material_code),
    qty_per_unit INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ft_demo_customer_orders (
    order_no TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    product_code TEXT NOT NULL REFERENCES ft_demo_products(product_code),
    order_qty INTEGER NOT NULL,
    due_date TEXT NOT NULL
);

INSERT OR IGNORE INTO ft_demo_materials VALUES
    ('MAT-CTRL-01', '控制晶片', 'critical'),
    ('MAT-SENS-02', '光學感測模組', 'critical'),
    ('MAT-CASE-03', '鋁合金外殼', 'normal');
INSERT OR IGNORE INTO ft_demo_inventory VALUES
    ('MAT-CTRL-01', 120, 30),
    ('MAT-SENS-02', 35, 20),
    ('MAT-CASE-03', 500, 80);
INSERT OR IGNORE INTO ft_demo_products VALUES
    ('PROD-EDGE-01', '邊緣控制器', 'SMT-A'),
    ('PROD-LIDAR-02', '工業光達模組', 'ASSEMBLY-B');
INSERT OR IGNORE INTO ft_demo_bom VALUES
    ('BOM-001', 'PROD-EDGE-01', 'MAT-CTRL-01', 1),
    ('BOM-002', 'PROD-EDGE-01', 'MAT-CASE-03', 1),
    ('BOM-003', 'PROD-LIDAR-02', 'MAT-CTRL-01', 2),
    ('BOM-004', 'PROD-LIDAR-02', 'MAT-SENS-02', 1),
    ('BOM-005', 'PROD-LIDAR-02', 'MAT-CASE-03', 1);
INSERT OR IGNORE INTO ft_demo_customer_orders VALUES
    ('CO-2026-101', '宏遠自動化', 'PROD-EDGE-01', 60, '2026-11-02'),
    ('CO-2026-102', '聯達設備', 'PROD-LIDAR-02', 30, '2026-11-05'),
    ('CO-2026-103', '新岳科技', 'PROD-LIDAR-02', 25, '2026-11-12');
