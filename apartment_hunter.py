#!/usr/bin/env python3
"""
Apartment Hunter CLI
Uses Ollama (Gemma 4) to analyze scraped Craigslist listings and generate a PDF report
of the top 3 matches based on your amenities and rent preferences.
"""

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# ──────────────────────────────────────────────
# SCRAPER
# ──────────────────────────────────────────────

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Cache-Control": "max-age=0",
}


def build_craigslist_url(city: str, max_price: int, min_price: int, bedrooms: int | None) -> str:
    base = f"https://{city}.craigslist.org/search/apa"
    params = [f"max_price={max_price}", f"min_price={min_price}", "availabilityMode=0"]
    if bedrooms is not None:
        params.append(f"min_bedrooms={bedrooms}&max_bedrooms={bedrooms}")
    return base + "?" + "&".join(params)


def scrape_craigslist(city: str, max_price: int, min_price: int, bedrooms: int | None, limit: int = 20) -> list[dict]:
    url = build_craigslist_url(city, max_price, min_price, bedrooms)
    print(f"\n🔍  Scraping Craigslist: {url}")

    session = requests.Session()
    # Warm up the session with a homepage visit first
    try:
        session.get(f"https://{city}.craigslist.org", headers=HEADERS, timeout=10)
        time.sleep(1)
    except Exception:
        pass

    try:
        resp = session.get(url, headers=HEADERS, timeout=15)
        if resp.status_code == 403:
            print("⚠️   Craigslist returned 403. Retrying with delay...")
            time.sleep(3)
            resp = session.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"❌  Failed to reach Craigslist: {e}")
        sys.exit(1)

    soup = BeautifulSoup(resp.text, "html.parser")
    listings = []

    # Try all known Craigslist listing selectors (they change over time)
    items = (
        soup.select("li.cl-search-result") or
        soup.select("li.cl-static-search-result") or
        soup.select(".result-row") or
        soup.select("[data-pid]") or
        soup.select("li[data-pid]")
    )
    items = items[:limit]

    if not items:
        # Last resort: parse the JSON-LD data Craigslist embeds in the page
        listings = _parse_json_ld(soup, city, limit)
        if listings:
            print(f"   Found {len(listings)} listing(s) via page data.")
            return listings
        print("❌  Could not parse any listings. Craigslist may be blocking automated requests.")
        print("    Try running the script again in a few minutes, or open the URL in your browser to verify it works.")
        sys.exit(1)

    print(f"   Found {len(items)} raw listing(s). Fetching details...")

    for item in items:
        try:
            # Title / link
            title_el = (
                item.select_one("a.cl-app-anchor") or
                item.select_one(".result-title") or
                item.select_one("a[href*='craigslist.org']")
            )
            if not title_el:
                continue
            title = title_el.get_text(strip=True)
            link = title_el.get("href", "")
            if link and not link.startswith("http"):
                link = f"https://{city}.craigslist.org{link}"

            # Price
            price_el = item.select_one(".priceinfo") or item.select_one(".result-price") or item.select_one("[class*='price']")
            price_text = price_el.get_text(strip=True) if price_el else "N/A"

            # Location / hood
            hood_el = item.select_one(".location") or item.select_one(".result-hood") or item.select_one("[class*='location']")
            location = hood_el.get_text(strip=True).strip("() ") if hood_el else city

            # Meta (beds/baths/sqft)
            meta_el = item.select_one(".meta") or item.select_one(".housing") or item.select_one("[class*='meta']")
            meta_text = meta_el.get_text(strip=True) if meta_el else ""

            listing = {
                "title": title,
                "price": price_text,
                "location": location,
                "meta": meta_text,
                "url": link,
                "description": "",
            }

            if link:
                listing["description"] = fetch_listing_description(link, session)
                time.sleep(0.6)

            listings.append(listing)
        except Exception:
            continue

    print(f"   Scraped {len(listings)} listing(s) successfully.")
    return listings


