import json
import re
import pandas as pd
from playwright.sync_api import sync_playwright

TEST_URLS = [
  "https://www.bikewale.com/ducati-bikes/multistrada-v2/",
  "https://www.bikewale.com/bmw-bikes/k-1600/",
  "https://www.bikewale.com/kawasaki-bikes/kle500-s/",
  "https://www.bikewale.com/kawasaki-bikes/versys-1100/",
  "https://www.bikewale.com/kawasaki-bikes/versys-650/",
  "https://www.bikewale.com/triumph-bikes/new-tiger-1200/",
  "https://www.bikewale.com/triumph-bikes/tiger-sport-660/",
  "https://www.bikewale.com/zontes-bikes/350x/",
  "https://www.bikewale.com/honda-bikes/Goldwing/"
]  

# Exact column order matching final_BikeDex_dataset.csv
DATASET_COLUMNS = [
    "brand",
    "model",
    "category",
    "price_inr",
    "seat_height_mm",
    "weight_kg",
    "ground_clearance_mm",
    "fuel_tank_l",
    "engine_cc",
    "power_bhp",
    "torque_nm",
    "top_speed_kmph",
    "mileage_kmpl",
    "riding_posture",
    "beginner_friendly",
    "city_score",
    "highway_score",
    "touring_score",
    "offroad_score",
    "pillion_comfort_score",
    "maintenance_score",
    "ownership_difficulty",
    "effective_seat_height_score",
    "recommended_min_height_cm",
    "price_segment",
    "overall_score",
]

OUTPUT_EXCEL = "tourer_bike.xlsx"


def extract_number(text):
    if not text:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)", str(text))
    return float(match.group(1)) if match else None


def extract_cooling(engine_text):
    if not engine_text:
        return None
    low = engine_text.lower()
    if "air/oil" in low or "air-oil" in low:
        return "Air/Oil Cooled"
    if "liquid" in low:
        return "Liquid Cooled"
    if "oil" in low:
        return "Oil Cooled"
    if "air" in low:
        return "Air Cooled"
    return None


def find_product_ld(data):
    """Handles single dict, list of dicts, or @graph arrays in JSON-LD."""
    if isinstance(data, dict):
        if data.get("@type") == "Product":
            return data
        if "@graph" in data and isinstance(data["@graph"], list):
            for item in data["@graph"]:
                found = find_product_ld(item)
                if found:
                    return found
    elif isinstance(data, list):
        for item in data:
            found = find_product_ld(item)
            if found:
                return found
    return None


