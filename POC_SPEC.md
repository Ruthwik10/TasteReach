# POC Spec: Taste-Based Campaign Team for Merchants

## 0. Instructions for Claude Code

- Read this whole file before writing code. Then show me a short plan and wait for my OK.
- Build one phase at a time (section 12). After each phase, run the tests, show me the result, and stop.
- Keep it simple. This is a POC for a demo, not production.
- Do not add tools, agents, frameworks or cloud services that are not in this spec without asking.
- If something is unclear or contradictory, ask instead of guessing.

### Decisions agreed before Phase 1

- **Drafts** live in app memory, not in the `campaigns` table, and are lost on restart. Duplicating a campaign creates a draft that also needs approval.
- **LLM calls:** the LLM makes only the real choices (understand the request, pick the taste, pick the product, write the reason). Code runs the fixed steps, such as ranking.
- **Taste group size check (Proof):** compare the match rule's count with the true number of consenting fans in the merchant's served areas.
- **Generator freeze:** settings come from section 5 alone and are frozen after Phase 1, before any scores exist. If a target is missed, stop and explain; do not tune.
- **Top taste** counts only tastes on the merchant's own menu.

## 1. What we are building

We are the bridge between **customers** who want good offers and **merchants** who want buyers.

**Problem:** Customers interact with offers from restaurants, fashion shops and ride companies all day. Merchants cannot use that data, so they send the same offer to everyone and waste money.

**Solution:** A merchant types a request in plain English. A small team of agents uses customer taste data to work out who to target, what to offer and when, and returns one campaign to approve.

**Demo in one line:** "Tuesdays are slow. Help me get more orders." becomes a ready-to-approve campaign with expected orders and profit.

### Terms

| Term | Meaning |
|---|---|
| Customer / user | A person who sees offers. Free. Does not use the agents. |
| Merchant / client | A business that sells something. Pays us. |
| Taste | What a user likes, learned from their interactions |
| Audience | A saved group of users to target |
| Campaign | An approved offer for an audience at a set time |

### Business model shown in the POC

- **Basic plan:** 10% commission per order. No agent access.
- **Pro plan:** $49 per month plus 10% commission. Agent access.

These prices are placeholders. Keep them in config.

## 2. Scope

**In scope:** synthetic data with a hidden answer key, 3 agents, 6 agent tools, approval step, a multi-page merchant UI, a Proof page, tests.

**Out of scope:** real customer data, real messages or payments, real login, AWS, streaming, trained ML models, mobile app. "Launching" a campaign only saves a row in the database.

## 3. Tech stack

- Python 3.11+
- LangGraph for the agents, with a checkpointer for approval and follow-ups
- LLM: NVIDIA hosted endpoints from build.nvidia.com, through `ChatNVIDIA` in `langchain-nvidia-ai-endpoints`
- SQLite and pandas
- Pydantic for all tool inputs, tool outputs and agent outputs
- Streamlit for the UI
- pytest

### LLM setup

`.env.example`:

```
NVIDIA_API_KEY=
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
MANAGER_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b
WORKER_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
```

- `MANAGER_MODEL` runs the Manager. `WORKER_MODEL` runs the Audience and Offer agents. If the worker model fails, use the manager model and tell me.
- Set `tool_choice` to `"auto"`, never `"required"`. This includes structured output, which may force a tool call behind the scenes.
- Limit each agent to 3 tool calls per turn, and always set `max_tokens`.
- Commit `.env.example`, never `.env`. Never print or log the key.
- Create the LLM in one place, `agents/llm.py`, so the model or provider can be swapped without touching the agents.
- Not every model in the catalog supports tool calling, and the catalog changes. Before building the agents, write `scripts/check_llm.py` to confirm that each model is available, calls a tool correctly and returns valid structured output. It runs the example requests in section 9 five times on each model and reports correct tool choice, valid output and average response time.
- Free endpoints are rate limited, reported as about 40 requests per minute. Aim for 6 or fewer LLM calls per merchant request. On a 429 error, retry up to 3 times with increasing waits, then show a friendly message.
- Validate every structured output with Pydantic. Retry once if invalid, then stop with a clear message.
- Send only synthetic data to the endpoint.

## 4. Folder structure

```
.
├── POC_SPEC.md
├── README.md
├── .env.example
├── requirements.txt
├── config.py              # all constants and assumptions
├── data/
│   └── generate_data.py   # creates poc.db and truth.db
├── core/
│   ├── db.py
│   ├── schemas.py         # Pydantic models
│   ├── ranking.py         # taste score
│   ├── economics.py       # offer math
│   ├── campaigns.py       # save approved campaigns
│   └── evaluation.py      # the only code allowed to read truth.db
├── agents/
│   ├── tools.py           # the 6 tools
│   ├── llm.py             # the only place an LLM is created
│   ├── graph.py           # LangGraph wiring and state
│   └── prompts.py
├── app.py                 # Streamlit entry point
├── screens/               # one file per screen in section 11 (Streamlit reserves the name "pages")
├── static/                # photos, logo and photo credits
├── docs/                  # one-page report
├── ui.py                  # campaign card and other shared UI pieces
├── .streamlit/config.toml # theme
├── scripts/
│   └── check_llm.py       # model smoke test
└── tests/
```

