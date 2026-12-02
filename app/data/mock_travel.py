"""Deterministic mock travel inventory.

The demo intentionally uses mock flights, hotels and climatology so that it is
reproducible, free, and needs no third-party API keys. Prices are derived from a
stable hash of the query, so the same search always returns the same offers (which
keeps the evaluation suite stable).
"""

from __future__ import annotations

import datetime as dt
import hashlib

CITIES: dict[str, dict] = {
    "LIS": {
        "name": "Lisbon",
        "country": "Portugal",
        "highlights": ["Alfama", "Belém", "Sintra day trip", "pastéis de nata"],
        "neighborhoods": ["Baixa", "Chiado", "Alfama", "Príncipe Real"],
        # Monthly climatology: (high_c, low_c, precip_pct, condition)
        "climate": [
            (15, 8, 45, "showers"),
            (16, 9, 40, "showers"),
            (19, 10, 35, "partly cloudy"),
            (20, 12, 30, "partly cloudy"),
            (23, 14, 20, "sunny"),
            (27, 17, 5, "sunny"),
            (28, 18, 2, "sunny"),
            (29, 18, 2, "sunny"),
            (27, 17, 10, "sunny"),
            (22, 15, 30, "partly cloudy"),
            (18, 11, 45, "showers"),
            (15, 9, 50, "showers"),
        ],
        "lon": -9.14,
    },
    "BCN": {
        "name": "Barcelona",
        "country": "Spain",
        "highlights": ["Sagrada Família", "Gothic Quarter", "Park Güell", "tapas"],
        "neighborhoods": ["Eixample", "Gràcia", "El Born", "Barceloneta"],
        "climate": [
            (14, 5, 25, "sunny"),
            (15, 6, 25, "sunny"),
            (17, 8, 30, "partly cloudy"),
            (19, 10, 35, "partly cloudy"),
            (22, 14, 35, "sunny"),
            (26, 18, 20, "sunny"),
            (29, 21, 10, "sunny"),
            (29, 21, 20, "sunny"),
            (26, 18, 35, "partly cloudy"),
            (22, 14, 40, "showers"),
            (17, 9, 35, "partly cloudy"),
            (14, 6, 30, "sunny"),
        ],
        "lon": 2.17,
    },
    "PAR": {
        "name": "Paris",
        "country": "France",
        "highlights": ["Louvre", "Le Marais", "Montmartre", "Seine cruise"],
        "neighborhoods": ["Le Marais", "Saint-Germain", "Montmartre", "Latin Quarter"],
        "climate": [
            (7, 3, 50, "overcast"),
            (8, 3, 45, "overcast"),
            (12, 5, 45, "showers"),
            (16, 7, 45, "partly cloudy"),
            (20, 11, 50, "partly cloudy"),
            (23, 14, 40, "sunny"),
            (25, 16, 35, "sunny"),
            (25, 16, 35, "sunny"),
            (21, 13, 40, "partly cloudy"),
            (16, 10, 50, "showers"),
            (11, 6, 55, "overcast"),
            (8, 4, 55, "overcast"),
        ],
        "lon": 2.35,
    },
    "ROM": {
        "name": "Rome",
        "country": "Italy",
        "highlights": ["Colosseum", "Vatican Museums", "Trastevere", "gelato"],
        "neighborhoods": ["Centro Storico", "Trastevere", "Monti", "Prati"],
        "climate": [
            (12, 3, 40, "partly cloudy"),
            (14, 4, 40, "partly cloudy"),
            (16, 6, 35, "partly cloudy"),
            (19, 9, 40, "partly cloudy"),
            (24, 13, 30, "sunny"),
            (28, 17, 15, "sunny"),
            (31, 20, 5, "sunny"),
            (31, 20, 10, "sunny"),
            (27, 17, 25, "sunny"),
            (22, 13, 45, "showers"),
            (16, 8, 55, "showers"),
            (13, 4, 45, "partly cloudy"),
        ],
        "lon": 12.50,
    },
    "LON": {
        "name": "London",
        "country": "United Kingdom",
        "highlights": [
            "British Museum",
            "South Bank",
            "Borough Market",
            "West End shows",
        ],
        "neighborhoods": ["Covent Garden", "Shoreditch", "Kensington", "South Bank"],
        "climate": [
            (8, 3, 55, "overcast"),
            (9, 3, 45, "overcast"),
            (12, 4, 45, "showers"),
            (15, 6, 45, "partly cloudy"),
            (18, 9, 45, "partly cloudy"),
            (21, 12, 40, "partly cloudy"),
            (24, 14, 40, "sunny"),
            (23, 14, 45, "partly cloudy"),
            (20, 12, 45, "partly cloudy"),
            (16, 9, 55, "showers"),
            (11, 6, 55, "showers"),
            (8, 3, 55, "overcast"),
        ],
        "lon": -0.13,
    },
    "TYO": {
        "name": "Tokyo",
        "country": "Japan",
        "highlights": ["Shibuya", "Asakusa", "teamLab", "Tsukiji outer market"],
        "neighborhoods": ["Shinjuku", "Shibuya", "Ginza", "Asakusa"],
        "climate": [
            (10, 1, 20, "sunny"),
            (10, 2, 30, "sunny"),
            (14, 5, 40, "partly cloudy"),
            (19, 10, 45, "partly cloudy"),
            (23, 15, 45, "partly cloudy"),
            (26, 19, 60, "rain"),
            (30, 23, 55, "humid"),
            (31, 24, 45, "humid"),
            (27, 21, 60, "rain"),
            (22, 15, 50, "partly cloudy"),
            (17, 9, 35, "sunny"),
            (12, 4, 20, "sunny"),
        ],
        "lon": 139.69,
    },
    "NYC": {
        "name": "New York",
        "country": "United States",
        "highlights": ["Central Park", "MoMA", "Brooklyn Bridge", "Broadway"],
        "neighborhoods": ["Midtown", "SoHo", "Upper West Side", "Williamsburg"],
        "climate": [
            (4, -3, 35, "cold"),
            (6, -2, 35, "cold"),
            (10, 2, 40, "partly cloudy"),
            (17, 8, 40, "partly cloudy"),
            (22, 13, 40, "sunny"),
            (27, 18, 40, "sunny"),
            (29, 21, 40, "humid"),
            (28, 21, 40, "humid"),
            (25, 17, 35, "sunny"),
            (18, 11, 35, "partly cloudy"),
            (12, 6, 35, "overcast"),
            (6, 0, 40, "cold"),
        ],
        "lon": -74.0,
    },
    "MEX": {
        "name": "Mexico City",
        "country": "Mexico",
        "highlights": [
            "Roma Norte",
            "Teotihuacán",
            "Frida Kahlo Museum",
            "street tacos",
        ],
        "neighborhoods": ["Roma Norte", "Condesa", "Polanco", "Centro Histórico"],
        "climate": [
            (22, 6, 5, "sunny"),
            (24, 7, 5, "sunny"),
            (26, 9, 10, "sunny"),
            (27, 11, 20, "sunny"),
            (27, 12, 40, "afternoon storms"),
            (25, 13, 70, "afternoon storms"),
            (23, 12, 80, "afternoon storms"),
            (24, 12, 80, "afternoon storms"),
            (23, 12, 75, "afternoon storms"),
            (23, 10, 40, "partly cloudy"),
            (22, 8, 10, "sunny"),
            (21, 6, 5, "sunny"),
        ],
        "lon": -99.13,
    },
}