def parse_bike(page, url):
    print(f"\nFetching: {url}")
    page.goto(url, wait_until="networkidle", timeout=45000)
    page.wait_for_timeout(1500)

    record = {"url": url}

    # ── LAYER 1: Structured JSON-LD (@type: Product) ──
    for script in page.locator('script[type="application/ld+json"]').all():
        try:
            raw = json.loads(script.inner_text().strip())
        except json.JSONDecodeError:
            continue

        data = find_product_ld(raw)
        if not data:
            continue

        record["brand"] = (data.get("brand") or {}).get("name")
        record["model"] = data.get("model")
        record["release_date"] = data.get("releaseDate")

        offers = data.get("offers") or {}
        record["price_low"] = offers.get("lowPrice")
        record["price_high"] = offers.get("highPrice")

        images = data.get("image") or []
        record["image_url"] = images[0].get("url") if images else None

        weight = data.get("weight") or {}
        record["kerb_weight_kg"] = extract_number(weight.get("value"))

        desc = data.get("description", "")
        style_match = re.search(r"is an?\s+([a-zA-Z\s-]+?)\s+bike", desc, re.IGNORECASE)
        record["body_style"] = style_match.group(1).strip().title() if style_match else None

        props = {
            p.get("name"): p.get("value")
            for p in data.get("additionalProperty", [])
            if p.get("name")
        }
        record["displacement_cc"] = extract_number(props.get("Displacement"))
        record["max_power_bhp"] = extract_number(props.get("Max Power(bhp)"))
        record["max_torque_nm"] = extract_number(props.get("Max Torque(Nm)"))
        record["mileage_arai"] = extract_number(props.get("Mileage - ARAI"))
        record["mileage_owner"] = extract_number(props.get("Mileage - Owner Reported"))
        record["transmission"] = props.get("Transmission")
        record["fuel_tank_l"] = extract_number(props.get("Fuel Tank Capacity"))
        record["seat_height_mm"] = extract_number(props.get("Seat Height"))
        record["top_speed_kmph"] = extract_number(props.get("Top Speed"))
        record["wheel_type"] = props.get("Wheel Type")
        break

    # ── H1 & META FALLBACKS ──
    heading = page.locator("h1").first
    if heading.count() > 0:
        full_title = heading.inner_text().strip()
        known_brands = [
            "Royal Enfield",
            "Harley Davidson",
            "Brixton Motorcycles",
            "Moto Guzzi",
            "Moto Morini",
            "Hop Electric",
            "Pure EV",
            "QJ Motor",
            "TVS",
            "Yamaha",
            "Bajaj",
            "Honda",
            "Hero",
            "KTM",
            "Suzuki",
            "Triumph",
            "Ducati",
            "Kawasaki",
            "Aprilia",
            "Husqvarna",
            "Benelli",
            "Zontes",
            "Jawa",
            "Yezdi",
        ]
        heading_brand = next(
            (brand for brand in known_brands if full_title.lower().startswith(brand.lower())),
            full_title.split(" ", 1)[0],
        )
        heading_model = (
            full_title[len(heading_brand):].strip()
            if full_title.lower().startswith(heading_brand.lower())
            else ""
        )

        if not record.get("brand"):
            record["brand"] = heading_brand
        if not record.get("model"):
            record["model"] = heading_model

    if not record.get("image_url"):
        og_image = page.locator('meta[property="og:image"]').first
        if og_image.count() > 0:
            record["image_url"] = og_image.get_attribute("content")

    if not record.get("body_style") or record.get("price_low") is None or record.get("price_high") is None:
        meta_desc_tag = page.locator('meta[name="description"]').first
        meta_desc = meta_desc_tag.get_attribute("content") if meta_desc_tag.count() > 0 else ""

        if meta_desc:
            if not record.get("body_style"):
                style_match = re.search(r"is an?\s+([a-zA-Z\s-]+?)\s+bike", meta_desc, re.IGNORECASE)
                record["body_style"] = style_match.group(1).strip().title() if style_match else None

            if record.get("price_low") is None or record.get("price_high") is None:
                price_match = re.search(r"Rs\.\s*([\d,]+)(?:\s*-\s*Rs\.\s*([\d,]+))?", meta_desc)
                if price_match:
                    low = int(price_match.group(1).replace(",", ""))
                    high = int(price_match.group(2).replace(",", "")) if price_match.group(2) else low
                    record["price_low"] = low
                    record["price_high"] = high

    # ── LAYER 2: CSS-Free specsAndFeatures Section ──
    record["engine_type_raw"] = None
    record["cylinders"] = None
    record["cooling_system"] = None
    record["ground_clearance_mm"] = None

    fallback_fields = [
        ("displacement", "displacement_cc", True),
        ("max power", "max_power_bhp", True),
        ("max torque", "max_torque_nm", True),
        ("kerb weight", "kerb_weight_kg", True),
        ("seat height", "seat_height_mm", True),
        ("fuel tank capacity", "fuel_tank_l", True),
        ("ground clearance", "ground_clearance_mm", True),
        ("mileage - owner reported", "mileage_owner", True),
        ("mileage - arai", "mileage_arai", True),
        ("top speed", "top_speed_kmph", True),
        ("transmission", "transmission", False),
        ("front brake", "front_brake", False),
        ("rear brake", "rear_brake", False),
        ("wheel type", "wheel_type", False),
    ]

    specs_section = page.locator('[data-sectionhash="specsAndFeatures"]')
    if specs_section.count() > 0:
        specs_section.first.scroll_into_view_if_needed()
        page.wait_for_timeout(800)

        raw_text = specs_section.first.inner_text()
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

        for i, line in enumerate(lines):
            if "\t" in line:
                parts = [p.strip() for p in line.split("\t") if p.strip()]
                if len(parts) >= 2:
                    label, val = parts[0].lower(), parts[1]
                else:
                    continue
            else:
                label = line.lower()
                val = lines[i + 1] if i + 1 < len(lines) else ""

            if "engine type" in label and not record["engine_type_raw"]:
                record["engine_type_raw"] = val
                cyl = re.search(r"(\d+)\s*cylinder", val, re.IGNORECASE)
                record["cylinders"] = int(cyl.group(1)) if cyl else None
                record["cooling_system"] = extract_cooling(val)
                continue

            for keyword, key, is_numeric in fallback_fields:
                if keyword in label and record.get(key) is None:
                    record[key] = extract_number(val) if is_numeric else val
                    break

    return record


def to_dataset_row(record):
    """Maps a raw scraped record into the exact 26-column final_BikeDex_dataset schema."""
    mileage = record.get("mileage_arai")
    if mileage is None:
        mileage = record.get("mileage_owner")

    return {
        "brand": record.get("brand"),
        "model": record.get("model"),
        "category": record.get("body_style"),
        "price_inr": record.get("price_low"),
        "seat_height_mm": record.get("seat_height_mm"),
        "weight_kg": record.get("kerb_weight_kg"),
        "ground_clearance_mm": record.get("ground_clearance_mm"),
        "fuel_tank_l": record.get("fuel_tank_l"),
        "engine_cc": record.get("displacement_cc"),
        "power_bhp": record.get("max_power_bhp"),
        "torque_nm": record.get("max_torque_nm"),
        "top_speed_kmph": record.get("top_speed_kmph"),
        "mileage_kmpl": mileage,
        "riding_posture": None,
        "beginner_friendly": None,
        "city_score": None,
        "highway_score": None,
        "touring_score": None,
        "offroad_score": None,
        "pillion_comfort_score": None,
        "maintenance_score": None,
        "ownership_difficulty": None,
        "effective_seat_height_score": None,
        "recommended_min_height_cm": None,
        "price_segment": None,
        "overall_score": None,
    }


def main():
    rows = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()

        for url in TEST_URLS:
            try:
                raw_record = parse_bike(page, url)
                rows.append(to_dataset_row(raw_record))
            except Exception as e:
                print(f"  [ERROR] Failed {url}: {e}")

        browser.close()

    df = pd.DataFrame(rows, columns=DATASET_COLUMNS)
    df.to_excel(OUTPUT_EXCEL, index=False)

    print(f"\nExported {len(df)} bikes to {OUTPUT_EXCEL} with exact 26-column schema!")


if __name__ == "__main__":
    main()