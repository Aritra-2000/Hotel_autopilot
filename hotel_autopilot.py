"""Hotel autopilot: polls the hotel API and decides rooms, cleaning, repairs and replies.

Run:  HOTEL_KEY=your_key python hotel_autopilot.py
Never commit the key to GitHub.
"""
import os, time, requests

BASE = "https://ai-interview.azzurrohotels.com/api/hotel/v1"
HEADERS = {"Authorization": f"Bearer {os.environ['HOTEL_KEY']}"}
RANK = {"single": 1, "double": 2, "family": 3}
TYPE_BY_DIGIT = {1: "single", 2: "single", 3: "double", 4: "double", 5: "family"}

_last_call = 0.0
last_error = {"text": ""}


def call(method, path, quiet=False, **kw):
    """One API call, kept under 5 requests/second, never crashes the loop."""
    global _last_call
    for attempt in range(3):
        wait = 0.25 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        try:
            r = requests.request(method, BASE + path, headers=HEADERS, timeout=10, **kw)
        except Exception as e:
            print("API network error", method, path, e)
            time.sleep(1 + attempt)
            continue
        if r.status_code >= 500:  # flaky old system: wait and retry
            print("API", r.status_code, method, path, "- retrying")
            time.sleep(1 + attempt)
            continue
        if r.status_code >= 400:  # our request was refused: show the reason, do not retry
            if not quiet:
                print("API refused", r.status_code, method, path, kw.get("json"), r.text[:200])
            last_error["text"] = r.text
            return None
        try:
            return r.json()
        except Exception:
            return {}
    return None


def room_type(room):
    return TYPE_BY_DIGIT[int(room) % 10]


def room_floor(room):
    return int(room) // 100


# ---------- message understanding (keyword rules; swap for an LLM call if you like) ----------
KEYWORDS = {
    "refund": ["refund", "money back", "compensat", "reimburse", "charge back"],
    "safety": ["fire", "smoke", "gas", "injur", "hurt", "bleed", "unsafe", "emergency",
               "ambulance", "shock", "sparks", "electric", "flood", "faint", "chest pain",
               "can't breathe", "threat", "fell", "fall"],
    "room_problem": ["broken", "not working", "doesn't work", "leak", "no hot water", "aircon",
                     "heating", "tv", "light", "toilet", "shower", "lock", "wifi", "dirty",
                     "smell", "bulb", "tap", "window", "door"],
    "noise": ["noise", "noisy", "loud", "music", "party"],
    "late_arrival": ["late arrival", "arriving late", "arrive late", "after 10", "late check-in"],
    "early_checkin": ["early check", "check in early", "arrive early", "early arrival"],
    "lost_property": ["lost", "left behind", "forgot", "missing", "left my"],
}


def classify(text):
    t = text.lower()
    topics = [k for k, words in KEYWORDS.items() if any(w in t for w in words)]
    return topics or ["question"]


def reply_text(topics):
    if "safety" in topics:
        return ("We are very sorry. Your safety comes first. If you are in danger, please call "
                "emergency services now. Our manager has been alerted and staff are on the way.")
    if "refund" in topics:
        return ("Thank you for telling us. Only our manager can decide on refunds, so I have passed "
                "your request to them and they will contact you. I can't promise an outcome.")
    if "room_problem" in topics:
        return "Sorry about that. We are sending our repair person to your room now."
    if "noise" in topics:
        return "Sorry about the noise. We will look into it right away."
    if "lost_property" in topics:
        return "Thanks for letting us know. We will check and get back to you."
    if "early_checkin" in topics or "late_arrival" in topics:
        return "Thanks for the note. We have recorded it and will have your room ready."
    return "Thank you for your message. We will get back to you shortly if more is needed."


# ---------- room choice ----------
def comment_pref(comment, room):
    """Higher score = better fit for the guest's comment. Extend this with an LLM if needed."""
    c = (comment or "").lower()
    score = 0
    if any(w in c for w in ["ground", "low floor", "first floor", "stairs", "wheelchair", "mobility"]):
        score += 10 if room_floor(room) == 1 else -10
    if any(w in c for w in ["quiet", "high floor", "top floor", "view"]):
        score += room_floor(room)
    return score


def pick_room(b, rooms):
    need = RANK.get(b.get("room_type"), 1)
    if b.get("children"):
        need = max(need, 2)  # assumption: guests with children need at least a double; check in practice
    options = []
    for r in rooms:
        num = int(r["room"])
        if r.get("occupied_by") or not r.get("clean") or r.get("cleaner_inside"):
            continue
        if RANK[room_type(num)] < need:
            continue
        if b.get("step_free") and room_floor(num) != 1:
            continue
        # prefer comment fit, then the smallest room that works, so big rooms stay free
        options.append((-comment_pref(b.get("comment"), num), RANK[room_type(num)] - need, num))
    return min(options)[2] if options else None


