"""Generate a grounded reply after local retrieval, with an offline fallback."""
import json
import re
import time
from http.client import HTTPException
from threading import Lock
from urllib.error import HTTPError
from urllib.request import Request, urlopen


DEFAULT_MODEL = "gemini-3.5-flash-lite"
INSTRUCTION = (
    "You are Pantry AI. Answer the user's question using the supplied local recipe matches. "
    "When recommending dishes, keep the supplied numbered order so later references stay accurate. "
    "Use the computed pantry quantities and shortages. Flag units that need checking. "
    "Do not claim food safety based on expiry dates. If the supplied data is insufficient, say so."
)


class GeminiChat:
    def __init__(self, key, model=DEFAULT_MODEL):
        self.key = key.strip()
        self.model = model.strip() or DEFAULT_MODEL
        self.retry_at = 0
        self.lock = Lock()

    def answer(self, question, recipes, history, fallback):
        if not self.key:
            return fallback, "local"
        quota_reply = ("Gemini quota reached. Using local recipe matches.\n\n" + fallback, "local")
        with self.lock:
            if time.monotonic() < self.retry_at:
                return quota_reply
        try:
            if not re.fullmatch(r"[A-Za-z0-9._-]+", self.model):
                raise ValueError("Invalid model name")
            context = [{field: r[field] for field in
                        ("name", "description", "cuisine", "category", "diet", "ingredients", "servings", "prepMinutes", "steps", "checks", "usesSoon", "matchPercent")}
                       for r in recipes]
            payload = {
                "systemInstruction": {"parts": [{"text": INSTRUCTION}]},
                "contents": [{"role": "user", "parts": [{"text": json.dumps({
                    "recent_conversation": history[-8:], "question": question,
                    "retrieved_recipes": context}, ensure_ascii=False)}]}],
            }
            req = Request(f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                          data=json.dumps(payload).encode(), headers={
                              "Content-Type": "application/json", "x-goog-api-key": self.key})
            with urlopen(req, timeout=15) as response:
                candidate = json.load(response)["candidates"][0]
            if candidate.get("finishReason") != "STOP":
                raise ValueError("Incomplete reply")
            answer = "\n".join(p["text"] for p in candidate["content"]["parts"]
                               if p.get("text") and not p.get("thought")).strip()
            if answer:
                return answer, "gemini"
        except HTTPError as exc:
            if exc.code == 429:
                retry = exc.headers.get("Retry-After", "") if exc.headers else ""
                delay = int(retry) if retry.isascii() and retry.isdigit() and len(retry) <= 8 else 60
                with self.lock:
                    self.retry_at = time.monotonic() + max(1, delay)
                return quota_reply
        except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError):
            pass
        return "Gemini is unavailable. Using local recipe matches.\n\n" + fallback, "local"
