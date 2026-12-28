# TasteReach

TasteReach helps a merchant turn a slow day into orders. The merchant types "Tuesdays are slow. Help me get more orders."
and three AI agents prepare one campaign to approve: who to reach, what to offer and when, with the expected orders and profit.

This is a proof of concept. All customers, businesses and sales are synthetic.

## Architecture

![Three agents share their results and use six tools that read the business data. Each tool shows sample rows and what the agent decides from them.](docs/architecture.png)

| Agent | Decides | Tools |
|---|---|---|
| Manager | What the request means, and how to word the reason | `get_merchant_profile`, `request_approval` |
| Audience | Which taste group to reach | `find_users_by_taste`, `rank_users` |
| Offer | Which product and discount | `get_menu`, `simulate_offer` |

- The agents do not message each other. Each one adds its result to a shared state (LangGraph), and the next one reads it.
- The AI makes the choices that need language. Code calculates every number.
- Agents see group totals, never individual customers. No campaign is saved without the merchant's approval.

The same diagram with the business summary is in the [one-page report](docs/TasteReach_report.pdf).

## Run it on your computer

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and an API key from [build.nvidia.com](https://build.nvidia.com).

```
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -r requirements.txt
cp -n .env.example .env
.venv/bin/python -m data.generate_data
.venv/bin/streamlit run app.py
```

Put your key after `NVIDIA_API_KEY=` in `.env`. Only the Ask screen needs it.

## Deploy on Streamlit Community Cloud

1. Choose this repository, branch `main` and main file `app.py`.
2. In **Advanced settings**, choose Python 3.12 and add the four values from `.env.example` under **Secrets**, each in quotes:
   `NVIDIA_API_KEY = "your-key"`.
3. Open the app and click **Create demo data**.

Everyone who opens the app shares its data and your key's request limit.

## Try it

1. Choose **Ramen House**. Home shows that Tuesday is the slowest day.
2. In **Ask**, send "Tuesdays are slow. Help me get more orders." Expect 15% off Spicy Ramen, about 24 orders and $149.76 profit.
3. Send "Make it 20% instead". Profit drops to $143.52.
4. Click **Approve**, then find the campaign in **Campaigns**.
5. In **Proof**, click **Run the check** to compare the analysis with the hidden answers.
6. Switch to **Green Bowl** to see what the Basic plan locks.

## Test it

```
.venv/bin/pytest                          # no key needed
.venv/bin/python -m scripts.check_llm     # tests both live models, about 3 minutes
.venv/bin/python -m agents.graph          # chat with the agents in the terminal
```

## Project layout

| Path | What it holds |
|---|---|
| `app.py`, `ui.py`, `screens/` | The Streamlit app |
| `agents/` | The three agents, their tools and prompts |
| `core/` | Ranking, profit calculations, campaigns and the proof checks |
| `data/generate_data.py` | Creates the synthetic data |
| `config.py` | Limits, response rates and other settings |
| `POC_SPEC.md` | The full specification |

## Known limits

- **Results are not proven with real customers.** Response rates in `config.py` are assumptions, and some customers might
  have ordered anyway. A pilot with a control group is needed.
- **One proof check fails.** The rule for who likes spicy food finds 1,182 people, but there are 1,416 true fans, because it
  misses people who rarely click. We left the result as it is.
- **Nothing is sent to customers.** Approving a campaign only saves it.
- **There is no login.** The business picker stands in for one.

## Credits

Photos come from Wikimedia Commons, with authors and licenses in `static/credits.json`. The 3D icons are Fluent UI Emoji by
Microsoft and the 3D banner uses three.js, both under the MIT license (`static/THIRD_PARTY_LICENSES.md`).
