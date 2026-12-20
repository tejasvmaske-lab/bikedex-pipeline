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

        # Build a lookup map from normalized slug -> live BikeWale URL
        print("[Backfill] Fetching live BikeWale URLs for matching...")
        live_urls = fetch_all_bike_urls(page)
        url_by_slug = {}
        for u in live_urls:
            parts = [seg for seg in u.strip("/").split("/") if seg]
            if len(parts) >= 2:
                brand_slug = normalize(parts[-2].replace("-bikes", ""))
                model_slug = normalize(parts[-1])
                url_by_slug[brand_slug + model_slug] = u

        updated_count = 0
        for row in rows_to_fill:
            bike_id = row["id"]
            brand = row.get("brand") or ""
            model = row.get("model") or ""
            target_url = row.get("source_url")

            if not target_url:
                key = normalize(brand) + normalize(model)
                target_url = url_by_slug.get(key)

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