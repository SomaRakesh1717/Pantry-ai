from __future__ import annotations

if __package__:
    from .purchases import purchase_details
    from .cooking import cook_plan, remaining_stock, receipt_key, PantryChanged
    from .gemini_chat import DEFAULT_MODEL, GeminiChat
    from .meal_planner import meal_plan_reply, plan_totals, shopping_additions
    from .chat_context import dish_answer, follow_up, new_list
    from .pantry_match import match_recipe, rank_key, shortage_summary
else:
    from purchases import purchase_details
    from cooking import cook_plan, remaining_stock, receipt_key, PantryChanged
    from gemini_chat import DEFAULT_MODEL, GeminiChat
    from meal_planner import meal_plan_reply, plan_totals, shopping_additions
    from chat_context import dish_answer, follow_up, new_list
    from pantry_match import match_recipe, rank_key, shortage_summary

import json
import math
import os
import re
import sqlite3
import socket
from collections import Counter
from functools import lru_cache
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "pantryai.db"
RECIPES_PATH = ROOT / "data" / "recipes.json"
FRONTEND = ROOT / "frontend"
ENV_PATH = ROOT / ".env"
def local_settings():
    values = {}
    if ENV_PATH.is_file():
        for line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                values[key.strip()] = value.strip().strip("\"'")
    return values


@lru_cache(maxsize=1)
def configured_chat(key, model):
    return GeminiChat(key, model)


def current_chat():
    values = local_settings()
    key = os.environ.get("GEMINI_API_KEY", values.get("GEMINI_API_KEY", ""))
    model = os.environ.get("GEMINI_MODEL", values.get("GEMINI_MODEL", DEFAULT_MODEL))
    return configured_chat(key, model)


VECTOR_SIZE = 384