def _parse_json_ld(soup: BeautifulSoup, city: str, limit: int) -> list[dict]:
    """Fallback: extract listing data from embedded JSON in the page."""
    listings = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
            items = data if isinstance(data, list) else data.get("itemListElement", [])
            for item in items[:limit]:
                thing = item.get("item", item)
                name = thing.get("name", "Apartment")
                url = thing.get("url", "")
                price = str(thing.get("offers", {}).get("price", "N/A"))
                address = thing.get("address", {})
                location = address.get("addressLocality", city) if isinstance(address, dict) else city
                listings.append({
                    "title": name,
                    "price": f"${price}" if price != "N/A" else "N/A",
                    "location": location,
                    "meta": "",
                    "url": url,
                    "description": "",
                })
        except Exception:
            continue
    return listings[:limit]


def fetch_listing_description(url: str, session: requests.Session | None = None) -> str:
    try:
        getter = session or requests
        resp = getter.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        desc_el = soup.select_one("#postingbody") or soup.select_one(".body") or soup.select_one("[id*='posting']")
        if desc_el:
            return desc_el.get_text(separator=" ", strip=True)[:1500]
    except Exception:
        pass
    return ""


# ──────────────────────────────────────────────
# OLLAMA / GEMMA 4
# ──────────────────────────────────────────────

OLLAMA_URL = "http://localhost:11434/api/chat"


def build_prompt(listings: list[dict], amenities: list[str], max_price: int, min_price: int) -> str:
    listings_text = ""
    for i, l in enumerate(listings, 1):
        listings_text += f"""
--- Listing {i} ---
Title: {l['title']}
Price: {l['price']}
Location: {l['location']}
Meta: {l['meta']}
URL: {l['url']}
Description: {l['description'] or 'No description available'}
"""

    amenities_str = ", ".join(amenities)

    return f"""You are an apartment-hunting assistant. Analyze the listings below and pick the TOP 3 best matches.

USER PREFERENCES:
- Desired amenities: {amenities_str}
- Budget range: ${min_price} – ${max_price}/month

LISTINGS:
{listings_text}

For each of the top 3 listings, respond ONLY with a JSON array (no markdown, no extra text). Format:
[
  {{
    "rank": 1,
    "title": "...",
    "price": "...",
    "location": "...",
    "url": "...",
    "matched_amenities": ["amenity1", "amenity2"],
    "missing_amenities": ["amenity3"],
    "nearby": "Brief description of what's around this area (restaurants, transit, parks, etc.)",
    "summary": "2-3 sentence summary of why this is a great pick",
    "score": 85
  }},
  ...
]

Base score (0-100) on: amenity match, price fit within budget, location quality.
"""


def query_ollama(prompt: str, model: str = "gemma3:4b") -> list[dict]:
    print(f"\n🤖  Querying Ollama ({model})... (this may take 30-60s)")
    
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0.3, "num_predict": 2000},
    }

    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=120)
        resp.raise_for_status()
    except requests.ConnectionError:
        print("❌  Cannot connect to Ollama. Is it running? Try: ollama serve")
        sys.exit(1)
    except requests.RequestException as e:
        print(f"❌  Ollama request failed: {e}")
        sys.exit(1)

    raw = resp.json().get("message", {}).get("content", "")
    
    # Strip markdown fences if present
    raw = re.sub(r"```(?:json)?", "", raw).strip()

    # Extract JSON array
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if not match:
        print("⚠️   Ollama response didn't contain valid JSON. Raw output saved to ollama_raw.txt")
        Path("ollama_raw.txt").write_text(raw)
        sys.exit(1)

    try:
        results = json.loads(match.group())
        return results[:3]
    except json.JSONDecodeError as e:
        print(f"❌  JSON parse error: {e}")
        Path("ollama_raw.txt").write_text(raw)
        sys.exit(1)


# ──────────────────────────────────────────────
# PDF REPORT
# ──────────────────────────────────────────────

RANK_COLORS = [
    colors.HexColor("#F4A200"),  # gold
    colors.HexColor("#9E9E9E"),  # silver
    colors.HexColor("#A0522D"),  # bronze
]

RANK_LABELS = ["🥇  BEST MATCH", "🥈  2ND PLACE", "🥉  3RD PLACE"]


