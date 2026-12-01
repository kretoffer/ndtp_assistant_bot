import time

_cache: dict[int, dict] = {}
_ttl: int = 300


def setup(ttl: int):
    global _ttl
    _ttl = ttl


def store(user_id: int, shift_index: int | None, query: str, total: int, current_page: int = 0):
    # Only the query is kept. Search results are recomputed from the JSON
    # caches on every page so the parsed lists never stay in memory.
    _cache[user_id] = {
        "shift_index": shift_index,
        "query": query,
        "total": total,
        "current_page": current_page,
        "timestamp": time.time(),
    }


def get(user_id: int) -> dict | None:
    entry = _cache.get(user_id)
    if entry and time.time() - entry["timestamp"] < _ttl:
        return entry
    return None


def update_page(user_id: int, page: int):
    if user_id in _cache:
        _cache[user_id]["current_page"] = page


def cleanup_expired():
    now = time.time()
    expired = [uid for uid, entry in _cache.items() if now - entry["timestamp"] >= _ttl]
    for uid in expired:
        del _cache[uid]
