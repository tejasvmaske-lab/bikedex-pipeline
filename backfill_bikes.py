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


def find_best_url(brand: str, model: str, live_urls: list[str], used_urls: set[str]) -> str | None:
    b_norm = normalize(brand)
    m_norm = normalize(model)
    exact_key = b_norm + m_norm

    best_url = None
    best_score = 0

    for u in live_urls:
        if u in used_urls:
            continue

        parts = [seg for seg in u.strip("/").split("/") if seg]
        if len(parts) < 2:
            continue
        url_brand = normalize(parts[-2].replace("-bikes", ""))
        url_model = normalize(parts[-1])

        if url_brand != b_norm:
            continue

        # 1. Exact brand + model match
        if (url_brand + url_model) == exact_key:
            return u

        # 2. Strict substring match (prefer longer, closer matches)
        if url_model and len(url_model) >= 4 and (url_model in m_norm or m_norm in url_model):
            score = len(url_model)
            if score > best_score:
                best_score = score
                best_url = u

    return best_url


def main():
    supabase = get_supabase_client()

    # Track already-assigned source_urls to avoid unique constraint collisions
    existing_resp = supabase.table("bikes").select("source_url").execute()
    used_urls = {r["source_url"] for r in (existing_resp.data or []) if r.get("source_url")}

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

        print("[Backfill] Fetching live BikeWale URLs across brand pages...")
        live_urls = fetch_all_bike_urls(page)
        print(f"[Backfill] Discovered {len(live_urls)} total live bike URL(s).")

        updated_count = 0
        for row in rows_to_fill:
            bike_id = row["id"]
            brand = row.get("brand") or ""
            model = row.get("model") or ""
            target_url = row.get("source_url")

            if not target_url:
                target_url = find_best_url(brand, model, live_urls, used_urls)

            if not target_url:
                print(f"[SKIP] No exact/strict match for: {brand} {model} (id={bike_id})")
                continue

            try:
                parsed = parse_bike(page, target_url)
                mapped = map_to_supabase_row(parsed)

                patch = {
                    field: mapped.get(field)
                    for field in BACKFILL_FIELDS
                    if row.get(field) is None and mapped.get(field) is not None
                }

                if not patch:
                    print(f"[SKIP] Nothing new to update for: {brand} {model}")
                    continue

                supabase.table("bikes").update(patch).eq("id", bike_id).execute()
                used_urls.add(target_url)
                updated_count += 1
                print(f"[OK] Updated {brand} {model} -> {target_url}")
            except Exception as exc:
                print(f"[WARN] Failed backfill for {brand} {model} ({target_url}): {exc}")

        browser.close()

    print(f"\n[Backfill] Done! Updated {updated_count} bike(s) in `public.bikes`.")


if __name__ == "__main__":
    main()