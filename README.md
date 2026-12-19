# Hotel Autopilot

Polls the Azzurro Hotels interview API and autonomously handles room assignment, cleaning, repairs, and guest messages.

## Setup

```bash
pip install requests
```

Set your API key as an environment variable:

```bash
# PowerShell
$env:HOTEL_KEY = "your_key"

# Bash
export HOTEL_KEY="your_key"
```

**Never commit the key to GitHub.**

## Run

```bash
python hotel_autopilot.py
```

The script first waits for a hotel day to be started on your interview page, then enters its run loop:

1. Fetches new events and updates bookings/rooms state.
2. Assigns rooms to arrived guests who don't have one.
3. Sends cleaners to dirty rooms (max 2 at a time, prioritising rooms wanted by waiting guests).
4. Dispatches the repair person to the repair queue.
5. Replies to and escalates guest messages.

It exits automatically when the day finishes.

## How it works

- `call()` — rate-limited (under 5 req/s), retries on 5xx, returns `None` on 4xx without crashing.
- `pick_room()` — ranks room types (`single` < `double` < `family`), respects step-free ground-floor needs, prefers comment fit, then assigns the smallest adequate room.
- `handle_message()` — keyword-classifies guest text (safety, refund, room_problem, noise, lost_property, early/late arrival) and sends an appropriate reply; safety/refund topics are escalated.
- `handle_event()` — tracks arrivals, cleaning/repair completion, and writes notices to `notices.log`.
- State is kept in-memory (`bookings`, `arrived`, `cleaning`, `repair_queue`, `cooldown`, `cursor`).

## API endpoints used

| Endpoint | Purpose |
|---|---|
| `GET /status` | Check if a hotel day is running / finished |
| `GET /events?after=X` | Poll for new events |
| `GET /bookings` | Fetch booking report |
| `GET /rooms` | Fetch room inventory |
| `POST /assign` | Assign a room to a booking |
| `POST /clean` | Send a cleaner to a room |
| `POST /repair` | Send the repair person to a room |
| `POST /reply` | Reply to a guest message |

## Message topics

| Topic | Keywords | Action |
|---|---|---|
| `safety` | fire, smoke, gas, injury, flood, emergency, etc. | Escalate + repair queue (priority) |
| `refund` | refund, money back, charge back | Escalate |
| `room_problem` | broken, leak, no hot water, wifi, dirty, etc. | Repair queue |
| `noise` | noise, noisy, music, party | Reply only |
| `lost_property` | lost, left behind, missing | Reply only |
| `early_checkin` / `late_arrival` | arrive early, after 10, late check-in | Reply only |

## License

This is interview/demo code. Don't commit your `HOTEL_KEY`.
