import re
from playwright.sync_api import sync_playwright
from get_bike_url import fetch_all_bike_urls
from probe_bikewale_2 import (
    get_supabase_client,
    parse_bike,
    map_to_supabase_row,
)

BACKFILL_FIELDS = (
    "image_url",
    "price_low",
    "price_high",
    "cylinders",
    "cooling_system",
    "transmission",
    "front_brake",
    "rear_brake",
    "wheel_type",
    "release_date",
    "source_url",
)


def normalize(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def find_best_url(brand: str, model: str, live_urls: list[str]) -> str | None:
    b_norm = normalize(brand)
    m_norm = normalize(model)
    m_tokens = set(re.findall(r"[a-z0-9]+", model.lower()))

    exact_key = b_norm + m_norm
    best_url = None
    best_score = 0

    for u in live_urls:
        parts = [seg for seg in u.strip("/").split("/") if seg]
        if len(parts) < 2:
            continue
        url_brand = normalize(parts[-2].replace("-bikes", ""))
        url_model = normalize(parts[-1])

        if url_brand != b_norm:
            continue
        if (url_brand + url_model) == exact_key:
            return u

        # Substring match (e.g. "42bobber" inside "allstars42bobber")
        if url_model and (url_model in m_norm or m_norm in url_model):
            score = len(url_model) + 10
            if score > best_score:
                best_score = score
                best_url = u
            continue

        # Token overlap fallback
        u_tokens = set(re.findall(r"[a-z0-9]+", parts[-1].lower()))
        overlap = len(m_tokens & u_tokens)
        if overlap > 0 and overlap > best_score:
            best_score = overlap
            best_url = u

    return best_url


def main():
    supabase = get_supabase_client()

    # Fetch existing bikes that are missing image_url
    resp = (
        supabase.table("bikes")
        .select("id, brand, model, source_url, " + ", ".join(BACKFILL_FIELDS))
        .is_("image_url", "null")
        .execute()
    )
    rows_to_fill = resp.data or []
    print(f"[Backfill] Found {len(rows_to_fill)} bike(s) in `bikes` missing image_url.")

    if not rows_to_fill:
        print("[Backfill] Everything is already filled in.")
        return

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

        print("[Backfill] Fetching live BikeWale URLs for matching...")
        live_urls = fetch_all_bike_urls(page)

        updated_count = 0
        for row in rows_to_fill:
            bike_id = row["id"]
            brand = row.get("brand") or ""
            model = row.get("model") or ""
            target_url = row.get("source_url")

            if not target_url:
                target_url = find_best_url(brand, model, live_urls)

            if not target_url:
                print(f"[SKIP] No matching BikeWale URL for: {brand} {model} (id={bike_id})")
                continue

            try:
                parsed = parse_bike(page, target_url)
                mapped = map_to_supabase_row(parsed)

                # Only fill columns that are currently NULL/empty
                patch = {
                    field: mapped.get(field)
                    for field in BACKFILL_FIELDS
                    if row.get(field) is None and mapped.get(field) is not None
                }

                if not patch:
                    print(f"[SKIP] Nothing new to update for: {brand} {model}")
                    continue

                supabase.table("bikes").update(patch).eq("id", bike_id).execute()
                updated_count += 1
                print(f"[OK] Updated {brand} {model}: {list(patch.keys())}")
            except Exception as exc:
                print(f"[WARN] Failed backfill for {brand} {model} ({target_url}): {exc}")

        browser.close()

    print(f"\n[Backfill] Done! Updated {updated_count} bike(s) in `public.bikes`.")


if __name__ == "__main__":
    main()