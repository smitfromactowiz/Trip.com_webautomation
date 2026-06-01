from playwright.sync_api import sync_playwright
import json
import time


CITY_NAME  = "Ahmedabad"
CHECK_IN   = "2026-06-20"
CHECK_OUT  = "2026-07-04"
ADULTS     = 2
CHILDREN   = 0
ROOMS      = 1


def resolve_city_params(city_name, check_in, check_out, adult, children):
    resolved = {}

    def on_response(response):
        if "getHotelKeywords" not in response.url:
            return
        try:
            jsondata = response.json()

            keywords = (
                jsondata.get("data", {})
                        .get("mainKeywordList", {})
                        .get("keywords", [])
            )

            entry = next(
                (k for k in keywords
                 if k.get("keyword", {})
                      .get("keywordContentInfo", {})
                      .get("tripType") == "CT"),
                keywords[0] if keywords else None
            )

            if not entry:
                return

            kci         = entry["keyword"]["keywordContentInfo"]
            control     = entry["controlInfo"]
            filter_data = control["keywordFilterItem"]["data"]
            basic_city  = control["regionInfo"]["basicCityModel"]
            display_city = control["regionInfo"]["displayCityModel"]

            coord_list = kci.get("coordinateItemList", [])
            coord_map  = {c["coordinateType"]: c for c in coord_list}

            def coord(ctype):
                c = coord_map.get(ctype, {})
                return c.get("latitude", "-1"), c.get("longitude", "-1")

            blat,  blon  = coord("BAIDU")
            glat,  glon  = coord("GAODE")
            golat, golon = coord("GOOGLE")
            nlat,  nlon  = coord("NORMAL")

            search_coordinate = (
                f"BAIDU_{blat}_{blon}_0"
                f"|GAODE_{glat}_{glon}_0"
                f"|GOOGLE_{golat}_{golon}_0"
                f"|NORMAL_{nlat}_{nlon}_0"
            )

            lat = nlat if nlat != "-1" else golat
            lon = nlon if nlon != "-1" else golon

            resolved.update({
                "city"             : basic_city["cityId"],
                "cityName"         : display_city.get("cityName") or city_name,
                "provinceId"       : basic_city["provinceId"],
                "countryId"        : basic_city["countryId"],
                "checkIn"          : check_in,
                "checkOut"         : check_out,
                "lat"              : lat,
                "lon"              : lon,
                "districtId"       : basic_city.get("districtId", 0),
                "barCurr"          : "INR",
                "searchType"       : filter_data.get("type"),
                "searchWord"       : kci.get("keyword"),
                "searchValue"      : (
                    f"{filter_data.get('filterID')}*{filter_data.get('type')}"
                    f"*{filter_data.get('value')}*{filter_data.get('subType')}"
                ),
                "searchCoordinate" : search_coordinate,
                "crn"              : ROOMS,
                "adult"            : adult,
                "children"         : children,
                "searchBoxArg"     : "t",
                "ctm_ref"          : "ix_sb_dl",
                "travelPurpose"    : 0,
                "domestic"         : False,
            })

        except Exception as e:
            print(f"[ERROR] {e}")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome",
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--blink-settings=imagesEnabled=false",
            ],
        )
        context = browser.new_context(no_viewport=True)
        context.on("response", on_response)
        page = context.new_page()

        page.goto("https://in.trip.com/hotels/?locale=en-IN", wait_until="domcontentloaded")
        page.wait_for_timeout(2000)

        for close_sel in [
            "button[aria-label='Close']",
            "button[aria-label='close']",
            "[class*='closeBtn']",
            "[class*='close-btn']",
            "[class*='modal'] button",
            "[class*='dialog'] button",
            "[class*='popup'] button",
        ]:
            try:
                btn = page.locator(close_sel).first
                if btn.is_visible(timeout=500):
                    btn.click()
                    page.wait_for_timeout(500)
                    break
            except Exception:
                pass

        search_input = page.locator("#destinationInput")
        search_input.click()
        page.wait_for_timeout(500)
        search_input.fill("")
        search_input.type(city_name, delay=120)

        for _ in range(30):
            if resolved:
                break
            time.sleep(0.5)

        if not resolved:
            search_input.press("Enter")
            for _ in range(20):
                if resolved:
                    break
                time.sleep(0.5)

        browser.close()

    if not resolved:
        raise RuntimeError(f"could not resolve city '{city_name}'")

    return resolved


