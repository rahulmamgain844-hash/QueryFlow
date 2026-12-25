"""Build the small sample database that QueryFlow demos on.

Run once from this folder:

    python seed_db.py

It creates data/sales.db with four tables (customers, products, orders,
order_items). Everything is generated from a fixed random seed, so rebuilding
gives exactly the same numbers every time. The database stands in for a
company's sales system; it is not real customer data.
"""

import os
import random
import sqlite3
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "data", "sales.db")

random.seed(7)

CITIES = ["Delhi", "Mumbai", "Bengaluru", "Hyderabad", "Pune", "Chennai", "Kolkata"]
SEGMENTS = ["Consumer", "Corporate", "Home Office"]
CHANNELS = ["Web", "Mobile App", "Store", "Partner"]
# Most orders are delivered; a few are returned or cancelled.
STATUSES = ["Delivered"] * 85 + ["Returned"] * 10 + ["Cancelled"] * 5

FIRST_NAMES = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Sana", "Vikram", "Isha",
               "Arjun", "Neha", "Karan", "Priya", "Aditya", "Ananya", "Rahul", "Tara",
               "Dev", "Kavya", "Nikhil", "Riya"]
LAST_NAMES = ["Sharma", "Iyer", "Patel", "Nair", "Reddy", "Gupta", "Menon", "Singh",
              "Bose", "Kulkarni", "Joshi", "Chawla", "Das", "Rao", "Mehta"]

# (product name, category, unit price in rupees)
PRODUCTS = [
    ("Aurora 55-inch 4K TV", "Electronics", 42000),
    ("Nimbus Wireless Earbuds", "Electronics", 3200),
    ("Volt 20000mAh Power Bank", "Electronics", 1800),
    ("Pulse Smartwatch S2", "Electronics", 6500),
    ("Orbit Bluetooth Speaker", "Electronics", 2500),
    ("Terra Oak Study Desk", "Furniture", 12500),
    ("Nest 3-Seater Sofa", "Furniture", 32000),
    ("Glide Ergonomic Chair", "Furniture", 9800),
    ("Loft Bookshelf", "Furniture", 5400),
    ("Cloud King Bed", "Furniture", 28000),
    ("A4 Paper Pack 500 Sheets", "Office Supplies", 320),
    ("Gel Pen Box of 10", "Office Supplies", 210),
    ("Desk Organiser", "Office Supplies", 650),
    ("Whiteboard 3x4 ft", "Office Supplies", 2400),
    ("Heavy Duty Stapler", "Office Supplies", 480),
    ("Everyday Cotton Tee", "Apparel", 599),
    ("Trail Running Shoes", "Apparel", 3499),
    ("Winter Fleece Jacket", "Apparel", 2599),
    ("Formal Shirt", "Apparel", 1299),
    ("Slim Fit Denim Jeans", "Apparel", 1899),
    ("Steel Pressure Cooker 5L", "Kitchen", 2100),
    ("Mixer Grinder 750W", "Kitchen", 3400),
    ("Non-stick Pan Set", "Kitchen", 1750),
    ("Electric Kettle 1.5L", "Kitchen", 1100),
    ("Dinner Set 24 Pieces", "Kitchen", 2900),
]

DISCOUNTS = [0.0] * 50 + [0.05] * 20 + [0.10] * 15 + [0.15] * 10 + [0.20] * 5


def create_schema(conn):
    conn.executescript(
        """
        DROP TABLE IF EXISTS order_items;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS products;
        DROP TABLE IF EXISTS customers;

        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            name        TEXT NOT NULL,
            city        TEXT NOT NULL,
            segment     TEXT NOT NULL,
            signup_date TEXT NOT NULL
        );

        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            name       TEXT NOT NULL,
            category   TEXT NOT NULL,
            unit_price REAL NOT NULL
        );

        CREATE TABLE orders (
            order_id    INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(customer_id),
            order_date  TEXT NOT NULL,
            channel     TEXT NOT NULL,
            status      TEXT NOT NULL
        );

        CREATE TABLE order_items (
            order_id   INTEGER NOT NULL REFERENCES orders(order_id),
            product_id INTEGER NOT NULL REFERENCES products(product_id),
            quantity   INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            discount   REAL NOT NULL
        );
        """
    )


def seed(conn):
    # --- customers -------------------------------------------------------
    customers = []
    for cid in range(1, 401):
        name = f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}"
        city = random.choice(CITIES)
        segment = random.choices(SEGMENTS, weights=[60, 25, 15])[0]
        signup = date(2023, 1, 1) + timedelta(days=random.randint(0, 1000))
        customers.append((cid, name, city, segment, signup.isoformat()))
    conn.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?)", customers)

    # --- products --------------------------------------------------------
    products = [(i + 1, n, cat, price) for i, (n, cat, price) in enumerate(PRODUCTS)]
    conn.executemany("INSERT INTO products VALUES (?, ?, ?, ?)", products)

    # --- orders ----------------------------------------------------------
    # Orders run over two years. Oct-Dec is busier, which gives the monthly
    # trend something real to show.
    start, end = date(2024, 1, 1), date(2025, 12, 31)
    total_days = (end - start).days
    orders, items = [], []
    for oid in range(1, 3001):
        day = start + timedelta(days=random.randint(0, total_days))
        if day.month in (10, 11, 12) and random.random() < 0.45:
            day = date(day.year, random.choice([10, 11, 12]), random.randint(1, 28))
        customer_id = random.randint(1, 400)
        channel = random.choices(CHANNELS, weights=[40, 30, 20, 10])[0]
        status = random.choice(STATUSES)
        orders.append((oid, customer_id, day.isoformat(), channel, status))

        # Each order has 1-4 different products.
        for product_id in random.sample(range(1, len(PRODUCTS) + 1), random.randint(1, 4)):
            unit_price = PRODUCTS[product_id - 1][2]
            items.append((oid, product_id, random.randint(1, 4), float(unit_price), random.choice(DISCOUNTS)))

    conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?)", orders)
    conn.executemany("INSERT INTO order_items VALUES (?, ?, ?, ?, ?)", items)
    return len(customers), len(products), len(orders), len(items)


def main():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    try:
        create_schema(conn)
        counts = seed(conn)
        conn.commit()
    finally:
        conn.close()
    print(f"Built {DB_PATH}")
    print(f"  customers: {counts[0]}, products: {counts[1]}, orders: {counts[2]}, order_items: {counts[3]}")


if __name__ == "__main__":
    main()