SYNONYMS = {
    "paneer": "cottage cheese paneer", "panner": "cottage cheese paneer", "tofu": "soybean tofu",
    "capsicum": "bell pepper capsicum", "bell pepper": "bell pepper capsicum", "aubergine": "brinjal eggplant",
    "brinjal": "brinjal eggplant", "eggplant": "brinjal eggplant", "coriander": "cilantro coriander dhania",
    "cilantro": "cilantro coriander dhania", "dhania": "cilantro coriander dhania", "chilli": "chili chilli pepper",
    "chili": "chili chilli pepper", "curd": "yogurt curd dahi", "yogurt": "yogurt curd dahi", "dahi": "yogurt curd dahi",
    "chickpea": "chickpea chana garbanzo", "chana": "chickpea chana garbanzo", "potato": "potato aloo",
    "aloo": "potato aloo", "lentil": "lentil dal pulse", "dal": "lentil dal pulse", "rice": "rice chawal",
    "chawal": "rice chawal", "spinach": "spinach palak", "palak": "spinach palak", "pav": "bread roll pav",
    "tomato": "tomato tamatar", "onion": "onion pyaz", "pyaz": "onion pyaz", "garam masala": "garam masala spice",
    "turmeric": "turmeric haldi", "haldi": "turmeric haldi", "cumin": "cumin jeera", "jeera": "cumin jeera",
}


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS pantry (
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, quantity REAL NOT NULL DEFAULT 1,
          unit TEXT NOT NULL DEFAULT 'item', location TEXT NOT NULL DEFAULT 'Pantry',
          expiry_date TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS recipes (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, cuisine TEXT NOT NULL, category TEXT NOT NULL,
          description TEXT NOT NULL, ingredients TEXT NOT NULL, steps TEXT NOT NULL,
          prep_minutes INTEGER NOT NULL, servings INTEGER NOT NULL, diet TEXT NOT NULL, image TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS saved_recipes (
          recipe_id INTEGER PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS recipe_vectors (
          recipe_id INTEGER PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE,
          embedding TEXT NOT NULL, source TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS shopping (
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, quantity TEXT NOT NULL DEFAULT '1',
          checked INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS cooked_meals (request_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS added_plans (message_id INTEGER PRIMARY KEY REFERENCES chat_messages(id) ON DELETE CASCADE);
        CREATE TABLE IF NOT EXISTS chat_context (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS chat_messages (
          id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, content TEXT NOT NULL,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        recipe_columns = {row[1] for row in db.execute("PRAGMA table_info(recipes)")}
        if "image" not in recipe_columns:
            db.execute("ALTER TABLE recipes ADD COLUMN image TEXT NOT NULL DEFAULT ''")
        count = db.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]
        if not count:
            recipes = json.loads(RECIPES_PATH.read_text(encoding="utf-8"))
            for recipe in recipes:
                db.execute("INSERT INTO recipes VALUES(?,?,?,?,?,?,?,?,?,?,?)", (
                    recipe["id"], recipe["name"], recipe["cuisine"], recipe["category"], recipe["description"],
                    json.dumps(recipe["ingredients"], ensure_ascii=False), json.dumps(recipe["steps"], ensure_ascii=False),
                    recipe["prepMinutes"], recipe["servings"], json.dumps(recipe["diet"]), recipe["image"],
                ))
        else:
            for recipe in json.loads(RECIPES_PATH.read_text(encoding="utf-8")):
                db.execute("UPDATE recipes SET image=? WHERE id=?", (recipe["image"], recipe["id"]))
        stale = db.execute("SELECT r.* FROM recipes r LEFT JOIN recipe_vectors v ON v.recipe_id=r.id "
                           "WHERE v.recipe_id IS NULL OR v.source != 'local-feature-hash'").fetchall()
        for row in stale:
            db.execute("INSERT OR REPLACE INTO recipe_vectors VALUES(?,?,?)",
                       (row["id"], json.dumps(local_vector(recipe_document(row))), "local-feature-hash"))


def recipe_document(row):
    if isinstance(row, dict):
        return " ".join([row["name"], row["cuisine"], row["category"], row["description"],
                         " ".join(x["name"] for x in row["ingredients"]), " ".join(row["diet"])])
    ingredients = json.loads(row["ingredients"])
    return " ".join([row["name"], row["cuisine"], row["category"], row["description"],
                     " ".join(x["name"] for x in ingredients), " ".join(json.loads(row["diet"]))])


def tokens(text):
    text = text.lower()
    for word, expanded in sorted(SYNONYMS.items(), key=lambda kv: -len(kv[0])):
        text = re.sub(r"\b" + re.escape(word) + r"\b", expanded, text)
    return re.findall(r"[a-z]+|[0-9]+", text)


def local_vector(text):
    terms = tokens(text)
    counts = Counter(terms)
    for a, b in zip(terms, terms[1:]):
        counts[a + "_" + b] += 0.5
    vector = [0.0] * VECTOR_SIZE
    for term, weight in counts.items():
        # Stable feature hashing; signed dimensions reduce collisions in the small local vector.
        value = 2166136261
        for char in term:
            value = ((value ^ ord(char)) * 16777619) & 0xffffffff
        index = value % VECTOR_SIZE
        sign = -1.0 if value & 0x80000000 else 1.0
        vector[index] += sign * (1 + math.log(weight))
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


def parse_recipe(row):
    return {"id": row["id"], "name": row["name"], "cuisine": row["cuisine"], "category": row["category"],
        "description": row["description"], "ingredients": json.loads(row["ingredients"]),
        "steps": json.loads(row["steps"]), "prepMinutes": row["prep_minutes"], "servings": row["servings"],
        "diet": json.loads(row["diet"]), "image": row["image"]}


def get_json(handler):
    size = int(handler.headers.get("Content-Length", "0"))
    if size > 1_000_000:
        raise ValueError("Request is too large")
    return json.loads(handler.rfile.read(size) or b"{}")


def send_json(handler, data, status=200):
    raw = json.dumps(data, ensure_ascii=False).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(raw)


def pantry_rows(db):
    return [dict(row) for row in db.execute("SELECT * FROM pantry ORDER BY CASE WHEN expiry_date IS NULL THEN 1 ELSE 0 END, expiry_date")]


def retrieve(db, query, limit=5):
    query_vector = local_vector(query)
    hits = []
    for row in db.execute("SELECT r.*, v.embedding FROM recipes r JOIN recipe_vectors v ON v.recipe_id=r.id"):
        vector = json.loads(row["embedding"])
        if len(vector) != len(query_vector):
            continue
        score = sum(a * b for a, b in zip(query_vector, vector))
        hits.append((score, parse_recipe(row)))
    hits.sort(key=lambda x: x[0], reverse=True)
    return [{**recipe, "similarity": round(max(0, score), 4)} for score, recipe in hits[:limit]], "local-feature-hash"


def recipe_rank(db, query, pantry, limit=5):
    retrieved, source = retrieve(db, query, limit=50)
    ranked = [match_recipe(recipe, pantry) for recipe in retrieved]
    ranked.sort(key=rank_key, reverse=True)
    return ranked[:limit], source


def local_answer(question, recommendations, pantry):
    if not recommendations:
        return "I couldn't find a close match in my Indian recipe collection yet. Try asking for a dish or an ingredient, such as ‘paneer dinner’ or ‘what can I make with potatoes?’"
    best = recommendations[0]
    answer = f"I found **{len(recommendations)} Indian recipe ideas** from the recipe collection and checked them against your pantry.\n\n"
    for index, recipe in enumerate(recommendations[:3], 1):
        have_names = ", ".join(x["name"] for x in recipe["have"][:5]) or "none of the listed ingredients"
        missing_names = shortage_summary(recipe)
        reason = f"It uses {have_names} that you have."
        if recipe["usesSoon"]:
            reason += " It can also help use an ingredient marked to expire soon."
        answer += f"**{index}. {recipe['name']}** · {recipe['prepMinutes']} min · {recipe['matchPercent']}% pantry match\n{reason} Missing: {missing_names}.\n\n"
    answer += f"Want the cooking steps for {best['name']}, or should I find something quicker?"
    return answer


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND), **kwargs)

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/"):
            with connect() as db:
                if path == "/api/saved-recipes":
                    return send_json(self, [r[0] for r in db.execute("SELECT recipe_id FROM saved_recipes")])
                if path == "/api/health":
                    return send_json(self, {"ok": True, "recipes": db.execute("SELECT COUNT(*) FROM recipes").fetchone()[0],
                        "aiMode": "gemini" if current_chat().key else "local", "vectorStore": "sqlite"})
                if path == "/api/chat/history":
                    recent = db.execute("SELECT id, role, content, EXISTS(SELECT 1 FROM added_plans WHERE message_id=chat_messages.id) AS planAdded FROM chat_messages ORDER BY id DESC LIMIT 30").fetchall()
                    return send_json(self, [dict(row) for row in reversed(recent)])
                if path == "/api/pantry":
                    return send_json(self, pantry_rows(db))
                if path == "/api/recipes":
                    params = parse_qs(parsed.query)
                    query = params.get("q", [""])[0]
                    limit = min(50, max(1, int(params.get("limit", ["50"])[0])))
                    rows = [parse_recipe(row) for row in db.execute("SELECT * FROM recipes ORDER BY name")]
                    if query:
                        rows, _ = recipe_rank(db, query, pantry_rows(db), limit)
                    else:
                        pantry = pantry_rows(db)
                        rows = [match_recipe(recipe, pantry) for recipe in rows[:limit]]
                    return send_json(self, rows)
                if path == "/api/shopping-list":
                    rows = [dict(row) for row in db.execute("SELECT * FROM shopping ORDER BY checked, id DESC")]
                    for row in rows: row["checked"] = bool(row["checked"])
                    return send_json(self, rows)
        return super().do_GET()

    def do_POST(self):
        try:
            data = get_json(self)
            path = urlparse(self.path).path
            with connect() as db:
                if path == "/api/saved-recipes":
                    ident, saved = data.get("recipeId"), data.get("saved")
                    if type(ident) is not int or type(saved) is not bool:
                        return send_json(self, {"error": "Invalid bookmark."}, 400)
                    if not db.execute("SELECT 1 FROM recipes WHERE id=?", (ident,)).fetchone():
                        return send_json(self, {"error": "Recipe not found."}, 404)
                    if saved:
                        db.execute("INSERT OR IGNORE INTO saved_recipes VALUES (?)", (ident,))
                    else:
                        db.execute("DELETE FROM saved_recipes WHERE recipe_id=?", (ident,))
                    db.commit()
                    return send_json(self, {"saved": saved})
                if path in ("/api/cook/preview", "/api/cook/confirm"):
                    confirm = path.endswith("/confirm")
                    if confirm:
                        ident = receipt_key(data)
                        payload = json.dumps(data, sort_keys=True)
                        db.execute("BEGIN IMMEDIATE")
                        previous = db.execute("SELECT payload FROM cooked_meals WHERE request_id=?", (ident,)).fetchone()
                        if previous:
                            if previous[0] != payload:
                                return send_json(self, {"error": "This meal was already confirmed."}, 409)
                            return send_json(self, {"confirmed": True})
                    row = db.execute("SELECT * FROM recipes WHERE id=?", (data.get("recipeId"),)).fetchone()
                    if not row:
                        return send_json(self, {"error": "Recipe not found."}, 404)
                    plan = cook_plan(parse_recipe(row), pantry_rows(db), data.get("servings"))
                    if not confirm:
                        return send_json(self, plan)
                    try:
                        updates = remaining_stock(plan, data)
                    except PantryChanged as exc:
                        return send_json(self, {"error": str(exc)}, 409)
                    for lot_id, quantity in updates.items():
                        if quantity:
                            db.execute("UPDATE pantry SET quantity=? WHERE id=?", (quantity, lot_id))
                        else:
                            db.execute("DELETE FROM pantry WHERE id=?", (lot_id,))
                    db.execute("INSERT INTO cooked_meals VALUES(?,?)", (ident, payload))
                    db.commit()
                    return send_json(self, {"confirmed": True})
                if path == "/api/pantry":
                    name = str(data.get("name", "")).strip()
                    if not name: return send_json(self, {"error": "Ingredient name is required."}, 400)
                    quantity = max(0, float(data.get("quantity", 1)))
                    unit = str(data.get("unit", "item"))[:30]
                    location = str(data.get("location", "Pantry"))[:50]
                    expiry = data.get("expiryDate") or None
                    db.execute("INSERT INTO pantry(name,quantity,unit,location,expiry_date) VALUES(?,?,?,?,?)", (name, quantity, unit, location, expiry))
                    return send_json(self, dict(db.execute("SELECT * FROM pantry WHERE id=last_insert_rowid()").fetchone()), 201)
                if path == "/api/chat":
                    question = str(data.get("message", "")).strip()
                    if not question: return send_json(self, {"error": "Write a message first."}, 400)
                    pantry = pantry_rows(db)
                    history = [dict(row) for row in db.execute("SELECT role,content FROM chat_messages ORDER BY id DESC LIMIT 8")]
                    history.reverse()
                    saved = db.execute("SELECT payload FROM chat_context WHERE id=1").fetchone()
                    memory = json.loads(saved[0]) if saved else {}
                    catalog = {row["id"]: parse_recipe(row) for row in db.execute("SELECT * FROM recipes")}
                    specific = meal_plan_reply(question, memory, catalog, pantry) or dish_answer(question, memory, catalog, pantry, current_chat(), history)
                    reply = None if specific else follow_up(question, memory, catalog)
                    if specific:
                        answer, memory, candidates, provider = specific
                        source = "recipe-catalog"
                    elif reply is not None:
                        answer, memory = reply
                        candidates, source, provider = [], "conversation", "local"
                    else:
                        candidates, source = recipe_rank(db, question, pantry, 3)
                        memory = new_list(candidates)
                        answer, provider = current_chat().answer(question, candidates, history, local_answer(question, candidates, pantry))
                    db.execute("INSERT OR REPLACE INTO chat_context VALUES(1,?)", (json.dumps(memory),))
                    db.execute("INSERT INTO chat_messages(role,content) VALUES('user',?)", (question,))
                    message_id = db.execute("INSERT INTO chat_messages(role,content) VALUES('assistant',?)", (answer,)).lastrowid
                    db.commit()
                    return send_json(self, {"id": message_id, "answer": answer, "recipes": candidates, "retrieval": source, "replyProvider": provider})
                plan = re.fullmatch(r"/api/shopping-list/plan/(\d+)", path)
                if plan:
                    ident = int(plan[1])
                    db.execute("BEGIN IMMEDIATE")
                    msg = db.execute("SELECT content FROM chat_messages WHERE id=? AND role='assistant'", (ident,)).fetchone()
                    totals = plan_totals(msg[0]) if msg else []
                    if not totals:
                        return send_json(self, {"error": "No shopping total for this plan."}, 404)
                    if db.execute("INSERT OR IGNORE INTO added_plans VALUES (?)", (ident,)).rowcount:
                        rows = shopping_additions(totals, db.execute("SELECT name,quantity FROM shopping WHERE checked=0"))
                        db.executemany("INSERT INTO shopping(name,quantity) VALUES (?,?)", rows)
                    db.commit()
                    return send_json(self, {"planAdded": True})
                purchase = re.fullmatch(r"/api/shopping-list/(\d+)/purchase", path)
                if purchase:
                    ident = int(purchase[1])
                    db.execute("BEGIN IMMEDIATE")
                    row = db.execute("SELECT * FROM shopping WHERE id=?", (ident,)).fetchone()
                    if not row:
                        return send_json(self, {"error": "Shopping item not found."}, 404)
                    if row["checked"]:
                        return send_json(self, {"purchased": True, "alreadyPurchased": True})
                    lot = purchase_details(row["name"], row["quantity"], data)
                    db.execute("INSERT INTO pantry(name,quantity,unit,location,expiry_date) "
                               "VALUES(:name,:quantity,:unit,:location,:expiry_date)",
                               {**lot, "expiry_date": lot["expiry_date"].isoformat() if lot["expiry_date"] else None})
                    amount = f"{str(data['quantity']).strip()} {lot['unit']}"
                    db.execute("UPDATE shopping SET checked=1, name=?, quantity=? WHERE id=?",
                               (lot["name"], amount, ident))
                    db.commit()
                    return send_json(self, {"purchased": True, "alreadyPurchased": False}, 201)
                if path == "/api/shopping-list":
                    name = str(data.get("name", "")).strip()
                    if not name: return send_json(self, {"error": "Item name is required."}, 400)
                    db.execute("INSERT INTO shopping(name,quantity) VALUES(?,?)", (name, str(data.get("quantity", "1"))))
                    return send_json(self, dict(db.execute("SELECT * FROM shopping WHERE id=last_insert_rowid()").fetchone()), 201)
            return send_json(self, {"error": "Not found"}, 404)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return send_json(self, {"error": str(exc)}, 400)

    def do_PATCH(self):
        return self.update_record()

    def do_DELETE(self):
        return self.update_record()

    def update_record(self):
        try:
            path = unquote(urlparse(self.path).path).strip("/").split("/")
            data = get_json(self) if self.command == "PATCH" else {}
            if len(path) != 3 or path[0] != "api" or path[1] not in {"pantry", "shopping-list"}:
                return send_json(self, {"error": "Not found"}, 404)
            table, key = ("shopping", "id") if path[1] == "shopping-list" else ("pantry", "id")
            ident = int(path[2])
            with connect() as db:
                row = db.execute(f"SELECT * FROM {table} WHERE id=?", (ident,)).fetchone()
                if not row: return send_json(self, {"error": "Item not found"}, 404)
                if self.command == "DELETE":
                    db.execute(f"DELETE FROM {table} WHERE id=?", (ident,))
                    return send_json(self, {"deleted": True})
                if table == "pantry":
                    allowed = {"name": "name", "quantity": "quantity", "unit": "unit", "location": "location", "expiryDate": "expiry_date"}
                    updates = [(col, data[src]) for src, col in allowed.items() if src in data]
                else:
                    if "checked" in data and bool(data["checked"]) != bool(row["checked"]):
                        return send_json(self, {"error": "Confirm the purchase from the shopping list."}, 409)
                    updates = []
                    if "name" in data: updates.append(("name", str(data["name"]).strip()))
                if updates:
                    db.execute(f"UPDATE {table} SET " + ",".join(f"{col}=?" for col, _ in updates) + " WHERE id=?", [v for _, v in updates] + [ident])
                result = dict(db.execute(f"SELECT * FROM {table} WHERE id=?", (ident,)).fetchone())
                if table == "shopping": result["checked"] = bool(result["checked"])
                return send_json(self, result)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            return send_json(self, {"error": str(exc)}, 400)


class PantryHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        if os.name == "nt":
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


if __name__ == "__main__":
    port = int(os.environ.get("PANTRY_PORT", local_settings().get("PANTRY_PORT", "8000")))
    try:
        httpd = PantryHTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        raise SystemExit(f"Could not start Pantry AI on port {port}: {exc}. Check for an already running server.")
    with httpd:
        init_db()
        print(f"Pantry AI is ready at http://localhost:{port} ({'Gemini chat' if current_chat().key else 'local RAG'} mode)")
        httpd.serve_forever()
