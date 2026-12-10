"""TodayZ shop assistant brain.

Returns only intent, entities, and a reply key. The shop app fetches data,
adds to the basket, and opens checkout. No tokens or personal data are read.
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

API = os.environ.get("TODAYZ_API_URL", "http://localhost:5000/api/v1").rstrip("/")

# root_path: nginx serves this app under https://api.todayz.in/voice/
# so /docs can load /voice/openapi.json (not /openapi.json on the API host).
app = FastAPI(title="TodayZ voice agent", root_path="/voice")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

FILLER = re.compile(
    r"^(?:hello|hi|hey|please|uh|um|hmm|so|ok|okay|namaste|namaskar)\b[\s,]*",
    re.I,
)
LEAD = re.compile(
    r"^(?:i\s+)?(?:want to|wanna|would like to|need to|am looking to|looking to)\s+",
    re.I,
)
VERB = re.compile(
    r"^(?:purchase|buy|get|need|order|looking for|search for|search|find|show me|show)\s+",
    re.I,
)
SMALL = re.compile(r"^(?:some|a|an|the|uh|um|of)\s+", re.I)


class ContextIn(BaseModel):
    loggedIn: bool = False
    hasLocation: bool = False


class TurnIn(BaseModel):
    text: str = Field(min_length=1, max_length=400)
    language: str = "en"
    context: ContextIn = ContextIn()
    lat: Optional[float] = None
    lng: Optional[float] = None
    radius: Optional[float] = None
    role: str = "consumer"


def classify(text: str) -> dict:
    """Same parser the shop app uses, so the service and the fallback agree."""
    script = Path(__file__).with_name("classify.mjs")
    proc = subprocess.run(
        ["node", str(script)],
        input=json.dumps({"text": text}),
        text=True,
        capture_output=True,
        timeout=2,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(proc.stderr[-400:] or "classifier failed")
    data = json.loads(proc.stdout)
    return {
        "intent": data.get("intent") or "fallback",
        "entities": data.get("entities") or {},
        "reply_key": data.get("reply_key") or "assistant.fallback",
    }


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[?.!,।]", " ", text or "")).strip().lower()


QTY_WORD = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


def singular_word(word: str) -> str:
    if len(word) < 4:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if re.search(r"(?:oes|ses|xes|zes|ches|shes)$", word):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def singular_query(query: str) -> str:
    return " ".join(singular_word(word) for word in query.split(" "))


def shopping_items(text: str):
    """'add five lemons and do baby bananas' → two basket lines."""
    line = re.sub(r"^(?:hello|hi|hey|please|uh|um|ok|okay|namaste)\s+", "", text or "")
    if not re.match(r"^(?:add|buy|get|purchase|need)\b", line):
        return None
    if re.fullmatch(r"add(?:\s+(?:number|item))?\s+\d+", line):
        return None
    items = []
    for part in re.split(r"\s*(?:,|&|\band\b|\bthen\b|\balso\b|\bplus\b)\s*", line):
        rest = re.sub(r"^(?:please\s+)?(?:add|buy|get|purchase|do|need|want|take|also)\s+", "", part.strip())
        rest = re.sub(r"^me\s+", "", rest).strip()
        quantity = 1
        amount = re.match(r"^(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten)\s+(.+)$", rest)
        if amount:
            token = amount.group(1)
            quantity = int(token) if token.isdigit() else QTY_WORD[token]
            rest = amount.group(2)
        rest = re.sub(r"^(?:some|a|an|the|of)\s+", "", rest)
        rest = re.sub(r"\s+to\s+(?:my\s+)?(?:cart|basket)$", "", rest).strip()
        rest = singular_query(rest)
        if len(rest) >= 2 and not rest.isdigit():
            items.append({"query": rest[:60], "quantity": max(1, min(int(quantity), 20))})
    return items or None


def product_query(text: str) -> str:
    s = clean(text)
    prev = None
    while s and s != prev:
        prev = s
        s = FILLER.sub("", s)
        s = LEAD.sub("", s)
        s = VERB.sub("", s)
        s = SMALL.sub("", s)
        s = s.strip()
    if s in {"order", "orders", "basket", "cart", "help", "hello", "hi"}:
        return ""
    return s[:60]


def suggestions_for(products: list[dict]) -> list[dict]:
    chips = []
    if products:
        chips.append({"label": "Add again", "command": "add 1"})
    chips.append({"label": "Show basket", "command": "show basket"})
    chips.append({"label": "Place order", "command": "place order"})
    return chips


CHIPS = [
    {"label": "How does pickup work?", "command": "how does pickup work"},
    {"label": "Search milk", "command": "search milk"},
    {"label": "Show basket", "command": "show basket"},
]


def talk(reply: str, suggestions: Optional[list] = None) -> dict:
    return {
        "action": "chat",
        "query": "",
        "reply": reply,
        "products": [],
        "suggestions": suggestions or CHIPS,
    }


NEARBY_SHOPS = re.compile(
    r"\b("
    r"how many (shops?|stores?)"
    r"|which (shops?|stores?)"
    r"|shops? (are |is )?(near|nearby|around|close)"
    r"|stores? (are |is )?(near|nearby|around|close)"
    r"|(near ?by|around)( me)? (shops?|stores?)"
    r"|nearby (shops?|stores?)"
    r"|show (me )?(the )?(nearby )?(shops?|stores?)"
    r"|list (of )?(nearby )?(shops?|stores?)"
    r"|kitn[ie] (dukan|dukaan|shops?|stores?)"
    r"|paas (ki |me |mein )?(dukan|dukaan|shops?|stores?)"
    r")\b"
)


def nearby_shops_question(text: str) -> bool:
    return bool(NEARBY_SHOPS.search(text))


STORE_NUM = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "first": "1", "second": "2", "third": "3",
}
STORE_PRODUCTS = (
    re.compile(r"^(?:what(?: is| are)?(?: the)? )?(?:products?|items?|goods) (?:of|in|at|from|inside) (.+)$"),
    re.compile(r"^(?:what) (?:does|do) (.+?) (?:have|sell|stock|keep)$"),
    re.compile(r"^(?:show|list)(?: me)?(?: the)? (?:products?|items?) (?:of|in|at|from) (.+)$"),
    re.compile(r"^(.+?) (?:ke|ka) (?:products?|items?|saman)$"),
)


def store_needle(raw: str) -> str:
    s = re.sub(r"\b(the|shop|store|dukan|dukaan)\b", " ", (raw or "").lower())
    for word, num in STORE_NUM.items():
        s = re.sub(rf"\b{word}\b", num, s)
    return re.sub(r"\s+", " ", s).strip()


def store_products_question(text: str) -> str:
    for pattern in STORE_PRODUCTS:
        hit = pattern.match(text)
        if not hit:
            continue
        name = re.sub(r"^(?:the|a|an)\s+", "", hit.group(1)).strip()
        if len(store_needle(name)) >= 2:
            return name
    return ""


def distance_label(meters: Any) -> str:
    try:
        n = float(meters)
    except (TypeError, ValueError):
        return ""
    if n < 1000:
        return f"{int(round(n))} m"
    return f"{n / 1000:.1f} km"


async def shops_reply(body: TurnIn) -> dict:
    if body.lat is None or body.lng is None:
        return {
            "action": "needLocation",
            "query": "",
            "reply": "Set your pickup location and I will list the shops near you.",
            "products": [],
            "suggestions": [],
        }
    params = {"lat": body.lat, "lng": body.lng}
    if body.radius:
        params["radius"] = body.radius
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            res = await client.get(f"{API}/stores/nearby", params=params)
            payload = res.json()
    except Exception:
        return talk("I could not load the nearby shops. Try again in a moment.")
    if res.status_code >= 400:
        message = payload.get("message") if isinstance(payload, dict) else "Could not load shops"
        return talk(message)
    data = payload.get("data") if isinstance(payload, dict) else {}
    stores = (data or {}).get("stores") or []
    if not stores:
        return talk("No shops are inside your pickup radius. Make the radius bigger on the home page, or set a different location.")
    shown = stores[:8]
    lines = []
    for i, store in enumerate(shown, start=1):
        dist = distance_label(store.get("distanceMeters"))
        lines.append(f"{i}. {store.get('name') or 'Shop'}" + (f" · {dist}" if dist else ""))
    count = (data or {}).get("count") or len(stores)
    more = f" Showing the closest {len(shown)}." if count > len(shown) else ""
    noun = "shop" if count == 1 else "shops"
    return talk(
        f"{count} {noun} near you.{more}\n" + "\n".join(lines),
        [
            {"label": "Search milk", "command": "search milk"},
            {"label": "How does pickup work?", "command": "how does pickup work"},
        ],
    )


async def store_products_reply(body: TurnIn, store_name: str) -> dict:
    if body.lat is None or body.lng is None:
        return {
            "action": "needLocation",
            "query": store_name,
            "reply": "Set your pickup location and I will show what that shop has.",
            "products": [],
            "suggestions": [],
        }
    params = {"lat": body.lat, "lng": body.lng}
    if body.radius:
        params["radius"] = body.radius
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            res = await client.get(f"{API}/stores/nearby", params=params)
            payload = res.json()
    except Exception:
        return talk("I could not load the nearby shops. Try again in a moment.")
    stores = ((payload.get("data") if isinstance(payload, dict) else {}) or {}).get("stores") or []
    needle = store_needle(store_name)
    hits = []
    for store in stores:
        name = store_needle(store.get("name") or "")
        if name == needle or needle in name or name in needle:
            hits.append(store)
    exact = [store for store in hits if store_needle(store.get("name") or "") == needle]
    chosen = exact or hits
    if not chosen:
        names = ", ".join(store.get("name") or "Shop" for store in stores[:5])
        reply = f"I cannot find “{store_name}” nearby. Shops here: {names}." if names else f"I cannot find “{store_name}” inside your pickup radius."
        return talk(reply)
    if len(chosen) > 1:
        names = ", ".join(store.get("name") or "Shop" for store in chosen[:5])
        return talk(f"Which shop? {names}.")
    store = chosen[0]
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            res = await client.get(f"{API}/stores/{store.get('storeId')}/products")
            payload = res.json()
    except Exception:
        return talk(f"I could not load products for {store.get('name')}.")
    rows = payload.get("data") if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        rows = []
    products = []
    for item in rows:
        product = item.get("product") or {}
        if not product.get("_id"):
            continue
        unit = product.get("unit") or {}
        unit_label = f"{unit.get('value')} {unit.get('uom') or ''}".strip() if unit.get("value") else ""
        products.append({
            "productId": str(product.get("_id")),
            "name": product.get("name") or "Item",
            "brand": product.get("brand"),
            "image": (product.get("images") or [None])[0],
            "unit": unit,
            "unitLabel": unit_label,
            "price": item.get("price"),
            "mrp": item.get("mrp"),
            "stock": item.get("stock"),
            "storeId": str(store.get("storeId") or ""),
            "storeName": store.get("name") or "Store",
        })
        if len(products) >= 8:
            break
    if not products:
        return talk(f"{store.get('name')} has nothing in stock right now.")
    total = len(rows)
    lines = []
    for i, item in enumerate(products, start=1):
        lines.append(f"{i}. {item['name']} · {money(item.get('price'))}".rstrip(" ·"))
    more = f" Showing {len(products)}." if total > len(products) else ""
    noun = "product" if total == 1 else "products"
    return {
        "action": "search",
        "query": store.get("name") or store_name,
        "reply": f"{store.get('name')} has {total} {noun}.{more}\nTap Add again for another piece.\n" + "\n".join(lines),
        "products": products,
        "suggestions": suggestions_for(products),
    }


def chat_reply(text: str) -> Optional[dict]:
    """Answer greetings and questions. Return None when the line is a product search."""
    if re.fullmatch(r"(yes|yeah|ok|okay|haan|ha|hmm|hmm+)", text):
        return talk("Tell me a product, or say confirm order if the bill is already on screen.")
    query = product_query(text)
    asks_product = len(query) >= 2 and not re.match(
        r"^(how|what|who|why|when|where|can|could|do|does|is|are|tell|please tell)\b",
        query,
    )
    if asks_product and not re.search(r"\b(pickup|otp|wallet|payment|todayz|kaise|कैसे)\b", query):
        return None

    if re.fullmatch(r"(hi|hii|hello|hey|helo|namaste|namaskar|good morning|good evening|good afternoon|yo|sup)+", text):
        return talk("Hello. I can find a product at a nearby shop, add it to your basket, and help you place the pickup order. What would you like?")
    if re.search(r"\b(how are you|how r u|how are u|kaise ho|kya haal|kaisa hai|कैसे हो)\b", text):
        return talk("I am here. Ask me how pickup works, or tell me a product such as green chili.")
    if re.search(r"\b(thank you|thanks|thankyou|shukriya|dhanyavad|धन्यवाद|शुक्रिया)\b", text):
        return talk("You are welcome. Name another product whenever you want.")
    if re.search(r"\b(bye|goodbye|good night|see you|alvida|अलविदा)\b", text):
        return talk("Bye. If you are logged in, the basket stays saved for the next visit.")
    if re.search(r"\b(who are you|your name|what can you do|what do you do|can you help|help me|madad)\b", text) or text == "help":
        return talk("I am the TodayZ shop assistant. I search nearby shops, add items when you tap Add, and walk you through placing the pickup order.")
    if re.search(r"\b(what is todayz|what's todayz|todayz kya)\b", text):
        return talk("TodayZ is neighbourhood pickup. You order from a nearby shop, walk there, and collect the bag with a pickup code. There is no delivery fee.")
    if re.search(r"\b(how .*(order|pickup|work|place)|order kaise|pickup kaise|kaise order|place an order)\b", text):
        return talk("Say the product name. I will show the shop and price. Tap Add once for each piece. Then say place order, read the bill, and say confirm order. After the shop packs it, collect it with your pickup code.")
    if re.search(r"\b(otp|pickup code|token)\b", text):
        return talk("After the shop marks the order ready, open the order and show the 4-digit pickup code at the counter.")
    if re.search(r"\b(wallet|payment|how (do i|to) pay|pay karna)\b", text):
        return talk("You pay for the items only. If your wallet has a balance, it is used on the bill before you confirm the order.")
    if re.search(r"\b(where (do i|to) (pick|collect)|pickup kahan)\b", text):
        return talk("You collect the order from the shop shown on the bill. Set your location first so I only show shops inside your walking radius.")
    if re.search(r"\b(how|what|who|why|when|where|can you|could you)\b", text):
        return talk("I can help with nearby products, the basket, and placing a pickup order. Ask how pickup works, or tell me what you want to buy.")
    if len(query) < 2:
        return talk("Hello. Tell me a product, or ask how to place an order.")
    return None


def money(n: Any) -> str:
    try:
        return "₹" + f"{int(round(float(n))):,}"
    except (TypeError, ValueError):
        return ""


def flatten(data: dict) -> list[dict]:
    rows = []
    for hit in data.get("results") or []:
        product = hit.get("product") or {}
        unit = product.get("unit") or {}
        unit_label = ""
        if unit.get("value"):
            unit_label = f"{unit.get('value')} {unit.get('uom') or ''}".strip()
        for store in hit.get("stores") or []:
            rows.append({
                "productId": str(product.get("_id") or ""),
                "name": product.get("name") or "Item",
                "brand": product.get("brand"),
                "image": (product.get("images") or [None])[0],
                "unit": unit,
                "unitLabel": unit_label,
                "price": store.get("price"),
                "mrp": store.get("mrp"),
                "stock": store.get("stock"),
                "storeId": str(store.get("storeId") or ""),
                "storeName": store.get("storeName") or "Store",
            })
            if len(rows) >= 6:
                return rows
    return rows


def search_reply(query: str, data: dict) -> dict:
    products = flatten(data)
    hint = data.get("didYouMean")
    if not products:
        names = data.get("suggestions") or []
        extra = ""
        if names:
            extra = " Close names: " + ", ".join(names[:4]) + "."
        return {
            "action": "search",
            "query": query,
            "reply": f"No shop nearby has “{query}”.{extra}",
            "products": [],
            "suggestions": [{"label": name, "command": f"search {name}"} for name in names[:4]]
            or CHIPS,
        }
    lines = []
    for i, item in enumerate(products, start=1):
        price = money(item.get("price"))
        bits = [f"{i}. {item['name']}", item.get("storeName") or ""]
        if item.get("unitLabel"):
            bits.append(item["unitLabel"])
        if price:
            bits.append(price)
        lines.append(" · ".join(b for b in bits if b))
    note = f" I heard “{hint}”." if hint else ""
    return {
        "action": "search",
        "query": query,
        "reply": "Tap Add again for another piece.\n" + "\n".join(lines) + note,
        "products": products,
        "suggestions": suggestions_for(products),
    }


@app.get("/health")
def health():
    return {"ok": True, "api": API}


@app.post("/v1/turn")
async def turn(body: TurnIn):
    try:
        return classify(body.text)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="assistant unavailable") from exc
    text = clean(body.text)
    if re.fullmatch(r"(confirm( order)?|yes place( it)?|place it)", text):
        return {
            "action": "confirm",
            "query": "",
            "reply": "I am placing the order with the basket you already added.",
            "products": [],
            "suggestions": [],
        }
    if re.fullmatch(r"(place( an| the| my)? order|checkout|order now|help me place( the| my)? order)", text):
        return {
            "action": "place",
            "query": "",
            "reply": "I will check the basket and show the bill. Say confirm order after that.",
            "products": [],
            "suggestions": [{"label": "Confirm order", "command": "confirm order"}],
        }
    if re.fullmatch(r"(show )?(my )?(basket|cart)", text):
        return {
            "action": "basket",
            "query": "",
            "reply": "Opening your basket.",
            "products": [],
            "suggestions": [{"label": "Place order", "command": "place order"}],
        }
    items = shopping_items(text)
    if items:
        return {
            "action": "addItems",
            "items": items,
            "query": "",
            "reply": "Adding those to the basket.",
            "products": [],
            "suggestions": [],
        }
    add_idx = re.fullmatch(r"add(?:\s+(?:number|item))?\s+(\d+)", text)
    if add_idx:
        return {
            "action": "add",
            "index": int(add_idx.group(1)),
            "query": "",
            "reply": f"Adding item {add_idx.group(1)}.",
            "products": [],
            "suggestions": [],
        }
    store_name = store_products_question(text)
    if store_name:
        return await store_products_reply(body, store_name)

    if nearby_shops_question(text):
        return await shops_reply(body)

    spoken = chat_reply(text)
    if spoken:
        return spoken

    query = product_query(text)
    if len(query) < 2:
        return talk("Tell me the product name, for example green chili.")
    if body.lat is None or body.lng is None:
        return {
            "action": "needLocation",
            "query": query,
            "reply": f"I will look for {query} after you set the pickup location.",
            "products": [],
            "suggestions": [],
        }
    params = {"q": query, "lat": body.lat, "lng": body.lng, "limit": 6}
    if body.radius:
        params["radius"] = body.radius
    res = None
    payload = {}
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            res = await client.get(f"{API}/search", params=params)
            payload = res.json()
    except Exception:
        return {
            "action": "search",
            "query": query,
            "reply": "I could not reach the shop search. Try again in a moment.",
            "products": [],
            "suggestions": CHIPS,
        }
    if res is None or res.status_code >= 400:
        message = payload.get("message") if isinstance(payload, dict) else "Search failed"
        return {
            "action": "search",
            "query": query,
            "reply": message,
            "products": [],
            "suggestions": CHIPS,
        }
    data = payload.get("data") if isinstance(payload, dict) else {}
    return search_reply(query, data or {})
