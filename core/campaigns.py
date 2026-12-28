"""Build campaign drafts, and save them only after the merchant approves."""
from datetime import date, datetime, timedelta

import config
from core import db
from core.economics import compare_discounts
from core.schemas import AudienceResult, CampaignDraft, OfferResult

TRANSITIONS = {"pause": ("approved", "paused"), "resume": ("paused", "approved"), "cancel": (None, "cancelled")}


def next_run_date(weekday: str) -> date:
    """The next such weekday strictly after AS_OF_DATE."""
    ahead = (config.WEEKDAYS.index(weekday) - config.AS_OF_DATE.weekday() - 1) % 7 + 1
    return config.AS_OF_DATE + timedelta(days=ahead)


def build_draft(audience: AudienceResult, offer: OfferResult, weekday: str, reason: str = "") -> CampaignDraft:
    start, end = audience.best_time.split("-")
    return CampaignDraft(
        audience_id=audience.audience_id, taste=audience.taste, audience_size=offer.audience_size,
        product_id=offer.product_id, product=offer.product, discount_pct=offer.best.discount_pct,
        run_date=next_run_date(weekday).isoformat(), start_time=start, end_time=end,
        expected_orders=offer.best.orders, expected_net_profit=offer.best.net_profit,
        rows=offer.rows, reason=reason)


def money(value: float) -> str:
    return f"-${-value:,.2f}" if value < 0 else f"${value:,.2f}"


def format_date(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d:%a, %b} {d.day}"


def format_hours(start: str, end: str) -> str:
    def part(t):
        hour, minute = int(t[:2]), t[3:]
        return f"{hour % 12 or 12}" + (f":{minute}" if minute != "00" else ""), "am" if hour % 24 < 12 else "pm"
    (a, am1), (b, am2) = part(start), part(end)
    return f"{a} to {b} {am2}" if am1 == am2 else f"{a} {am1} to {b} {am2}"


def people(taste: str) -> str:
    return f"people who like {config.TASTE_LABELS.get(taste, taste)}"


def describe(draft: CampaignDraft) -> str:
    """The campaign in one sentence. Written by code, so the numbers are always right."""
    d = date.fromisoformat(draft.run_date)
    return (f"Offer {draft.discount_pct:g}% off {draft.product} on {d:%A, %b} {d.day}, "
            f"{format_hours(draft.start_time, draft.end_time)}, to {draft.audience_size:,} nearby "
            f"{people(draft.taste)}. Expect about {draft.expected_orders} orders and "
            f"{money(draft.expected_net_profit)} profit after our commission.")


def save_campaign(merchant_id: str, draft: CampaignDraft, decision: str) -> str:
    """Save an approved campaign and return its id. Rechecks everything against the database."""
    if decision != "approve":
        raise PermissionError("Only an approved campaign can be saved.")
    if draft.run_date <= config.AS_OF_DATE.isoformat():
        raise ValueError("Please choose a day in the future.")
    if draft.start_time >= draft.end_time:
        raise ValueError("The end time must be after the start time.")
    with db.connect() as conn:
        merchant = db.get_merchant(conn, merchant_id)
        product = db.get_product(conn, merchant_id, draft.product_id)
        audience = conn.execute("SELECT * FROM audiences WHERE audience_id = ? AND merchant_id = ?",
                                (draft.audience_id, merchant_id)).fetchone()
        if product is None or audience is None:
            raise ValueError("This campaign uses a product or audience that is not in your store.")
        if audience["selected_count"] < config.MIN_AUDIENCE_SIZE:
            raise ValueError("Audience too small.")
        if draft.start_time < merchant.open_time or draft.end_time > merchant.close_time.replace("23:59", "24:00"):
            raise ValueError("That time is outside your opening hours.")
        rows, best = compare_discounts(merchant, product, audience["selected_count"], [draft.discount_pct])
        if best is None:
            raise ValueError(rows[0].reason)
        if (best.orders, best.net_profit) != (draft.expected_orders, draft.expected_net_profit):
            raise ValueError("Your prices or audience changed since this forecast. Please build the campaign again.")
        number = conn.execute("SELECT COUNT(*) FROM campaigns").fetchone()[0] + 1
        campaign_id = f"cmp_{number:03d}"
        conn.execute("INSERT INTO campaigns VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved', ?)",
                     (campaign_id, merchant_id, draft.audience_id, draft.product_id, draft.discount_pct,
                      draft.run_date, draft.start_time, draft.end_time, best.orders, best.net_profit,
                      datetime.now().isoformat(" ", "seconds")))
        db.log_action(conn, merchant_id, "merchant", "campaign_approved",
                      {"campaign": campaign_id, "offer": f"{draft.discount_pct:g}% off {product.name}"})
    return campaign_id


def list_campaigns(merchant_id: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT c.*, p.name AS product, a.taste, a.selected_count AS audience_size
               FROM campaigns c JOIN products p USING (product_id) JOIN audiences a USING (audience_id)
               WHERE c.merchant_id = ? ORDER BY c.campaign_id DESC""", (merchant_id,))
        return [dict(r) for r in rows]


def change_status(merchant_id: str, campaign_id: str, action: str) -> str:
    """Pause, resume or cancel. Returns the new status."""
    needed, new = TRANSITIONS[action]
    with db.connect() as conn:
        row = conn.execute("SELECT status FROM campaigns WHERE campaign_id = ? AND merchant_id = ?",
                           (campaign_id, merchant_id)).fetchone()
        if row is None:
            raise ValueError("We could not find that campaign.")
        if row["status"] == "cancelled" or (needed and row["status"] != needed):
            raise ValueError(f"You cannot {action} a campaign that is {row['status']}.")
        conn.execute("UPDATE campaigns SET status = ? WHERE campaign_id = ?", (new, campaign_id))
        db.log_action(conn, merchant_id, "merchant", f"campaign_{new if action != 'resume' else 'resumed'}",
                      {"campaign": campaign_id})
    return new


def list_actions(merchant_id: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT ts, actor, action, details_json FROM action_log WHERE merchant_id = ? "
                            "ORDER BY log_id DESC LIMIT 50", (merchant_id,))
        return [dict(r) for r in rows]