## 5. Data

Use a fixed random seed and a fixed `AS_OF_DATE = 2026-12-27` so every run gives the same result. All names are fictional.

### Source tables

**users** (5,000 rows): `user_id`, `area`, `consent` (bool, about 85% true)

**merchants** (6 rows): `merchant_id`, `name`, `category`, `area`, `served_areas`, `open_time`, `close_time`, `plan` (basic/pro), `min_margin_pct`, `max_discount_pct`

**products** (about 40 rows): `product_id`, `merchant_id`, `name`, `product_type`, `taste_tags`, `price`, `cost`

**interactions** (about 100,000 rows, last 90 days): `interaction_id`, `user_id`, `product_id`, `ts`, `action` (seen/clicked/redeemed), `device`

### Tables the app writes

**audiences**: `audience_id`, `merchant_id`, `taste`, `matched_count`, `selected_count`, `created_at`

**audience_members**: `audience_id`, `user_id`, `score`, `selected`

**campaigns**: `campaign_id`, `merchant_id`, `audience_id`, `product_id`, `discount_pct`, `run_date`, `start_time`, `end_time`, `expected_orders`, `expected_net_profit`, `status`, `created_at`

**action_log**: `log_id`, `merchant_id`, `ts`, `actor`, `action`, `details_json`

### Merchants to create

| Name | Category | Plan |
|---|---|---|
| Ramen House | restaurant | pro |
| Taco Corner | restaurant | pro |
| Green Bowl | restaurant | basic |
| Sushi Lane | restaurant | pro |
| Street Threads | fashion | pro |
| CityRide | rides | basic |

### Patterns to plant for the demo

1. Ramen House gets clearly fewer redemptions on Tuesday than on any other day.
2. About 1,200 consenting users in its served areas match the taste `spicy`, using the rule in section 6.
3. Those users click mostly on weekday evenings, 17:00 to 20:00.
4. Ramen House sells **Spicy Ramen** at $16.00, cost $6.00, tagged `spicy`.
5. Ramen House has `min_margin_pct = 40` and `max_discount_pct = 25`.
6. Street Threads has a group of users who click on `sneakers` many times but have not redeemed.

### Hidden answer key (`truth.db`)

When the generator creates each user, it first gives them a **true taste**, then creates their clicks from it. Save the true answers in a separate database, `truth.db`. This is how we check whether our analysis is correct.

**user_truth**: `user_id`, `true_tastes`, `preferred_time`

**order_probability** (chance that a user orders, by discount):

| Discount | 5% | 10% | 15% | 20% | 25% |
|---|---|---|---|---|---|
| Truly likes the taste | 2.5% | 4.5% | 7% | 7.5% | 8% |
| Does not like it | 0.3% | 0.6% | 1% | 1.1% | 1.2% |

Rules:

- Agents, tools, ranking and offer math must **never** read `truth.db`. Only `core/evaluation.py` can.
- Add noise so the test is fair: some users click things they do not like, and some true fans click very little. The analysis should not score 100%.
- These rates differ on purpose from the assumed response rates in section 7, so the check is not circular.

## 6. Taste matching and ranking

Plain Python, no ML.

**Match rule:** a user matches a taste if they have at least 2 clicks or redemptions on products with that tag in the last 60 days, **across all merchants**. They must have `consent = true` and live in one of the merchant's `served_areas`.

**Taste score:**

```
score = sum( action_weight * 0.5 ^ (age_in_days / 14) )
action_weight: seen = 0, clicked = 1, redeemed = 3
```

Multiply an interaction's weight by 1.2 if it happened on the campaign's weekday. Break ties by `user_id` so results are stable.

Put this behind one function so a LightGBM model can replace it later.

## 7. Offer math

All numbers come from code, never from the LLM.

```
offer_price    = price * (1 - discount)
orders         = round(audience_size * response_rate(discount))
sales          = orders * offer_price
gross_profit   = orders * (offer_price - cost)
commission     = sales * 0.10
net_profit     = gross_profit - commission
margin_pct     = (offer_price - cost) / offer_price * 100
```

**Response rate assumption** (in `config.py`, and labeled as an assumption in the UI):

| Discount | 5% | 10% | 15% | 20% | 25% |
|---|---|---|---|---|---|
| Response rate | 2% | 4% | 6% | 6.5% | 7% |

Interpolate linearly between points. Never extrapolate past 25%.