# Origin airports we can fly from (besides the destination cities above).
ORIGIN_AIRPORTS: dict[str, float] = {
    "SFO": -122.4,
    "LAX": -118.4,
    "SEA": -122.3,
    "ORD": -87.9,
    "BOS": -71.0,
    "JFK": -73.8,
    "NYC": -74.0,
    "MIA": -80.3,
    "YYZ": -79.6,
    "LHR": -0.45,
    "LON": -0.13,
    "CDG": 2.55,
    "PAR": 2.35,
    "MAD": -3.7,
    "LIS": -9.14,
    "BCN": 2.17,
    "ROM": 12.5,
    "TYO": 139.69,
    "MEX": -99.13,
}

AIRLINES = [
    "Skyward Air",
    "Atlantic Connect",
    "Aurora Airways",
    "Meridian Jet",
    "Coastline",
]

HOTEL_BRANDS = ["Casa", "Hotel", "The", "Residence", "Maison"]
HOTEL_SUFFIXES = ["Boutique", "Grand", "Lofts", "Suites", "Garden", "Palace"]
AMENITIES = [
    "free wifi",
    "breakfast included",
    "rooftop bar",
    "gym",
    "pool",
    "airport shuttle",
    "kitchenette",
    "spa",
    "24h front desk",
]


