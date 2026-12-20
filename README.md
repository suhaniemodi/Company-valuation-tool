# Company Valuation Tool

A web app that values a US public company from its official SEC filings. Type a stock ticker
(like `AAPL`) and you get:

- **5 years of history:** revenue, growth, margins and free cash flow, pulled from the company's
  annual reports (10-Ks) on [SEC EDGAR](https://www.sec.gov/edgar/search/).
- **A DCF (discounted cash flow) valuation** with assumptions you can change, plus a
  sensitivity table showing how the answer moves when the key assumptions change.
- **A comparable company analysis:** type in similar companies and their valuation multiples,
  and see what those multiples imply for this company.
- **An Excel export** where every calculation is a live formula, so you can keep working in Excel.
- **A source for every number,** with a link to the exact filing. Numbers that aren't in the filings
  are flagged as **Missing**. The app never guesses or estimates them.

![History tab for Apple: 5-year table plus revenue, free cash flow and margin charts](docs/screenshot-history.png)

<details>
<summary>Screenshot of the DCF tab</summary>

![DCF tab: assumptions, values from filings with source links, results and forecast](docs/screenshot-dcf.png)

</details>

> This is a learning and analysis tool, not investment advice. A valuation is only as good as
> its assumptions.

---

## What each tab does

### History
Shows 5 fiscal years of numbers in $ millions. Margins are a profit figure divided by revenue.
**Free cash flow** = cash from operations − capital expenditures (money spent on equipment and
buildings). Below the table, a **Sources** list shows, for every number, the SEC tag, the filing
it came from, the period, and a link to the filing.

Cell colours:
- **Red "Missing":** not found in the filings. Anything calculated from it is also Missing, with the reason.
- **Yellow with †:** a substitute figure that may not mean quite the same thing (for example
  "depreciation only" when "depreciation and amortization" isn't reported). The reason is in Sources.

### DCF
A DCF says a company is worth all the cash it will produce in the future, adjusted for the fact
that money later is worth less than money today.

1. Start from the latest year's free cash flow.
2. Grow it for 5 years at **your growth rate**.
3. After year 5, assume it grows slowly forever at **your terminal growth rate**. The value of
   those later years is the *terminal value*: year-6 cash flow ÷ (discount rate − terminal growth).
4. Shrink each future amount to today's money using **your discount rate** (the yearly return an
   investor wants for the risk).
5. Add it all up to get **enterprise value**. Add cash and subtract debt to get **equity value**.
   Divide by shares to get **value per share**.

The three assumptions start at 5%, 9% and 2.5%. These are **placeholders**, not recommendations.
Cash, debt, shares and starting free cash flow are filled in from the filings (with source links)
and you can change them. If one isn't in the filings, its box stays empty until you type a value.

The **sensitivity table** shows value per share for a range of discount rates (rows) and terminal
growth rates (columns). If you enter today's share price, cells are green when the value is at or
above it and red when below.

### Comparables
Similar companies should sell for similar prices relative to their sales and profits. You type in
peer companies and three multiples for each:

| Multiple | Meaning | Applied to |
|---|---|---|
| EV / Revenue | Company value ÷ sales | This company's revenue |
| EV / EBITDA | Company value ÷ operating profit before depreciation & amortization | This company's EBITDA |
| P / E | Share price ÷ earnings per share | This company's diluted EPS |

The app takes the **median** (middle value) of each multiple and turns it into a value per share.
Blank, zero and negative multiples are left out, and the app says which were left out and why.
A chart compares all methods with the DCF and today's price.

Multiples need share prices, and **SEC filings don't contain share prices**, so you look these up
yourself (a finance website or broker report) and note where they came from.

### Export
Downloads an Excel workbook with five sheets: **Summary**, **Historical**, **DCF**, **Comps** and
**Sources**.

- **Blue text:** a typed value, either from the SEC (hover to see the source) or entered by you.
- **Black text:** a formula. **Green text:** a link to another sheet.
- **Yellow fill:** an input you can change. Everything recalculates, including the sensitivity table.

---

## How to run it on your own computer

You only need to do steps 1–5 once. After that, step 6 is all you need each time.

### 1. Install Python
You need **Python 3.11 or newer**.

- **Windows:** download it from [python.org/downloads](https://www.python.org/downloads/). When the
  installer opens, **tick "Add python.exe to PATH"** at the bottom before clicking Install.
- **Mac:** download it from [python.org/downloads](https://www.python.org/downloads/) and run the installer.

To check it worked, open a terminal:
- **Windows:** press the Windows key, type `PowerShell`, and open it.
- **Mac:** press Cmd + Space, type `Terminal`, and open it.

Then type this and press Enter:

```bash
python --version
```

On a Mac, if that says "command not found", use `python3` instead of `python` in every command below.
You should see something like `Python 3.13.1`.

### 2. Download the code
On this repository's GitHub page, click the green **Code** button, then **Download ZIP**. Unzip it
somewhere easy to find, such as your Documents folder.

(If you use git: `git clone https://github.com/suhaniemodi/Company-valuation-tool.git`.)

### 3. Open a terminal in the project folder
Type `cd ` (with a space after it), drag the unzipped folder onto the terminal window, and press Enter.

### 4. Install the app's building blocks
This creates a private space for the app's packages (a "virtual environment") and installs them.

**Windows (PowerShell):**

```bash
python -m venv .venv
```

```bash
.venv\Scripts\Activate.ps1
```

```bash
pip install -r requirements.txt
```

If PowerShell says running scripts is disabled, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, answer `Y`, and try the second command again.

**Mac:**

```bash
python3 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

You'll see `(.venv)` at the start of the terminal line once it's active.

### 5. Add your SEC contact details
The SEC asks every program that downloads its data to send a name and email, so they can contact
you if something goes wrong ([SEC policy](https://www.sec.gov/os/accessing-edgar-data)).

1. In the project folder, make a copy of `config.example.toml` and name the copy `config.toml`.
2. Open `config.toml` in a text editor (Notepad on Windows, TextEdit on Mac) and replace the
   placeholders with your own name and email.

`config.toml` is listed in `.gitignore`, so it stays on your computer and **is never uploaded to GitHub**.

### 6. Start the app
In the terminal (with `(.venv)` showing):

```bash
streamlit run app.py
```

Your browser opens the app at `http://localhost:8501`. Type a ticker and click **Load company**.
To stop the app, click the terminal and press **Ctrl + C**.

**Next time:** open a terminal in the project folder, activate the environment (the second command in
step 4), then run step 6.

### Run the tests (optional)
The project has automated tests that check the calculations. They don't need the internet:

```bash
pytest
```

---

## Limits: read before trusting a number

- **Banks and insurers.** Their filings don't separate cost of revenue or capital expenditures the
  way other companies' do, so free cash flow, and any DCF built on it, isn't meaningful. The app
  detects these companies and shows a warning. Some numbers, like gross profit, will show as Missing.
- **Debt.** "Total debt" is long-term debt **including the portion due within a year** (SEC tag
  `LongTermDebt`). If a company doesn't report that, the app adds the non-current and current parts,
  or flags that only the non-current part was found. **Not included:** leases, short-term borrowings
  and commercial paper. If those matter for a company, add them in the debt box on the DCF tab.
- **Cash.** "Cash" is cash and cash equivalents only (`CashAndCashEquivalentsAtCarryingValue`).
  **Short-term investments are not included.** If a company doesn't report that tag, the app uses a
  version that includes restricted cash and flags it. You can type a different amount on the DCF tab.
- **Shares.** The latest count from the cover page of the most recent filing. Classes such as Class A
  and Class C are added together. If the cover count isn't available, diluted weighted-average shares
  are used and labelled.
- **Annual data only.** Figures come from 10-K annual reports. Quarterly results since the last 10-K
  aren't included.
- **Different names for the same thing.** Companies don't always use the same SEC tag. The app tries a
  short list of known alternatives and labels any substitute it uses. If none is found, it says Missing.
- **US companies filing 10-Ks only.** Foreign companies that file 20-F or 40-F reports aren't supported.
- **No stock prices.** SEC data has no market prices, so share prices and peer multiples are typed in by you.
- **Simple DCF.** A single growth rate for 5 years, end-of-year cash flows, and a discount rate you
  choose (the app doesn't calculate a WACC).

---

## How it works (for the curious)

| File | What it does |
|---|---|
| `app.py` | The web page: ticker box, tabs, History tab |
| `ui_dcf.py`, `ui_comps.py`, `ui_export.py` | The DCF, Comparables and Export tabs |
| `valuation/sec_client.py` | Downloads from SEC EDGAR, with a one-day cache in `.cache/` |
| `valuation/financials.py` | Picks the annual figures out of the SEC data and records each source |
| `valuation/history.py` | Growth, margins and free cash flow |
| `valuation/dcf.py` | The DCF and sensitivity calculations |
| `valuation/comps.py` | Peer multiples and implied values |
| `valuation/export.py` | Builds the Excel workbook with formulas |
| `tests/` | Automated tests |

Data comes from two free SEC endpoints:
`https://www.sec.gov/files/company_tickers.json` (ticker → company ID) and
`https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` (every tagged number in the
company's filings).