**Expected result for Spicy Ramen with 400 users. Use this as a test:**

| Discount | Orders | Sales | Gross profit | Commission | Net profit |
|---|---|---|---|---|---|
| 10% | 16 | $230.40 | $134.40 | $23.04 | $111.36 |
| **15%** | **24** | **$326.40** | **$182.40** | **$32.64** | **$149.76** |
| 20% | 26 | $332.80 | $176.80 | $33.28 | $143.52 |
| 25% | 28 | $336.00 | $168.00 | $33.60 | $134.40 |

Choose the option with the highest **net profit** that respects the merchant's minimum margin and maximum discount.

**Known limit to show in the UI:** some of these customers might have ordered anyway, so this is not proven extra profit. A real launch needs a control group.

## 8. Tools

Each tool is a tested Python function first, then wrapped for LangGraph.

| Tool | Agent | Input | Output |
|---|---|---|---|
| `get_merchant_profile` | Manager | none | name, category, hours, served areas, limits, orders by weekday |
| `request_approval` | Manager | campaign draft | pauses the graph; returns approve, edit or reject |
| `find_users_by_taste` | Audience | taste | `audience_id`, matched count, best time window |
| `rank_users` | Audience | `audience_id`, weekday, limit (default 400) | `audience_id`, selected count |
| `get_menu` | Offer | none | the merchant's products, prices, costs, tags |
| `simulate_offer` | Offer | `product_id`, `audience_id`, list of discounts | one result row per discount, plus the best valid one |

Rules for every tool:

- `merchant_id` comes from the logged-in session, injected by code. It is **never** an argument the LLM can set.
- Tools return counts and IDs of audiences. They **never** return `user_id`s to an agent or the UI.
- If a group has fewer than 50 users, return "audience too small" and no count.
- Return a clear error object for bad input instead of crashing.

Launching a campaign is **not** an agent tool. App code does it, and only after the merchant clicks Approve.

## 9. Agents

**Manager:** turns the request into a structured task, picks which agents run, and presents the result.

**Audience:** picks the best taste for the goal and builds the audience.

**Offer:** picks a product, tests discounts and selects the best valid option.

### Shared state

```python
class CampaignState(TypedDict):
    messages: list
    merchant_id: str              # set by the session
    task: Task | None             # goal, weekday, taste, product, discount
    audience: AudienceResult | None
    offer: OfferResult | None
    draft: CampaignDraft | None
    decision: str | None
```

### Routing

| Request | Agents |
|---|---|
| "Tuesdays are slow. Help me get more orders." | Manager, Offer (menu), Audience, Offer (simulate), Manager |
| "Who likes my food?" | Manager, Audience |
| "Is 25% off too much?" | Manager, Offer. Reuse the saved audience, or build one if there is none |
| "Make it 20% instead" | Manager, Offer. Reuse the saved audience |
| Unrelated request | Manager politely says what it can help with |

Allow at most 8 agent steps per request, then stop with a clear message.

## 10. How a request changes at each step

**Request:** "Tuesdays are slow. Help me get more orders."

1. **Task:** `{"goal": "more_orders", "weekday": "Tuesday"}`
2. **Audience:** `{"audience_id": "aud_001", "taste": "spicy", "matched": about 1200, "selected": 400, "best_time": "17:00-20:00"}`
3. **Offer:** `{"product": "Spicy Ramen", "discount_pct": 15, "expected_orders": 24, "expected_net_profit": 149.76}`
4. **Draft:** the next Tuesday after `AS_OF_DATE`, which is 2026-12-29, from 17:00 to 20:00
5. **Merchant sees:**

> Offer 15% off Spicy Ramen on Tuesday, Dec 29, 5 to 8 pm, to 400 nearby people who like spicy food. Expect about 24 orders and $149.76 profit after our commission.
>
> **Approve | Edit | Reject**

6. **On approve:** save the campaign and write to `action_log`.

Build the numbers in this message with a code template. The LLM writes only the short reason underneath. If that reason contains a number that is not in the state, drop it and use a template reason.

## 11. UI

A merchant with no technical knowledge should be able to use every screen without help. Use Streamlit with multiple pages.

### Screens

| Screen | What the merchant sees | What the merchant can do |
|---|---|---|
| **Home** | Orders this month, sales, slowest day, live campaigns, one suggested action | Start a campaign from the suggestion |
| **Ask** | Chat, 3 example prompts, campaign card | Ask, approve, edit, reject, follow up |
| **Create campaign** | Product, taste, discount slider, day and time | Build a campaign by hand, with expected orders and profit updating live |
| **Customers** | Taste groups, busy hours and days, as group counts only | Pick a group and start a campaign for it |
| **Campaigns** | Draft, approved, paused and cancelled campaigns, plus the action log | Pause, resume, cancel, duplicate |
| **My store** | Products, prices, costs, minimum margin, maximum discount | Edit any of these; new offers use the new values |
| **Proof** | Whether our analysis matches the hidden answer key | Run the check, change the campaign being tested |

