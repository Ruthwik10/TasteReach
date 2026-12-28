# TasteReach

A merchant types "Tuesdays are slow. Help me get more orders." and a small team of AI agents prepares one campaign
to approve: who to reach, what to offer, when, and the expected orders and profit. All data is synthetic.
The full spec is in `POC_SPEC.md`.

## Setup (once)

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -r requirements.txt
cp -n .env.example .env
```

Put your key from build.nvidia.com after `NVIDIA_API_KEY=` in `.env` and save the file.
Only Ask needs the key. Every other screen works without it.

## Run

```
.venv/bin/python -m data.generate_data
.venv/bin/streamlit run app.py
```

## Demo script

1. Choose **Ramen House**. Home shows that Tuesday is the slowest day.
2. In **Ask**, send "Tuesdays are slow. Help me get more orders." Expect 15% off Spicy Ramen, 24 orders, $149.76.
3. Say "Make it 20% instead". Profit drops to $143.52.
4. Say "Make it 15% again", then **Approve**.
5. In **Campaigns**, pause and resume it.
6. In **Create campaign**, move the discount slider and watch the numbers.
7. In **Proof**, select **Run the check** to compare our analysis with the hidden answers.
8. In **Customer view**, pick a customer and compare popular offers with offers ranked by their taste.
9. Switch to **Green Bowl** (Basic plan). Ask, Create campaign and Customers are locked.

## Check it

```
.venv/bin/pytest                          # no key needed
.venv/bin/python -m scripts.check_llm     # tests both models, about 3 minutes, needs the key
.venv/bin/python -m agents.graph          # chat with the agents in the terminal
.venv/bin/python -m core.evaluation       # the three proof checks in the terminal
```

## How it works

A one-page summary with a diagram is in `docs/TasteReach_report.pdf` (source: `docs/report.html`).

- The LLM makes four choices: what the request means, which taste, which product, and the wording of the reason.
  Code does the rest, including every number.
- The Manager uses `MANAGER_MODEL`; Audience and Offer use `WORKER_MODEL`. If the worker model fails, the manager
  model takes over. `tool_choice` is always `"auto"`.
- Calls are held under 36 a minute, because the free endpoint allows 40.
- Only `core/evaluation.py` reads the answer key, `data/truth.db`.

## Photos

The photos in `static/` come from Wikimedia Commons. All are cropped and one is brightened. Authors and licenses are in `static/credits.json`
and under **Photo credits** in the app. Keep those credits if you share the app. They are illustrations: some show a
similar dish or product, and some shoes show a real brand's design.

## Known limits

- The data is synthetic. Good Proof results show that the method finds planted patterns, not that it works on real customers.
- Response rates in `config.py` are assumptions. Some customers might have ordered anyway; only a control group can tell.
- **One Proof check fails:** the size of the spicy group. The "2 clicks in 60 days" rule finds 1,182 people against
  1,416 true fans (-16.5%, target within 10%), because it misses fans who rarely click. This is left as it is.
- The slowest day is planted only for Ramen House, so Proof cannot check it for other merchants.
- Drafts and chats live in memory and are lost on restart. "Launching" a campaign only saves a row in the database.
- Customer view shows the ranking, not proof that people would order more from it. It shows offers from every
  merchant, because it is what a customer would see. It is for demos, not for merchants.
- The business picker stands in for a login. There is no real security between merchants on the same computer.

## Images and 3D

The 3D icons in `static/icons` are Fluent UI Emoji by Microsoft (MIT). The 3D banner uses three.js r160 (MIT), stored in `static/three.txt`, so nothing loads from the internet. Licenses are in `static/THIRD_PARTY_LICENSES.md`; photo credits are in `static/credits.json` and in the app sidebar.