def generate_pdf(top3: list[dict], amenities: list[str], city: str, max_price: int, min_price: int, output_path: str):
    doc = SimpleDocTemplate(
        output_path,
        pagesize=letter,
        rightMargin=0.75 * inch,
        leftMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )

    styles = getSampleStyleSheet()
    story = []

    # ── Header ──
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontSize=26,
        textColor=colors.HexColor("#1A1A2E"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "SubTitle",
        parent=styles["Normal"],
        fontSize=11,
        textColor=colors.HexColor("#555555"),
        spaceAfter=6,
    )
    label_style = ParagraphStyle(
        "Label",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#888888"),
        spaceBefore=2,
    )

    story.append(Paragraph("🏠  Apartment Hunter Report", title_style))
    story.append(Paragraph(
        f"City: <b>{city.title()}</b>   |   Budget: <b>${min_price:,} – ${max_price:,}/mo</b>   |   "
        f"Generated: <b>{datetime.now().strftime('%b %d, %Y %I:%M %p')}</b>",
        sub_style,
    ))

    amenity_chips = "  ".join([f"[ {a} ]" for a in amenities])
    story.append(Paragraph(f"<b>Desired Amenities:</b>  {amenity_chips}", sub_style))
    story.append(HRFlowable(width="100%", thickness=2, color=colors.HexColor("#1A1A2E"), spaceAfter=18))

    # ── Each listing ──
    for i, apt in enumerate(top3):
        rank_color = RANK_COLORS[i]
        rank_label = RANK_LABELS[i]
        score = apt.get("score", "N/A")

        # Rank badge row
        rank_style = ParagraphStyle(
            f"rank_{i}",
            parent=styles["Heading2"],
            fontSize=13,
            textColor=colors.white,
            backColor=rank_color,
            borderPadding=(6, 10, 6, 10),
            spaceAfter=0,
        )
        story.append(Paragraph(f"  {rank_label}   |   Match Score: {score}/100", rank_style))

        # Title + price table
        info_data = [
            [
                Paragraph(f"<b>{apt.get('title', 'N/A')}</b>", styles["Normal"]),
                Paragraph(f"<font color='#1A7A4A' size=14><b>{apt.get('price', 'N/A')}</b></font>", styles["Normal"]),
            ],
            [
                Paragraph(f"📍  {apt.get('location', 'N/A')}", styles["Normal"]),
                Paragraph(f"<link href='{apt.get('url', '')}' color='#1155CC'>View Listing →</link>", styles["Normal"]) if apt.get("url") else Paragraph("", styles["Normal"]),
            ],
        ]
        info_table = Table(info_data, colWidths=[4.5 * inch, 2.5 * inch])
        info_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8F8F8")),
            ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#DDDDDD")),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#EEEEEE")),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        story.append(info_table)
        story.append(Spacer(1, 8))

        # Amenities match table
        matched = apt.get("matched_amenities", [])
        missing = apt.get("missing_amenities", [])

        amenity_rows = [
            [
                Paragraph("<b>✅  Amenities Included</b>", styles["Normal"]),
                Paragraph("<b>❌  Amenities Missing</b>", styles["Normal"]),
            ],
            [
                Paragraph(
                    "<br/>".join([f"• {a}" for a in matched]) if matched else "<i>None confirmed</i>",
                    styles["Normal"],
                ),
                Paragraph(
                    "<br/>".join([f"• {a}" for a in missing]) if missing else "<i>All amenities found!</i>",
                    styles["Normal"],
                ),
            ],
        ]
        amen_table = Table(amenity_rows, colWidths=[3.5 * inch, 3.5 * inch])
        amen_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#E8F5E9")),
            ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#FEEBEE")),
            ("BACKGROUND", (0, 1), (0, 1), colors.HexColor("#F1F8F2")),
            ("BACKGROUND", (1, 1), (1, 1), colors.HexColor("#FFF5F5")),
            ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CCCCCC")),
            ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#DDDDDD")),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 10),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        story.append(amen_table)
        story.append(Spacer(1, 8))

        # Nearby area
        nearby = apt.get("nearby", "")
        if nearby:
            nearby_style = ParagraphStyle(
                "nearby",
                parent=styles["Normal"],
                fontSize=10,
                backColor=colors.HexColor("#EEF3FB"),
                borderPadding=(8, 10, 8, 10),
                spaceAfter=6,
            )
            story.append(Paragraph(f"<b>🗺  What's Nearby:</b>  {nearby}", nearby_style))

        # Summary
        summary = apt.get("summary", "")
        if summary:
            sum_style = ParagraphStyle(
                "summary",
                parent=styles["Normal"],
                fontSize=10,
                textColor=colors.HexColor("#333333"),
                backColor=colors.HexColor("#FAFAFA"),
                borderPadding=(8, 10, 8, 10),
                leftIndent=0,
            )
            story.append(Paragraph(f"<b>📝  Why This Listing:</b>  {summary}", sum_style))

        if i < len(top3) - 1:
            story.append(Spacer(1, 20))
            story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#DDDDDD"), spaceAfter=16))

    # ── Footer ──
    story.append(Spacer(1, 20))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#CCCCCC")))
    story.append(Paragraph(
        "Generated by Apartment Hunter CLI  •  Powered by Ollama + Gemma 4  •  Data sourced from Craigslist",
        ParagraphStyle("footer", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#AAAAAA"), alignment=1),
    ))

    doc.build(story)
    print(f"\n✅  PDF report saved to: {output_path}")


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="🏠  Apartment Hunter CLI — Powered by Ollama + Gemma 4",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python apartment_hunter.py --city houston --max-price 1800 --amenities "gym,parking,in-unit laundry,pet friendly"
  python apartment_hunter.py --city austin --min-price 900 --max-price 1500 --bedrooms 2 --amenities "pool,dishwasher"
        """,
    )
    parser.add_argument("--city", required=True, help="Craigslist city subdomain (e.g. houston, austin, dallas)")
    parser.add_argument("--max-price", type=int, required=True, help="Maximum monthly rent ($)")
    parser.add_argument("--min-price", type=int, default=0, help="Minimum monthly rent (default: 0)")
    parser.add_argument("--bedrooms", type=int, default=None, help="Number of bedrooms (optional)")
    parser.add_argument("--amenities", required=True, help="Comma-separated list of desired amenities")
    parser.add_argument("--model", default="gemma3:4b", help="Ollama model to use (default: gemma3:4b)")
    parser.add_argument("--output", default="apartment_report.pdf", help="Output PDF filename (default: apartment_report.pdf)")
    parser.add_argument("--limit", type=int, default=20, help="Max listings to scrape (default: 20)")
    return parser.parse_args()


def main():
    args = parse_args()
    amenities = [a.strip() for a in args.amenities.split(",") if a.strip()]

    print("\n" + "═" * 55)
    print("  🏠  APARTMENT HUNTER CLI")
    print("═" * 55)
    print(f"  City       : {args.city}")
    print(f"  Budget     : ${args.min_price:,} – ${args.max_price:,}/mo")
    print(f"  Bedrooms   : {args.bedrooms if args.bedrooms else 'Any'}")
    print(f"  Amenities  : {', '.join(amenities)}")
    print(f"  Model      : {args.model}")
    print("═" * 55)

    # 1. Scrape
    listings = scrape_craigslist(
        city=args.city,
        max_price=args.max_price,
        min_price=args.min_price,
        bedrooms=args.bedrooms,
        limit=args.limit,
    )

    if not listings:
        print("❌  No listings found. Try adjusting your price range or city.")
        sys.exit(1)

    # 2. Ask Ollama
    prompt = build_prompt(listings, amenities, args.max_price, args.min_price)
    top3 = query_ollama(prompt, model=args.model)

    if not top3:
        print("❌  Ollama returned no results.")
        sys.exit(1)

    # 3. Print summary to terminal
    print("\n" + "─" * 55)
    print("  TOP 3 APARTMENTS")
    print("─" * 55)
    for apt in top3:
        print(f"\n  #{apt.get('rank')}  {apt.get('title', 'N/A')}")
        print(f"      Price    : {apt.get('price', 'N/A')}")
        print(f"      Location : {apt.get('location', 'N/A')}")
        print(f"      Score    : {apt.get('score', 'N/A')}/100")
        matched = apt.get("matched_amenities", [])
        missing = apt.get("missing_amenities", [])
        print(f"      ✅ Has    : {', '.join(matched) if matched else 'None confirmed'}")
        print(f"      ❌ Missing: {', '.join(missing) if missing else 'None — all found!'}")

    # 4. Generate PDF
    print("\n📄  Generating PDF report...")
    generate_pdf(
        top3=top3,
        amenities=amenities,
        city=args.city,
        max_price=args.max_price,
        min_price=args.min_price,
        output_path=args.output,
    )

    print("\n🎉  Done! Open your report: " + args.output)
    print("═" * 55 + "\n")


if __name__ == "__main__":
    main()