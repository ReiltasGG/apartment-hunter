# 🏠 Apartment Hunter CLI

A terminal-based apartment hunter powered by **Ollama + Gemma 4**. Scrapes Craigslist listings,
uses the local LLM to rank them against your amenity wishlist, and outputs a clean **PDF report**
of the top 3 matches.

---

## Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com) installed and running
- Gemma 4 model pulled in Ollama

---

## Setup

### 1. Clone / copy the project folder

```bash
cd ~/your-projects
# copy or clone this folder here
```

### 2. Create & activate a virtual environment

```bash
python3 -m venv venv
source venv/bin/activate        # macOS / Linux
# venv\Scripts\activate         # Windows
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Pull Gemma 4 in Ollama (if you haven't already)

```bash
ollama pull gemma3:4b
```

> Gemma 3 4B is the current Ollama model name for Gemma 4. If Ollama adds a dedicated
> `gemma4` tag, swap `--model gemma4` in your command.

### 5. Make sure Ollama is running

```bash
ollama serve
# (leave this terminal open, or run it in the background)
```

---

## Usage

```bash
python apartment_hunter.py \
  --city houston \
  --max-price 1800 \
  --amenities "gym,parking,in-unit laundry,pet friendly,dishwasher"
```

### All options

| Flag | Required | Description |
|------|----------|-------------|
| `--city` | ✅ | Craigslist city subdomain (e.g. `houston`, `austin`, `dallas`) |
| `--max-price` | ✅ | Max monthly rent in dollars |
| `--min-price` | ❌ | Min monthly rent (default: 0) |
| `--bedrooms` | ❌ | Filter by number of bedrooms |
| `--amenities` | ✅ | Comma-separated list of desired amenities |
| `--model` | ❌ | Ollama model to use (default: `gemma3:4b`) |
| `--output` | ❌ | Output PDF filename (default: `apartment_report.pdf`) |
| `--limit` | ❌ | Max listings to scrape (default: 20) |

### More examples

```bash
# 2-bedroom in Austin under $1500
python apartment_hunter.py \
  --city austin \
  --min-price 900 \
  --max-price 1500 \
  --bedrooms 2 \
  --amenities "pool,balcony,washer/dryer,no carpet"

# Save to a custom PDF name
python apartment_hunter.py \
  --city dallas \
  --max-price 2000 \
  --amenities "gym,rooftop,doorman,fiber internet" \
  --output dallas_hunt_june.pdf
```

---

## Output

Running the script will:

1. Print a live summary to the terminal as it scrapes and queries
2. Show the top 3 results inline in the terminal
3. Save a **PDF report** (`apartment_report.pdf` by default) containing:
   - Rent, location, and listing link
   - ✅ Amenities found / ❌ Amenities missing
   - What's nearby (restaurants, transit, parks)
   - AI-generated summary of why it's a good pick
   - Match score out of 100

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `Cannot connect to Ollama` | Run `ollama serve` in another terminal |
| `No listings found` | Widen price range or check city spelling |
| `JSON parse error` | Raw Ollama output saved to `ollama_raw.txt` for debugging |
| Slow scraping | Normal — each listing page fetch has a ~0.4s delay to be polite |
| Craigslist blocks request | Try reducing `--limit` or wait a few minutes and retry |