# ---------- state ----------
bookings = {}
arrived = set()
cleaning = set()
cooldown = {}
repair_queue = []
repair_busy = False
cursor = 0


def merge_booking(data):
    if isinstance(data, dict) and data.get("booking_id") is not None:
        bookings.setdefault(data["booking_id"], {}).update(data)


def handle_message(ev):
    global repair_busy
    d = ev["data"]
    topics = classify(d.get("text", ""))
    escalate = "refund" in topics or "safety" in topics
    call("POST", "/reply", json={"message_id": d["message_id"], "text": reply_text(topics),
                                 "topics": topics, "escalate": escalate})
    if "room_problem" in topics or "safety" in topics:
        room = bookings.get(d.get("booking_id"), {}).get("room")
        if room and room not in repair_queue:
            (repair_queue.insert(0, room) if "safety" in topics else repair_queue.append(room))


def handle_event(ev):
    global repair_busy
    t, d = ev["type"], ev.get("data", {})
    if t in ("booking.created", "booking.changed"):
        merge_booking(d)
    elif t == "guest.arrived":
        arrived.add(d["booking_id"])
    elif t == "message.received":
        handle_message(ev)
    elif t == "cleaning.finished":
        try:
            cleaning.discard(int(d.get("room")))
        except (TypeError, ValueError):
            pass
    elif t == "repair.finished":
        repair_busy = False
    elif t == "notice":
        print("\n" + "!" * 60 + "\nNOTICE:", d.get("text"), "\n" + "!" * 60 + "\n")
        open("notices.log", "a").write(f"{ev.get('occurred_at')}: {d.get('text')}\n")


def run_cycle():
    global cursor, repair_busy
    # 1. events
    out = call("GET", f"/events?after={cursor}")
    if out:
        for ev in out.get("events", []):
            handle_event(ev)
        cursor = out.get("next", cursor)
    # 2. booking report (may be an hour stale) and rooms
    rep = call("GET", "/bookings")
    if rep:
        for b in rep.get("bookings", []):
            merge_booking(b)
    rooms_resp = call("GET", "/rooms")
    rooms = rooms_resp.get("rooms", []) if rooms_resp else []
    # 3. assign rooms to arrived guests that have none (never move guests who already have one)
    for bid in list(arrived):
        b = bookings.get(bid)
        if not b or b.get("room"):
            continue
        room = pick_room(b, rooms)
        if room:
            if call("POST", "/assign", json={"booking_id": bid, "room": room}):
                b["room"] = room
                for r in rooms:
                    if int(r["room"]) == room:
                        r["occupied_by"] = bid
    # 4. cleaning: max 2 cleaners; rooms wanted by waiting guests first; never an occupied room
    busy = cleaning | {int(r["room"]) for r in rooms if r.get("cleaner_inside")}
    dirty = [int(r["room"]) for r in rooms
             if not r.get("clean") and not r.get("occupied_by") and not r.get("cleaner_inside")
             and int(r["room"]) not in cleaning]
    waiting = [bookings[b] for b in arrived if bookings.get(b) and not bookings[b].get("room")]
    dirty.sort(key=lambda n: 0 if any(RANK[room_type(n)] >= RANK.get(w.get("room_type"), 1) for w in waiting) else 1)
    now = time.time()
    for n in dirty:
        if len(busy) >= 2:
            break
        if cooldown.get(n, 0) > now:  # recently tried: do not spam the server
            continue
        last_error["text"] = ""
        if call("POST", "/clean", json={"room": n}) is not None:
            cleaning.add(n)
            busy.add(n)
        elif "already in that room" in last_error["text"]:
            cleaning.add(n)  # an earlier timed-out request actually worked
            busy.add(n)
        else:
            cooldown[n] = now + 20  # refused or unsure: wait 20 seconds before trying again
    # 5. repairs: one repair person, one job at a time
    if repair_queue and not repair_busy:
        room = repair_queue.pop(0)
        if call("POST", "/repair", json={"room": room}):
            repair_busy = True


if __name__ == "__main__":
    # Wait for a hotel day to be started on the interview page before polling.
    while True:
        status = call("GET", "/status", quiet=True)
        if status and any(status.get(k) for k in ("finished", "done", "day_finished")):
            print("Day finished:", status)
            raise SystemExit(0)
        if status:
            break
        print("No hotel day is running. Start one on your interview page, then this script will begin.")
        time.sleep(5)
    while True:
        status = call("GET", "/status")
        if status and any(status.get(k) for k in ("finished", "done", "day_finished")):
            print("Day finished:", status)
            break
        run_cycle()
        time.sleep(1)
