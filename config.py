"""All constants and assumptions for the POC live here."""
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent
POC_DB = ROOT / "data" / "poc.db"
TRUTH_DB = ROOT / "data" / "truth.db"  # only core/evaluation.py may read this

# --- Reproducibility ---
SEED = 42
AS_OF_DATE = date(2026, 12, 27)
HISTORY_DAYS = 90  # full days before AS_OF_DATE

# --- Placeholder prices ---
COMMISSION_RATE = 0.10
PRO_MONTHLY_FEE = 49.00

# --- Taste matching and ranking ---
MATCH_WINDOW_DAYS = 60
MATCH_MIN_ACTIONS = 2
ACTION_WEIGHTS = {"seen": 0, "clicked": 1, "redeemed": 3}
SCORE_HALF_LIFE_DAYS = 14
WEEKDAY_BOOST = 1.2
DEFAULT_AUDIENCE_LIMIT = 400
MIN_AUDIENCE_SIZE = 50

# --- Assumed response rate by discount %. An assumption, not a measurement. ---
RESPONSE_RATES = {5: 0.02, 10: 0.04, 15: 0.06, 20: 0.065, 25: 0.07}

DISCOUNTS_TO_TEST = [5, 10, 15, 20, 25]
CAMPAIGN_HOURS = 3  # length of the best time window

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# --- Customer view ---
SAMPLE_CUSTOMERS = 20
OFFERS_SHOWN = 5

# How to finish the sentence "people who like ..."
TASTE_LABELS = {
    "spicy": "spicy food", "comfort": "comfort food", "healthy": "healthy food",
    "seafood": "seafood", "vegetarian": "vegetarian food", "sneakers": "sneakers",
    "streetwear": "streetwear", "vintage": "vintage clothes", "commute": "commuter rides",
    "night_out": "late-night rides", "travel": "travel rides",
}

CONTROL_GROUP_NOTE = (
    "Some of these customers might have ordered anyway, so this is not proven extra profit. "
    "A real launch needs a control group."
)

# --- LLM limits ---
LLM_REQUESTS_PER_MINUTE = 36  # the free endpoint allows 40
LLM_RETRY_WAITS = [5, 15, 30]  # seconds to wait after each "too many requests" error
LLM_TIMEOUT_SECONDS = 60
MAX_TOKENS = {"manager": 4096, "worker": 4096}  # these models think first, and that counts too
MAX_TOOL_CALLS = 3   # per agent per turn
MAX_AGENT_STEPS = 8  # per request