def _seed(*parts: object) -> int:
    """Stable integer derived from the query parts (same query -> same offers)."""
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return int(digest[:12], 16)


def city_exists(code: str) -> bool:
    return code in CITIES


def airport_exists(code: str) -> bool:
    return code in ORIGIN_AIRPORTS or code in CITIES


def _distance_factor(origin: str, destination: str) -> float:
    lon_a = ORIGIN_AIRPORTS.get(origin, CITIES.get(origin, {}).get("lon", 0.0))
    lon_b = ORIGIN_AIRPORTS.get(
        destination, CITIES.get(destination, {}).get("lon", 0.0)
    )
    delta = abs(lon_a - lon_b)
    delta = min(delta, 360 - delta)
    return 0.6 + delta / 60.0


def generate_flights(
    origin: str,
    destination: str,
    depart: dt.date,
    ret: dt.date,
    adults: int,
    cabin: str,
) -> list[dict]:
    seed = _seed(origin, destination, depart, ret, cabin)
    cabin_mult = {"economy": 1.0, "premium_economy": 1.7, "business": 3.6}[cabin]
    base = 180 * _distance_factor(origin, destination) * cabin_mult
    offers = []
    for i in range(4):
        s = (seed >> (i * 8)) & 0xFF
        stops = s % 3 if i else 0
        price = round(
            (base * (0.85 + (s % 40) / 100) + (0 if stops else 90)) * adults, 2
        )
        airline = AIRLINES[(s + i) % len(AIRLINES)]
        prefix = "".join(w[0] for w in airline.split())[:2].upper()
        out_hour, ret_hour = 6 + s % 14, 7 + (s // 3) % 13
        offers.append(
            {
                "offer_id": f"FL-{origin}{destination}-{depart:%m%d}-{i + 1}",
                "airline": airline,
                "flight_numbers": [f"{prefix}{100 + s}", f"{prefix}{400 + s}"],
                "outbound_departure": f"{depart.isoformat()}T{out_hour:02d}:{(s * 7) % 60:02d}",
                "return_departure": f"{ret.isoformat()}T{ret_hour:02d}:{(s * 11) % 60:02d}",
                "stops": stops,
                "cabin_class": cabin,
                "total_price_usd": price,
                "refundable": s % 2 == 0,
            }
        )
    return sorted(offers, key=lambda o: o["total_price_usd"])


def generate_hotels(
    city: str, check_in: dt.date, check_out: dt.date, guests: int
) -> list[dict]:
    info = CITIES[city]
    nights = (check_out - check_in).days
    seed = _seed(city, check_in, check_out)
    offers = []
    for i in range(5):
        s = (seed >> (i * 7)) & 0x7F
        stars = [3.0, 3.5, 4.0, 4.5, 5.0][(s + i) % 5]
        rate = round((60 + stars * 38 + s % 45) * (1 + 0.15 * (guests - 1)), 2)
        amen = [AMENITIES[(s + k * 3) % len(AMENITIES)] for k in range(3)]
        offers.append(
            {
                "offer_id": f"HT-{city}-{check_in:%m%d}-{i + 1}",
                "name": f"{HOTEL_BRANDS[s % 5]} {info['neighborhoods'][i % 4]} {HOTEL_SUFFIXES[s % 6]}",
                "neighborhood": info["neighborhoods"][i % 4],
                "star_rating": stars,
                "nightly_rate_usd": rate,
                "total_price_usd": round(rate * nights, 2),
                "amenities": sorted(set(amen)),
                "free_cancellation": s % 3 != 0,
            }
        )
    return sorted(offers, key=lambda o: o["nightly_rate_usd"])


def climatology(city: str, date: dt.date) -> dict:
    high, low, precip, cond = CITIES[city]["climate"][date.month - 1]
    jitter = (_seed(city, date) % 5) - 2
    return {
        "condition": cond,
        "high_c": float(high + jitter),
        "low_c": float(low + jitter),
        "precipitation_chance_pct": int(precip),
    }
