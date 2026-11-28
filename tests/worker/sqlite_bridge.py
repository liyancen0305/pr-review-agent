"""Test-only D1 transport backed by real SQLite; this is not a cloud receipt."""
import json
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA foreign_keys=ON")
db.row_factory = sqlite3.Row
requests = json.load(sys.stdin)
result = []
with db:
    for query in requests:
        cursor = db.execute(query["sql"], query["values"])
        result.append([dict(row) for row in cursor.fetchall()] if cursor.description else [])
print(json.dumps(result))
