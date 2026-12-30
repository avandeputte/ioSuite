"""Reading a recipe with AI, on this server: where a web page has no recipe data and no list of ingredients ioRecipe
can make out, the page's text is given to the suite's small language model (iosuite_shared.localmodel: llama.cpp, in a
process of its own), which finds the recipe in it. Nothing leaves the server: there is no AI service behind this.

AI=0 turns it off; AI_MODEL names another model than the suite's own (a file on this server, or the web address of
one); AI_TIMEOUT is how many seconds one page may take.
"""
from iosuite_shared import localmodel

from iorecipe import config

MODEL = localmodel.Model(on=lambda: config.AI, named=lambda: config.AI_MODEL, timeout=lambda: config.AI_TIMEOUT)
why_not, start = MODEL.why_not, MODEL.start


def state() -> str:
    """"off" (AI=0, or the runtime is not installed), "ready", "fetching" (the model is on its way) or "missing"."""
    return MODEL.state()


def available() -> bool:
    return state() == "ready"


SYSTEM = """You extract the recipe from the text of a web page. Answer with JSON only.

Copy the recipe exactly as the page gives it, in the page's own language. Do not translate, do not convert units, do not add or improve anything. \
Leave out menus, the story around the recipe, comments and advertisements.

- found: false when the page holds no recipe; then leave the rest empty.
- title: the name of the dish.
- servings: what the recipe yields as the page says it ("6 portions"), or "".
- prepMinutes, cookMinutes, totalMinutes: whole minutes when the page states them, otherwise 0.
- ingredients: one entry per ingredient with its amount, in the page's order.
- steps: one entry per step, without its number. Only steps the page writes out; none when the page has none."""

SCHEMA = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "title": {"type": "string"},
        "servings": {"type": "string"},
        "prepMinutes": {"type": "integer"},
        "cookMinutes": {"type": "integer"},
        "totalMinutes": {"type": "integer"},
        "ingredients": {"type": "array", "items": {"type": "string"}},
        "steps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["found", "title", "servings", "prepMinutes", "cookMinutes", "totalMinutes", "ingredients", "steps"],
}


def recipe(text: str, url: str) -> dict | None:
    """The recipe in a page's text, as scrape's readers give one (without picture or source), or None when the page
    holds none. Only lines whose words are on the page are kept. Invalid when the model cannot be asked."""
    if not available() or not text.strip():
        return None
    from iorecipe import textimport
    d = MODEL.ask(SYSTEM, f"The page at {url}:", text, SCHEMA, anchor=rf"^(?:{textimport.HEADS['ingredients']})\b")
    if not isinstance(d, dict) or not d.get("found"):
        return None
    page = set(localmodel.words(text))
    lines = lambda v: [x for x in (" ".join(str(i).split()) for i in (v if isinstance(v, list) else [])) if x and localmodel.grounded(x, page)][:400]  # noqa: E731
    mins = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 100_000 else None  # noqa: E731
    title = " ".join(str(d.get("title") or "").split())
    servings = str(d.get("servings") or "").strip()[:64]
    out = {"title": title if localmodel.grounded(title, page) else "", "description": None,
           "servings": servings if servings and localmodel.grounded(servings, page) else None,
           "prepMinutes": mins(d.get("prepMinutes")), "cookMinutes": mins(d.get("cookMinutes")), "totalMinutes": mins(d.get("totalMinutes")),
           "ingredients": lines(d.get("ingredients")), "steps": lines(d.get("steps")), "tags": []}
    return out if len(out["ingredients"]) >= 2 else None