The sidebar has a merchant selector (stands in for login), a plan badge and a "Reset demo data" button.

The Create campaign screen calls the same functions as the agents, so both always give the same numbers.

### Campaign card

Offer, audience size, day and time, expected orders and net profit in large type. Below it: the discounts tested, the reason and the assumptions. Then **Approve**, **Edit** and **Reject**. Agent steps sit in a collapsed "How we got this" section.

### Proof page

This page answers one question: **is our analysis right?** It is for us and for demos, not for merchants in a real product. Show three checks:

**1. Did we find the right people?** Compare the 400 selected users with `true_tastes`.
- Precision: of the people we picked, how many truly like this taste
- Compare with the share of true fans in a random group of 400

**2. Did we find the right patterns?** Show planted against found, with pass or fail, for:
- slowest day
- best time window
- top taste
- size of the taste group, within 10%

**3. Does targeting get more orders?** Send the same 15% offer to three groups of 400 consenting users in the served areas:
- our selected audience
- the most active users, whatever their taste
- random users

Simulate orders from the hidden probabilities 500 times with fixed seeds. Show a bar chart of average orders and the range that covers 95% of runs. Next to it, show our forecast of 24 orders.

Always display this note on the page:

> This uses synthetic data. It shows that our method finds the patterns we planted. It does not prove the same results with real customers. That needs a pilot with a control group.

Show results exactly as they come out, including failures. **Never adjust the data, seed or thresholds to get a better result.** If a check fails, tell me why.

### Look and feel

- Clean and light: one accent color, plenty of space, large numbers, clear headings
- Plain words such as "People who like spicy food", never "segment" or "precision" outside the Proof page
- Format money and dates properly: $149.76, Tue, Dec 29
- Helpful empty, loading and error messages on every screen
- No raw JSON or stack traces
- Must work on a laptop and on a projector
- Basic plan merchants can use Home, Campaigns and My store. Ask, Create campaign and Customers show a Pro upgrade message
- Banner on every page: "Demo with synthetic data"

## 12. Build phases

**Phase 1: Data.** Generator, `poc.db` and the hidden answer key `truth.db`.
Done when: tests confirm all 6 planted patterns, and two runs give identical data.

**Phase 2: Core functions, tools and proof.** Ranking, math, the 6 tools and `evaluation.py`, with no LLM.
Done when: the table in section 7 matches to the cent, and the three checks in section 11 print real results in the terminal.

**Phase 3: Agents.** Run `check_llm.py` first. Then LangGraph, routing, approval pause and follow-ups, run from the command line.
Done when: every request in section 9 takes the right path. Use a fake LLM in tests so they need no API key.

**Phase 4: UI.** All 7 screens. Build Ask, Create campaign and Proof first.
Done when: I can run the full demo in section 14. Take a screenshot of each screen and fix anything cramped, cut off or confusing.

**Phase 5 (approved): Customer view.** Customers are shown as "Customer 1", never by `user_id`. Pick a user and compare "most popular offers" with "offers ranked by their taste".

## 13. Tests that must pass

- The offer math matches section 7
- Users without consent are never in an audience
- One merchant can never see another merchant's products, audiences or campaigns, even if the request asks for it
- No `user_id` appears in agent messages or the UI
- Discounts above the merchant's maximum are refused with a reason
- Groups under 50 users are refused
- Nothing is saved to `campaigns` without an approval
- Only `core/evaluation.py` reads `truth.db`
- The planted slowest day, best time window and top taste are all found
- At least 75% of the 400 selected users truly like the taste
- Our audience averages at least 1.5 times the orders of a random group
- Create campaign and the agents give identical numbers for the same input
- Changing a price in My store changes the next forecast
- "Make it 20% instead" keeps the same `audience_id` and returns 26 orders and $143.52

## 14. Final demo check

1. Run two commands: generate the data, then start the app
2. Choose Ramen House. Home shows that Tuesday is the slowest day
3. In Ask, send "Tuesdays are slow. Help me get more orders."
4. See the campaign card, then say "Make it 20% instead" and see profit drop
5. Go back to 15% and approve
6. See the campaign in Campaigns, then pause and resume it
7. In Create campaign, move the discount slider and see the numbers update
8. Open Proof and show the three checks against the hidden answer key
9. Switch to Green Bowl (Basic) and see that agents are locked

The README must cover setup, the two commands, this demo script and the known limits.

## 15. After the POC (do not build now)

- Live clicks through Kinesis into S3
- LightGBM ranking model, retrained nightly
- Recommendations served from DynamoDB through API Gateway and Lambda
- A/B test against "most popular" to measure real lift
