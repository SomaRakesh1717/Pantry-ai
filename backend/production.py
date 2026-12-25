"""Production API for Pantry AI. PostgreSQL, pgvector and signed same-site sessions."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import Annotated

from .purchases import purchase_details
from .cooking import cook_plan, remaining_stock, receipt_key, PantryChanged
from .meal_planner import meal_plan_reply, plan_totals, shopping_additions
from .chat_context import dish_answer, follow_up, new_list
from .pantry_match import match_recipe, rank_key, shortage_summary

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from .gemini_chat import DEFAULT_MODEL, GeminiChat
from pgvector.sqlalchemy import Vector
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, create_engine, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://pantryai:pantryai@localhost:5432/pantryai"
    app_secret: str = ""
    gemini_api_key: str = ""
    gemini_model: str = DEFAULT_MODEL
    app_origins: str = "http://localhost:8000"
    secure_cookies: bool = False
    session_hours: int = 168


settings = Settings()
if len(settings.app_secret) < 32:
    if os.environ.get("APP_ENV") == "production":
        raise RuntimeError("APP_SECRET must contain at least 32 characters")
    settings.app_secret = secrets.token_urlsafe(48)

engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=10, max_overflow=20)
Session = sessionmaker(engine, expire_on_commit=False)
chat_model = GeminiChat(settings.gemini_api_key, settings.gemini_model)
RATE_LOCK = Lock()
CHAT_HITS: dict[str, list[float]] = {}
AUTH_HITS: dict[str, list[float]] = {}
DIMENSIONS = 1536


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Recipe(Base):
    __tablename__ = "recipes"
    __table_args__ = (Index("ix_recipes_embedding_hnsw", "embedding", postgresql_using="hnsw",
                            postgresql_ops={"embedding": "vector_cosine_ops"}),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(180), index=True)
    cuisine: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(60), index=True)
    description: Mapped[str] = mapped_column(Text)
    ingredients: Mapped[str] = mapped_column(Text)
    steps: Mapped[str] = mapped_column(Text)
    prep_minutes: Mapped[int] = mapped_column(Integer)
    servings: Mapped[int] = mapped_column(Integer)
    diet: Mapped[str] = mapped_column(Text)
    image: Mapped[str] = mapped_column(String(260), default="")
    embedding: Mapped[list[float]] = mapped_column(Vector(DIMENSIONS))
    embedding_source: Mapped[str] = mapped_column(String(80), default="local-v1")


class PantryItem(Base):
    __tablename__ = "pantry_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    quantity: Mapped[float] = mapped_column(default=1)
    unit: Mapped[str] = mapped_column(String(30), default="item")
    location: Mapped[str] = mapped_column(String(50), default="Pantry")
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SavedRecipe(Base):
    __tablename__ = "saved_recipes"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    recipe_id: Mapped[int] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"), primary_key=True)


class BookmarkInput(BaseModel):
    recipeId: int
    saved: bool


class ShoppingItem(Base):
    __tablename__ = "shopping_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    quantity: Mapped[str] = mapped_column(String(50), default="1")
    checked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class CookedMeal(Base):
    __tablename__ = "cooked_meals"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


class AddedPlan(Base):
    __tablename__ = "added_plans"
    message_id: Mapped[int] = mapped_column(ForeignKey("chat_messages.id", ondelete="CASCADE"), primary_key=True)


class ChatContext(Base):
    __tablename__ = "chat_context"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    payload: Mapped[str] = mapped_column(Text)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(12))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AuthInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=10, max_length=200)
    name: str = Field(default="", max_length=100)


class PantryInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    quantity: float = Field(default=1, ge=0, le=100000)
    unit: str = Field(default="item", max_length=30)
    location: str = Field(default="Pantry", max_length=50)
    expiryDate: date | None = None


class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class ShoppingInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    quantity: str = Field(default="1", max_length=50)
    checked: bool = False


def password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    value = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return base64.urlsafe_b64encode(salt + value).decode()


def password_ok(password: str, stored: str) -> bool:
    raw = base64.urlsafe_b64decode(stored.encode())
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), raw[:16], 310_000)
    return hmac.compare_digest(actual, raw[16:])


def token_for(user_id: int) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"uid": user_id, "exp": int(time.time()) + settings.session_hours * 3600}).encode()).decode().rstrip("=")
    signature = hmac.new(settings.app_secret.encode(), payload.encode(), hashlib.sha256).digest()
    return payload + "." + base64.urlsafe_b64encode(signature).decode().rstrip("=")


def user_from_cookie(request: Request) -> int:
    token = request.cookies.get("pantry_session", "")
    try:
        payload, signature = token.split(".", 1)
        expected = base64.urlsafe_b64encode(hmac.new(settings.app_secret.encode(), payload.encode(), hashlib.sha256).digest()).decode().rstrip("=")
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if claims["exp"] < time.time():
            raise ValueError("expired")
        return int(claims["uid"])
    except Exception:
        raise HTTPException(401, "Please sign in to continue.")


CurrentUser = Annotated[int, Depends(user_from_cookie)]


def recipe_doc(item: dict) -> str:
    return " ".join([item["name"], item["cuisine"], item["category"], item["description"],
                     " ".join(x["name"] for x in item["ingredients"]), " ".join(item["diet"])])


def local_embedding(value: str) -> list[float]:
    words = re.findall(r"[a-z0-9]+", value.lower())
    vector = [0.0] * DIMENSIONS
    for word in words:
        digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
        number = int.from_bytes(digest, "little")
        vector[number % DIMENSIONS] += -1.0 if number >> 63 else 1.0
    norm = math.sqrt(sum(x*x for x in vector)) or 1.0
    return [x / norm for x in vector]


def embed_many(values: list[str]) -> tuple[list[list[float]], str]:
    return [local_embedding(value) for value in values], "local-v1"


def recipe_out(row: Recipe) -> dict:
    return {"id": row.id, "name": row.name, "cuisine": row.cuisine, "category": row.category,
        "description": row.description, "ingredients": json.loads(row.ingredients), "steps": json.loads(row.steps),
        "prepMinutes": row.prep_minutes, "servings": row.servings, "diet": json.loads(row.diet), "image": row.image}


def pantry_out(row: PantryItem) -> dict:
    return {"id": row.id, "name": row.name, "quantity": row.quantity, "unit": row.unit, "location": row.location,
        "expiry_date": row.expiry_date.isoformat() if row.expiry_date else None}


def retrieve(db, query: str, limit=5) -> list[dict]:
    vector = embed_many([query])[0][0]
    distance = Recipe.embedding.cosine_distance(vector).label("distance")
    rows = db.execute(select(Recipe, distance).order_by(distance).limit(min(50, max(1, limit)))).all()
    return [{**recipe_out(row), "similarity": round(max(0, 1 - float(distance)), 4)} for row, distance in rows]


def rate_chat(request: Request):
    now = time.time()
    key = request.client.host if request.client else "unknown"
    with RATE_LOCK:
        hits = [stamp for stamp in CHAT_HITS.get(key, []) if now - stamp < 60]
        if len(hits) >= 15:
            raise HTTPException(429, "Please wait a moment before asking again.")
        hits.append(now)
        CHAT_HITS[key] = hits


def rate_auth(request: Request):
    now = time.time()
    key = request.client.host if request.client else "unknown"
    with RATE_LOCK:
        hits = [stamp for stamp in AUTH_HITS.get(key, []) if now - stamp < 60]
        if len(hits) >= 10:
            raise HTTPException(429, "Too many sign-in attempts. Try again in a minute.")
        hits.append(now)
        AUTH_HITS[key] = hits


@asynccontextmanager
async def lifespan(app: FastAPI):
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        conn.execute(text("ALTER TABLE IF EXISTS recipes ADD COLUMN IF NOT EXISTS image VARCHAR(260) NOT NULL DEFAULT ''"))
    Base.metadata.create_all(engine)
    with Session.begin() as db:
        data = json.loads((ROOT / "data" / "recipes.json").read_text(encoding="utf-8"))
        image_by_id = {item["id"]: item["image"] for item in data}
        existing = db.scalars(select(Recipe).order_by(Recipe.id)).all()
        if not existing:
            vectors, source = embed_many([recipe_doc(item) for item in data])
            for item, vector in zip(data, vectors):
                db.add(Recipe(id=item["id"], name=item["name"], cuisine=item["cuisine"], category=item["category"],
                    description=item["description"], ingredients=json.dumps(item["ingredients"]), steps=json.dumps(item["steps"]),
                    prep_minutes=item["prepMinutes"], servings=item["servings"], diet=json.dumps(item["diet"]), image=item["image"], embedding=vector,
                    embedding_source=source))
        else:
            for row in existing:
                row.image = image_by_id.get(row.id, "")
            source = "local-v1"
            stale = [row for row in existing if row.embedding_source != source]
            if stale:
                vectors, actual_source = embed_many([recipe_doc(recipe_out(row)) for row in stale])
                for row, vector in zip(stale, vectors):
                    row.embedding, row.embedding_source = vector, actual_source
    yield
    engine.dispose()


app = FastAPI(title="Pantry AI", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(CORSMiddleware, allow_origins=[x.strip() for x in settings.app_origins.split(",") if x.strip()],
                   allow_credentials=True, allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type"])
app.mount("/assets", StaticFiles(directory=ROOT / "frontend" / "assets"), name="assets")


@app.middleware("http")
async def hardening_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.get("/")
def index():
    return FileResponse(ROOT / "frontend" / "index.html")


@app.get("/kitchen.html")
def kitchen():
    return FileResponse(ROOT / "frontend" / "kitchen.html")


@app.get("/styles.css")
def styles():
    return FileResponse(ROOT / "frontend" / "styles.css", media_type="text/css")


@app.get("/app.js")
def script():
    return FileResponse(ROOT / "frontend" / "app.js", media_type="text/javascript")


@app.get("/stitch-overrides.js")
def stitch_script():
    return FileResponse(ROOT / "frontend" / "stitch-overrides.js", media_type="text/javascript")


def set_session(response: Response, user_id: int):
    response.set_cookie("pantry_session", token_for(user_id), httponly=True, secure=settings.secure_cookies,
        samesite="lax", max_age=settings.session_hours * 3600, path="/")


@app.post("/api/auth/register", status_code=201)
def register(body: AuthInput, response: Response, request: Request):
    rate_auth(request)
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(422, "Enter a valid email address.")
    with Session.begin() as db:
        if db.scalar(select(User.id).where(User.email == email)):
            raise HTTPException(409, "An account with this email already exists.")
        user = User(email=email, name=body.name.strip() or email.split("@")[0], password_hash=password_hash(body.password))
        db.add(user)
        db.flush()
        user_id = user.id
    set_session(response, user_id)
    return {"id": user_id, "name": body.name.strip() or email.split("@")[0], "email": email}


@app.post("/api/auth/login")
def login(body: AuthInput, response: Response, request: Request):
    rate_auth(request)
    with Session() as db:
        user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
        if not user or not password_ok(body.password, user.password_hash):
            raise HTTPException(401, "Email or password is incorrect.")
        result = {"id": user.id, "name": user.name, "email": user.email}
    set_session(response, result["id"])
    return result


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie("pantry_session", path="/")
    return {"ok": True}


@app.get("/api/me")
def me(user_id: CurrentUser):
    with Session() as db:
        user = db.get(User, user_id)
        if not user: raise HTTPException(401, "Please sign in again.")
        return {"id": user.id, "name": user.name, "email": user.email}


@app.get("/api/health")
def health():
    with engine.connect() as conn: conn.execute(text("SELECT 1"))
    return {"ok": True, "aiMode": "gemini" if chat_model.key else "local", "vectorStore": "postgresql-pgvector"}


@app.get("/api/pantry")
def get_pantry(user_id: CurrentUser):
    with Session() as db:
        rows = db.scalars(select(PantryItem).where(PantryItem.user_id == user_id).order_by(PantryItem.expiry_date.nulls_last())).all()
        return [pantry_out(row) for row in rows]


@app.post("/api/pantry", status_code=201)
def add_pantry(body: PantryInput, user_id: CurrentUser):
    with Session.begin() as db:
        row = PantryItem(user_id=user_id, name=body.name.strip(), quantity=body.quantity, unit=body.unit.strip(),
                         location=body.location.strip(), expiry_date=body.expiryDate)
        db.add(row); db.flush(); result = pantry_out(row)
    return result


@app.patch("/api/pantry/{item_id}")
def edit_pantry(item_id: int, body: PantryInput, user_id: CurrentUser):
    with Session.begin() as db:
        row = db.scalar(select(PantryItem).where(PantryItem.id == item_id, PantryItem.user_id == user_id))
        if not row: raise HTTPException(404, "Ingredient not found.")
        row.name, row.quantity, row.unit, row.location, row.expiry_date = body.name.strip(), body.quantity, body.unit.strip(), body.location.strip(), body.expiryDate
        result = pantry_out(row)
    return result


@app.delete("/api/pantry/{item_id}")
def delete_pantry(item_id: int, user_id: CurrentUser):
    with Session.begin() as db:
        row = db.scalar(select(PantryItem).where(PantryItem.id == item_id, PantryItem.user_id == user_id))
        if not row: raise HTTPException(404, "Ingredient not found.")
        db.delete(row)
    return {"deleted": True}


@app.get("/api/recipes")
def get_recipes(request: Request, q: str = "", limit: int = 50):
    limit = min(50, max(1, limit))
    with Session() as db:
        if q.strip():
            recipes = retrieve(db, q, 50)
        else:
            recipes = [recipe_out(row) for row in db.scalars(select(Recipe).order_by(Recipe.id))]
        if request.cookies.get("pantry_session"):
            user_id = user_from_cookie(request)
            pantry = [pantry_out(row) for row in db.scalars(
                select(PantryItem).where(PantryItem.user_id == user_id))]
            recipes = [match_recipe(recipe, pantry) for recipe in recipes]
            if q.strip():
                recipes.sort(key=rank_key, reverse=True)
        return recipes[:limit]


@app.post("/api/cook/preview")
@app.post("/api/cook/confirm")
def cook(body: dict, request: Request, user_id: CurrentUser):
    confirm = request.url.path.endswith("/confirm")
    with Session.begin() as db:
        try:
            if confirm:
                ident = receipt_key(body)
                payload = json.dumps(body, sort_keys=True)
                db.scalar(select(User.id).where(User.id == user_id).with_for_update())
                previous = db.get(CookedMeal, (user_id, ident))
                if previous:
                    if previous.payload != payload:
                        raise HTTPException(409, "This meal was already confirmed.")
                    return {"confirmed": True}
            if type(body.get("recipeId")) is not int:
                raise ValueError("Select a recipe.")
            recipe = db.get(Recipe, body["recipeId"])
            if not recipe:
                raise HTTPException(404, "Recipe not found.")
            query = select(PantryItem).where(PantryItem.user_id == user_id).order_by(PantryItem.id)
            lots = db.scalars(query.with_for_update() if confirm else query).all()
            plan = cook_plan(recipe_out(recipe), [pantry_out(lot) for lot in lots], body.get("servings"))
            if not confirm:
                return plan
            updates = remaining_stock(plan, body)
            for lot in lots:
                if lot.id in updates:
                    if updates[lot.id]:
                        lot.quantity = updates[lot.id]
                    else:
                        db.delete(lot)
            db.add(CookedMeal(user_id=user_id, request_id=ident, payload=payload))
        except PantryChanged as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    return {"confirmed": True}


@app.get("/api/chat/history")
def chat_history(user_id: CurrentUser):
    with Session() as db:
        rows = db.scalars(select(ChatMessage).where(ChatMessage.user_id == user_id)
                          .order_by(ChatMessage.id.desc()).limit(30)).all()
        added = set(db.scalars(select(AddedPlan.message_id).where(AddedPlan.message_id.in_([r.id for r in rows]))))
        return [{"id": row.id, "role": row.role, "content": row.content, "planAdded": row.id in added} for row in reversed(rows)]


@app.post("/api/chat")
def chat(body: ChatInput, request: Request, user_id: CurrentUser):
    rate_chat(request)
    with Session.begin() as db:
        pantry = [pantry_out(row) for row in db.scalars(select(PantryItem).where(PantryItem.user_id == user_id)).all()]
        history = db.scalars(select(ChatMessage).where(ChatMessage.user_id == user_id).order_by(ChatMessage.id.desc()).limit(8)).all()
        history = list(reversed(history))
        saved = db.get(ChatContext, user_id)
        memory = json.loads(saved.payload) if saved else {}
        catalog = {row.id: recipe_out(row) for row in db.scalars(select(Recipe))}
        specific = meal_plan_reply(body.message, memory, catalog, pantry) or dish_answer(body.message, memory, catalog, pantry, chat_model, [{"role": row.role, "content": row.content} for row in history])
        reply = None if specific else follow_up(body.message, memory, catalog)
        db.add(ChatMessage(user_id=user_id, role="user", content=body.message))
        if specific:
            answer, memory, candidates, provider = specific
            source = "recipe-catalog"
        elif reply is not None:
            answer, memory = reply
            candidates, source, provider = [], "conversation", "local"
        else:
            candidates = [match_recipe(recipe, pantry) for recipe in retrieve(db, body.message, 50)]
            candidates.sort(key=rank_key, reverse=True)
            candidates = candidates[:3]
            memory = new_list(candidates)
            source = "local-vector"
            fallback = "I found these recipes in the Indian recipe collection and checked them against your pantry:\n\n" + "\n\n".join(
                f"**{index}. {item['name']}** · {item['prepMinutes']} min · {item['matchPercent']}% pantry match. "
                f"Have: {', '.join(x['name'] for x in item['have']) or 'none listed'}. "
                f"Missing: {shortage_summary(item)}."
                for index, item in enumerate(candidates[:3], 1))
            turns = [{"role": row.role, "content": row.content} for row in history]
            answer, provider = chat_model.answer(body.message, candidates, turns, fallback)
        db.merge(ChatContext(user_id=user_id, payload=json.dumps(memory)))
        message = ChatMessage(user_id=user_id, role="assistant", content=answer)
        db.add(message)
        db.flush()
    return {"id": message.id, "answer": answer, "recipes": candidates, "retrieval": source, "replyProvider": provider}


@app.get("/api/saved-recipes")
def saved_recipes(user_id: CurrentUser):
    with Session() as db:
        return list(db.scalars(select(SavedRecipe.recipe_id).where(SavedRecipe.user_id == user_id)))


@app.post("/api/saved-recipes")
def set_bookmark(body: BookmarkInput, user_id: CurrentUser):
    with Session.begin() as db:
        if not db.scalar(select(Recipe.id).where(Recipe.id == body.recipeId)):
            raise HTTPException(404, "Recipe not found.")
        if body.saved:
            db.execute(insert(SavedRecipe).values(user_id=user_id, recipe_id=body.recipeId).on_conflict_do_nothing())
        else:
            db.query(SavedRecipe).filter_by(user_id=user_id, recipe_id=body.recipeId).delete()
    return {"saved": body.saved}


@app.post("/api/shopping-list/plan/{message_id}")
def add_plan(message_id: int, user_id: CurrentUser):
    with Session.begin() as db:
        db.execute(select(User.id).where(User.id == user_id).with_for_update())
        content = db.scalar(select(ChatMessage.content).where(ChatMessage.id == message_id,
                            ChatMessage.user_id == user_id, ChatMessage.role == "assistant"))
        totals = plan_totals(content) if content else []
        if not totals:
            raise HTTPException(404, "No shopping total for this plan.")
        if not db.get(AddedPlan, message_id):
            pending = db.execute(select(ShoppingItem.name, ShoppingItem.quantity).where(
                ShoppingItem.user_id == user_id, ShoppingItem.checked.is_(False)))
            for name, quantity in shopping_additions(totals, pending):
                db.add(ShoppingItem(user_id=user_id, name=name, quantity=quantity))
            db.add(AddedPlan(message_id=message_id))
    return {"planAdded": True}


@app.get("/api/shopping-list")
def get_shopping(user_id: CurrentUser):
    with Session() as db:
        return [{"id": x.id, "name": x.name, "quantity": x.quantity, "checked": x.checked}
                for x in db.scalars(select(ShoppingItem).where(ShoppingItem.user_id == user_id).order_by(ShoppingItem.checked, ShoppingItem.id.desc())).all()]


@app.post("/api/shopping-list", status_code=201)
def add_shopping(body: ShoppingInput, user_id: CurrentUser):
    with Session.begin() as db:
        row = ShoppingItem(user_id=user_id, name=body.name.strip(), quantity=body.quantity)
        db.add(row); db.flush()
        return {"id": row.id, "name": row.name, "quantity": row.quantity, "checked": row.checked}


@app.post("/api/shopping-list/{item_id}/purchase")
def purchase_shopping(item_id: int, body: dict, user_id: CurrentUser):
    with Session.begin() as db:
        row = db.scalar(select(ShoppingItem).where(ShoppingItem.id == item_id,
                        ShoppingItem.user_id == user_id).with_for_update())
        if not row:
            raise HTTPException(404, "Shopping item not found.")
        if row.checked:
            return {"purchased": True, "alreadyPurchased": True}
        try:
            lot = purchase_details(row.name, row.quantity, body)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        db.add(PantryItem(user_id=user_id, **lot))
        row.name = lot["name"]
        row.quantity = f"{str(body['quantity']).strip()} {lot['unit']}"
        row.checked = True
    return {"purchased": True, "alreadyPurchased": False}


@app.patch("/api/shopping-list/{item_id}")
def edit_shopping(item_id: int, body: ShoppingInput, user_id: CurrentUser):
    with Session.begin() as db:
        row = db.scalar(select(ShoppingItem).where(ShoppingItem.id == item_id, ShoppingItem.user_id == user_id))
        if not row: raise HTTPException(404, "Shopping item not found.")
        if "checked" in body.model_fields_set and body.checked != row.checked:
            raise HTTPException(409, "Confirm the purchase from the shopping list.")
        row.name, row.quantity = body.name.strip(), body.quantity
        return {"id": row.id, "name": row.name, "quantity": row.quantity, "checked": row.checked}


@app.delete("/api/shopping-list/{item_id}")
def delete_shopping(item_id: int, user_id: CurrentUser):
    with Session.begin() as db:
        row = db.scalar(select(ShoppingItem).where(ShoppingItem.id == item_id, ShoppingItem.user_id == user_id))
        if not row: raise HTTPException(404, "Shopping item not found.")
        db.delete(row)
    return {"deleted": True}
