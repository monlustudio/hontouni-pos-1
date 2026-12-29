from uuid import uuid4
import psycopg
from psycopg.types.json import Jsonb


def normalize(data):
    projects = set()
    for p in data["projects"]:
        if p["id"] in projects or not p["name"] or not p["status"]:
            raise ValueError
        projects.add(p["id"])
    for group in ("flavors", "orders"):
        seen = set()
        for entry in data[group]:
            if entry["project_id"] not in projects:
                raise ValueError
            if entry["id"] in seen:
                entry["legacy_id"] = entry["id"]
                entry["id"] = group + "_" + uuid4().hex
            seen.add(entry["id"])
    for f in data["flavors"]:
        if not f["name"] or type(f["price"]) != int or type(f["stock"]) != int:
            raise ValueError
    for order in data["orders"]:
        if not order["time"] or not isinstance(order["total"], int):
            raise ValueError
        for item in order["items"]:
            if not item["name"] or not isinstance(item["qty"], int):
                raise ValueError
            if "flavor_id" not in item:
                ids = [f["id"] for f in data["flavors"]
                       if f["project_id"] == order["project_id"] and f["name"] == item["name"]]
                if len(ids) == 1:
                    item["flavor_id"] = ids[0]
    return data


def query(db, sql, params=()):
    with psycopg.connect(**db, connect_timeout=8, prepare_threshold=None) as conn:
        return conn.execute(sql, params).fetchone()


def read(db):
    return query(db, "SELECT revision, payload FROM pos_private.inventory WHERE singleton")


def write(db, revision, data):
    if revision is None:
        return query(db, """INSERT INTO pos_private.inventory(payload) VALUES (%s)
            ON CONFLICT DO NOTHING RETURNING revision""", (Jsonb(data),))
    return query(db, """UPDATE pos_private.inventory SET payload=%s, revision=revision+1
        WHERE singleton AND revision=%s RETURNING revision""", (Jsonb(data), revision))


def check_empty(db):
    """Exercise the real table, without committing test rows."""
    with psycopg.connect(**db, connect_timeout=8, prepare_threshold=None, autocommit=True) as conn:
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL lock_timeout = '3s'")
            token = uuid4().hex
            conn.execute("""INSERT INTO pos_private.inventory(payload)
                            VALUES ('{}'::jsonb)""")
            conn.execute("""UPDATE pos_private.inventory SET revision=revision+1,
                            payload=%s WHERE singleton AND revision=1""", (Jsonb({"probe": token}),))
            if conn.execute("SELECT revision,payload FROM pos_private.inventory WHERE singleton").fetchone() != (2, {"probe": token}):
                raise ValueError("Read/write check failed")
        if conn.execute("SELECT 1 FROM pos_private.inventory WHERE singleton").fetchone():
            raise ValueError("Account already initialized")
