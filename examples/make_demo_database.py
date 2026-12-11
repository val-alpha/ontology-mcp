"""Create a small demo SQLite source database for the quickstart.

A miniature Wide World Importers-style schema: provinces, customers,
stock items, invoices, and invoice lines, with seeded rows so the
ontology build has something real to validate joins and metrics
against. Usage:

    python examples/make_demo_database.py [path]

Writes ./demo_source.db when no path is given.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

DDL = """
CREATE TABLE stateprovinces (
    stateprovinceid INTEGER PRIMARY KEY,
    stateprovincename TEXT NOT NULL
);
CREATE TABLE customers (
    customerid INTEGER PRIMARY KEY,
    customername TEXT NOT NULL,
    stateprovinceid INTEGER NOT NULL
);
CREATE TABLE stockitems (
    stockitemid INTEGER PRIMARY KEY,
    stockitemname TEXT NOT NULL,
    unitprice REAL NOT NULL
);
CREATE TABLE invoices (
    invoiceid INTEGER PRIMARY KEY,
    customerid INTEGER NOT NULL REFERENCES customers(customerid),
    invoicedate TEXT NOT NULL
);
CREATE TABLE invoicelines (
    invoicelineid INTEGER PRIMARY KEY,
    invoiceid INTEGER NOT NULL REFERENCES invoices(invoiceid),
    stockitemid INTEGER NOT NULL REFERENCES stockitems(stockitemid),
    quantity INTEGER NOT NULL,
    extendedprice REAL NOT NULL
);
"""

ROWS = {
    "stateprovinces": [
        (1, "Pennsylvania"), (2, "California"), (3, "Washington"),
    ],
    "customers": [
        (7, "A Datum Corporation", 1), (8, "Tailspin Toys", 2),
        (9, "Wide World Importers", 3),
    ],
    "stockitems": [
        (50, "USB food flash drive - sushi roll", 32.0),
        (51, "USB food flash drive - ramen bowl", 32.0),
        (52, "Dinosaur plushie", 12.5),
    ],
    "invoices": [
        (100, 7, "2015-06-10"), (101, 8, "2015-06-21"), (102, 9, "2015-07-04"),
    ],
    "invoicelines": [
        (900, 100, 50, 15, 480.0), (901, 100, 52, 2, 25.0),
        (902, 101, 50, 3, 96.0), (903, 102, 51, 5, 160.0),
    ],
}


def build_demo_source(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.executescript(DDL)
        for table, values in ROWS.items():
            placeholders = ", ".join("?" for _ in values[0])
            conn.executemany(
                f"INSERT INTO {table} VALUES ({placeholders})", values
            )
        conn.commit()
    finally:
        conn.close()


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("demo_source.db")
    if path.exists():
        raise SystemExit(f"{path} already exists; remove it or pick another path")
    build_demo_source(path)
    total = sum(len(v) for v in ROWS.values())
    print(f"Created {path} with {len(ROWS)} tables and {total} rows.")


if __name__ == "__main__":
    main()
