import json
import os
import re
import time
from datetime import datetime, timezone
import requests

WALLET = "bc1pw3cdzp2uaun5wtucfxc3kc25z23kvf5mh7xkx0tas6rmsv58l5dqxeyae3"

# Satling #3256 (Slime)
# Bddel "held_since": 0 ila bghiti t7dd block height li wssel fih l-Satling l-wallet
SATLINGS = [
    {"number": 3256, "species": "Slime", "held_since": 979031},
]

FORM_RESPONSE_URL = (
    "https://docs.google.com/forms/d/e/"
    "1FAIpQLSfnG0Ke5cPNw-scjUeNeWDg8qyt3WgE-NSymS3kErMe2nOn5g/formResponse"
)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

STATE_FILE = "dig_state.json"
LOG_FILE = "dig_log.jsonl"


def send_telegram(text: str):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text},
            timeout=10,
        )
    except Exception as e:
        print(f"[Telegram Error] {e}")


def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "last_processed_height": None,
        "dug_keys": [],
        "current_day": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "daily_ore": 0,
        "daily_digs": 0,
    }


def save_state(state: dict):
    state["dug_keys"] = state["dug_keys"][-500:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def api_get(path: str) -> str:
    bases = ["https://mempool.space/api", "https://blockstream.info/api"]
    for base in bases:
        try:
            r = requests.get(f"{base}{path}", timeout=10)
            if r.status_code == 200:
                return r.text.strip()
        except Exception:
            continue
    raise RuntimeError(f"Failed to fetch {path} from both APIs")


def get_tip_height() -> int:
    return int(api_get("/blocks/tip/height"))


def get_block_hash(height: int) -> str:
    return api_get(f"/block-height/{height}").lower()


def compute_vein_and_base(block_hash: str) -> tuple[str, bool, int]:
    last_40 = block_hash[-40:]
    is_motherlode = bool(re.search(r"0{4,}", last_40))

    if is_motherlode:
        vein = "Golden"
    else:
        roll = int(block_hash[-16:], 16) % 1000
        if roll <= 169:
            vein = "Magma"
        elif roll <= 329:
            vein = "Crystal"
        elif roll <= 479:
            vein = "Shadow"
        elif roll <= 629:
            vein = "Slime"
        elif roll <= 769:
            vein = "Robo"
        elif roll <= 889:
            vein = "Shroom"
        else:
            vein = "Ghost"

    base_find = (int(block_hash[8:16], 16) % 90) + 10
    return vein, is_motherlode, base_find


def compute_ore(satling_species: str, vein: str, is_motherlode: bool, base: int) -> int:
    mult = 1
    if satling_species == "Golden":
        mult *= 10
    if is_motherlode:
        mult *= 5
    elif satling_species == vein:
        mult *= 2
    return base * mult


def submit_form(
    height: int,
    block_hash: str,
    satling_num: int,
    satling_species: str,
    vein: str,
    ore: int,
) -> bool:
    payload = {
        "entry.754714491": WALLET,
        "entry.2002794206": str(height),
        "entry.2085213909": block_hash,
        "entry.125423587": str(satling_num),
        "entry.1139567416": satling_species,
        "entry.499580372": vein,
        "entry.1948022805": str(ore),
    }
    try:
        r = requests.post(FORM_RESPONSE_URL, data=payload, timeout=15)
        return r.status_code in (200, 302)
    except Exception as e:
        print(f"[Form Submit Error] {e}")
        return False


def process_block(height: int, state: dict):
    block_hash = get_block_hash(height)
    vein, is_motherlode, base = compute_vein_and_base(block_hash)
    print(
        f"Block #{height} | Hash: {block_hash[:16]}... | "
        f"Vein: {vein} | Motherlode: {is_motherlode} | Base: {base}"
    )

    for s in SATLINGS:
        num = s["number"]
        species = s["species"]
        held_since = s["held_since"]

        if height < held_since:
            continue

        dig_key = f"{height}:{num}"
        if dig_key in state["dug_keys"]:
            continue

        ore = compute_ore(species, vein, is_motherlode, base)
        ok = submit_form(height, block_hash, num, species, vein, ore)

        if ok:
            state["dug_keys"].append(dig_key)
            state["daily_ore"] += ore
            state["daily_digs"] += 1

            record = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "height": height,
                "hash": block_hash,
                "satling": num,
                "species": species,
                "vein": vein,
                "motherlode": is_motherlode,
                "ore": ore,
            }
            with open(LOG_FILE, "a", encoding="utf-8") as lf:
                lf.write(json.dumps(record) + "\n")

            print(f"  -> Dug Satling #{num} ({species}): +{ore} ore [SUBMITTED]")

            if is_motherlode or species == vein or species == "Golden":
                send_telegram(
                    f"BIG FIND! Block #{height}\n"
                    f"Satling #{num} ({species}) | Vein: {vein}\n"
                    f"Ore: +{ore} (Motherlode: {is_motherlode})"
                )
        else:
            print(f"  -> Failed submitting Satling #{num} on block #{height}, will retry.")


def run_once():
    state = load_state()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if state.get("current_day") != today:
        prev_day = state.get("current_day")
        send_telegram(
            f"Satlings Daily Report ({prev_day} UTC)\n"
            f"Total Digs: {state.get('daily_digs', 0)}\n"
            f"Total Ore: {state.get('daily_ore', 0)} ore"
        )
        state["current_day"] = today
        state["daily_ore"] = 0
        state["daily_digs"] = 0

    tip = get_tip_height()
    last = state.get("last_processed_height")

    if last is None:
        start_height = tip
    else:
        start_height = last + 1

    if start_height > tip:
        print(f"No new blocks (tip={tip}).")
        save_state(state)
        return

    for h in range(start_height, tip + 1):
        process_block(h, state)
        state["last_processed_height"] = h
        save_state(state)
        time.sleep(1)


if __name__ == "__main__":
    run_once()
  