def extract_bedroom_data(raw):
    payload = raw.get("data", raw)

    physic_map = payload.get("physicRoomMap", {})
    sale_map   = payload.get("saleRoomMap",   {})

    physical_rooms = {}
    for pid, pr in physic_map.items():
        pics       = [p.get("url", "") for p in pr.get("pictureInfo", []) if p.get("url")]
        facilities = [f.get("title", "") for f in pr.get("physicalFacilityList", []) if f.get("title")]
        physical_rooms[str(pid)] = {
            "physical_room_id" : pr.get("id"),
            "name"             : pr.get("name"),
            "bed_type"         : pr.get("bedInfo", {}).get("title"),
            "area"             : pr.get("areaInfo", {}).get("title") if pr.get("areaInfo") else None,
            "view"             : pr.get("windowInfo", {}).get("title"),
            "smoking_policy"   : pr.get("smokeInfo",  {}).get("title"),
            "wifi"             : pr.get("wifiInfo",   {}).get("title"),
            "facilities"       : [f for f in facilities if f],
            "images"           : pics,
        }

    rates = []
    for rate_key, sr in sale_map.items():
        pid     = str(sr.get("physicalRoomId", ""))
        meal    = sr.get("mealInfo",          {})
        cancel  = sr.get("cancelInfo",        {})
        booking = sr.get("bookingStatusInfo", {})
        payment = sr.get("paymentInfo",       {})
        confirm = sr.get("confirmInfo",       {})
        guests  = sr.get("guestCountInfo",    {})
        title   = sr.get("titleInfo",         {})
        rates.append({
            "rate_key"            : rate_key,
            "room_code"           : sr.get("roomCode"),
            "physical_room_id"    : pid,
            "physical_room_name"  : physical_rooms.get(pid, {}).get("name"),
            "price_INR"           : payment.get("guranteeAmount"),
            "payment_method"      : payment.get("paymentTitleNew") or payment.get("subTitle"),
            "meal_included"       : bool(meal),
            "meal_description"    : meal.get("title") if meal else "Room only",
            "guest_count"         : guests.get("guestCount"),
            "child_count"         : guests.get("childCount", 0),
            "cancellation_policy" : cancel.get("simpleDesc") or cancel.get("title"),
            "free_cancellation"   : cancel.get("type") == 3,
            "confirmation_type"   : confirm.get("title"),
            "available"           : booking.get("isBooking", False),
            "rooms_remaining"     : booking.get("remainRoomQuantity"),
            "sold_out"            : booking.get("isFullRoom", False),
            "offer_label"         : title.get("title"),
        })

    rates.sort(key=lambda r: r["price_INR"] or float("inf"))

    for pr in physical_rooms.values():
        pid = str(pr["physical_room_id"])
        pr["rates"] = [r for r in rates if r["physical_room_id"] == pid]
        if pr["rates"]:
            pr["cheapest_price_INR"] = pr["rates"][0]["price_INR"]
            pr["cheapest_offer"]     = pr["rates"][0]["offer_label"]
        else:
            pr["cheapest_price_INR"] = None
            pr["cheapest_offer"]     = None

    sorted_rooms = sorted(
        physical_rooms.values(),
        key=lambda r: physic_map.get(str(r["physical_room_id"]), {}).get("physicRank", 99),
    )

    search = payload.get("searchBoxInfo", {})
    meta = {
        "check_in"             : search.get("checkIn"),
        "check_out"            : search.get("checkOut"),
        "adults"               : search.get("adult"),
        "rooms_queried"        : search.get("roomQuantity"),
        "total_rooms_available": payload.get("roomCount"),
    }

    return {"search_details": meta, "rooms": sorted_rooms, "total_rates": len(rates)}

def scrape_hotel_rooms(params):
    captured = {}

    def parser(response):
        if "getHotelRoomListOversea" not in response.url:
            return

        print(f"\n-- API FOUND --")
        print(f"URL    : {response.url}")
        print(f"STATUS : {response.status}")

        try:
            raw = response.json()

            with open("bedroom.json", "w", encoding="utf-8") as f:
                json.dump(raw, f, indent=4)
            print("Raw JSON saved -> bedroom.json")

            clean = extract_bedroom_data(raw)

            with open("hotel_rooms_clean.json", "w", encoding="utf-8") as f:
                json.dump(clean, f, indent=4, ensure_ascii=False)
            print("Clean JSON saved -> hotel_rooms_clean.json")

            captured.update(clean)

        except Exception as e:
            print(f"[ERROR] JSON parse failed: {e}")
            try:
                print(response.text())
            except:
                pass

    hotel_list_url = (
        f"https://in.trip.com/hotels/list"
        f"?locale=en-IN"
        f"&lat={params['lat']}&lon={params['lon']}&coordType=GOOGLE"
        f"&optionName={params['cityName']}"
        f"&cityId={params['city']}"
        f"&checkIn={params['checkIn']}"
        f"&checkOut={params['checkOut']}"
        f"&adult={params['adult']}"
        f"&crn={params['crn']}"
        f"&optionid={params['city']}"
        f"&optiontype=IntlCity"
        f"&countryId={params['countryId']}"
    )

    print("\nHOTEL LIST URL:\n", hotel_list_url)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome",
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--blink-settings=imagesEnabled=false",
            ],
        )
        context = browser.new_context(no_viewport=True)
        context.on("response", parser)
        page = context.new_page()
        page.goto(hotel_list_url)

        page.locator("a.hotelName").first.click()

        print("\nHotel listing loaded - waiting for API...\n")

        for _ in range(30):
            if captured:
                break
            time.sleep(0.5)

        if not captured:
            print("API not captured yet - keeping browser open.")
            page.wait_for_timeout(8000)

        browser.close()

    print("\nDone. Output -> hotel_rooms_clean.json")


city_params = resolve_city_params(CITY_NAME, CHECK_IN, CHECK_OUT, ADULTS, CHILDREN)
scrape_hotel_rooms(city_params)