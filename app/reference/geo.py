"""Static geography for CargoMind: seaports, a coarse maritime lane network,
chokepoints, cities and countries.

Coordinates are approximate (good to a few km) and are meant for routing,
distance and map drawing, not navigation.
"""
from __future__ import annotations

# --------------------------------------------------------------------------
# Countries: ISO2 -> (name, continent/landmass, trade region)
# landmass is used to decide whether road/rail are physically possible.
# region is used for freight-rate lanes.
# --------------------------------------------------------------------------
COUNTRIES: dict[str, tuple[str, str, str]] = {
    # East Asia
    "CN": ("China", "EURASIA", "ASIA"), "HK": ("Hong Kong", "EURASIA", "ASIA"),
    "TW": ("Taiwan", "TAIWAN", "ASIA"), "KR": ("South Korea", "EURASIA", "ASIA"),
    "JP": ("Japan", "JAPAN", "ASIA"),
    # South-East Asia
    "VN": ("Vietnam", "EURASIA", "ASIA"), "TH": ("Thailand", "EURASIA", "ASIA"),
    "MY": ("Malaysia", "EURASIA", "ASIA"), "SG": ("Singapore", "EURASIA", "ASIA"),
    "ID": ("Indonesia", "INDONESIA", "ASIA"), "PH": ("Philippines", "PHILIPPINES", "ASIA"),
    "KH": ("Cambodia", "EURASIA", "ASIA"), "MM": ("Myanmar", "EURASIA", "ASIA"),
    # South Asia
    "IN": ("India", "EURASIA", "SASIA"), "BD": ("Bangladesh", "EURASIA", "SASIA"),
    "LK": ("Sri Lanka", "SRILANKA", "SASIA"), "PK": ("Pakistan", "EURASIA", "SASIA"),
    # Middle East
    "AE": ("United Arab Emirates", "EURASIA", "ME"), "SA": ("Saudi Arabia", "EURASIA", "ME"),
    "OM": ("Oman", "EURASIA", "ME"), "QA": ("Qatar", "EURASIA", "ME"),
    "KW": ("Kuwait", "EURASIA", "ME"), "JO": ("Jordan", "EURASIA", "ME"),
    "IL": ("Israel", "EURASIA", "ME"), "TR": ("Turkey", "EURASIA", "MED"),
    "EG": ("Egypt", "AFRICA", "MED"),
    # Europe
    "NL": ("Netherlands", "EURASIA", "EUR"), "BE": ("Belgium", "EURASIA", "EUR"),
    "DE": ("Germany", "EURASIA", "EUR"), "FR": ("France", "EURASIA", "EUR"),
    "GB": ("United Kingdom", "BRITAIN", "EUR"), "IE": ("Ireland", "IRELAND", "EUR"),
    "ES": ("Spain", "EURASIA", "MED"), "PT": ("Portugal", "EURASIA", "MED"),
    "IT": ("Italy", "EURASIA", "MED"), "GR": ("Greece", "EURASIA", "MED"),
    "PL": ("Poland", "EURASIA", "EUR"), "SE": ("Sweden", "EURASIA", "EUR"),
    "DK": ("Denmark", "EURASIA", "EUR"), "NO": ("Norway", "EURASIA", "EUR"),
    "FI": ("Finland", "EURASIA", "EUR"), "AT": ("Austria", "EURASIA", "EUR"),
    "CH": ("Switzerland", "EURASIA", "EUR"), "CZ": ("Czechia", "EURASIA", "EUR"),
    "HU": ("Hungary", "EURASIA", "EUR"), "RO": ("Romania", "EURASIA", "EUR"),
    "MA": ("Morocco", "AFRICA", "MED"),
    # Africa
    "NG": ("Nigeria", "AFRICA", "WAF"), "GH": ("Ghana", "AFRICA", "WAF"),
    "CI": ("Cote d'Ivoire", "AFRICA", "WAF"), "SN": ("Senegal", "AFRICA", "WAF"),
    "TG": ("Togo", "AFRICA", "WAF"), "BJ": ("Benin", "AFRICA", "WAF"),
    "CM": ("Cameroon", "AFRICA", "WAF"), "KE": ("Kenya", "AFRICA", "EAF"),
    "TZ": ("Tanzania", "AFRICA", "EAF"), "DJ": ("Djibouti", "AFRICA", "EAF"),
    "ET": ("Ethiopia", "AFRICA", "EAF"), "UG": ("Uganda", "AFRICA", "EAF"),
    "ZA": ("South Africa", "AFRICA", "SAF"),
    # Americas
    "US": ("United States", "AMERICAS_N", "NA"), "CA": ("Canada", "AMERICAS_N", "NA"),
    "MX": ("Mexico", "AMERICAS_N", "NA"), "PA": ("Panama", "AMERICAS_N", "LATAM"),
    "CO": ("Colombia", "AMERICAS_S", "LATAM"), "JM": ("Jamaica", "JAMAICA", "LATAM"),
    "DO": ("Dominican Republic", "HISPANIOLA", "LATAM"), "BR": ("Brazil", "AMERICAS_S", "LATAM"),
    "AR": ("Argentina", "AMERICAS_S", "LATAM"), "UY": ("Uruguay", "AMERICAS_S", "LATAM"),
    "PE": ("Peru", "AMERICAS_S", "LATAM"), "CL": ("Chile", "AMERICAS_S", "LATAM"),
    "EC": ("Ecuador", "AMERICAS_S", "LATAM"),
    # Oceania
    "AU": ("Australia", "AUSTRALIA", "OCE"), "NZ": ("New Zealand", "NZ", "OCE"),
}

COUNTRY_ALIASES = {
    "usa": "US", "u.s.": "US", "u.s.a.": "US", "united states of america": "US", "america": "US",
    "uk": "GB", "u.k.": "GB", "england": "GB", "britain": "GB", "great britain": "GB", "scotland": "GB",
    "holland": "NL", "the netherlands": "NL", "uae": "AE", "emirates": "AE", "dubai": "AE",
    "korea": "KR", "south korea": "KR", "viet nam": "VN", "ivory coast": "CI",
    "türkiye": "TR", "turkiye": "TR", "czech republic": "CZ", "prc": "CN", "mainland china": "CN",
}


def country_code(text: str | None) -> str | None:
    """Best-effort ISO2 lookup from a country name, alias or code."""
    if not text:
        return None
    t = text.strip().lower().strip(".")
    if t in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[t]
    if len(t) == 2 and t.upper() in COUNTRIES:
        return t.upper()
    for code, (name, _, _) in COUNTRIES.items():
        if name.lower() == t:
            return code
    return None


# --------------------------------------------------------------------------
# Maritime lane network. Hubs are points at sea; edges may carry extra
# waypoints (to keep lines off land) and a chokepoint tag.
# --------------------------------------------------------------------------
HUBS: dict[str, tuple[float, float]] = {
    "NPAC_W": (37.0, 146.0), "NPAC_MID": (47.0, 180.0), "NPAC_E": (42.0, -140.0),
    "USWC": (33.4, -119.0), "USWC_N": (48.4, -125.3), "MEX_W": (18.0, -105.5),
    "PANAMA_P": (8.3, -79.4), "PANAMA_A": (9.6, -79.9), "CAR": (15.0, -76.0),
    "GOM": (25.5, -89.0), "FLA": (24.2, -81.0), "USEC_S": (31.5, -79.3), "USEC_N": (39.6, -72.0),
    "NATL": (44.0, -40.0), "NEU_APP": (48.8, -7.0), "CHANNEL": (50.3, -0.5), "NSEA": (53.6, 3.5),
    "BISCAY": (44.0, -10.5), "GIB": (35.95, -5.8), "WMED": (38.5, 5.0), "EMED": (34.0, 26.0),
    "SUEZ_N": (31.4, 32.35), "SUEZ_S": (29.7, 32.55), "REDSEA": (20.0, 38.6), "BAB": (12.6, 43.4),
    "GOA": (12.2, 48.0), "ARAB": (14.0, 62.0), "OMAN": (23.5, 59.5), "HORMUZ": (26.4, 56.5),
    "GULF": (26.6, 52.5), "INDIA_W": (17.0, 71.0), "LKA": (5.6, 80.4), "BOB": (14.0, 86.0),
    "MALACCA_W": (5.8, 96.5), "SGP": (1.15, 104.0), "SCS": (12.0, 112.0), "SCS_N": (21.2, 116.0),
    "TWN": (24.3, 119.6), "TWN_E": (24.0, 123.3), "ECS": (30.0, 124.0), "YELLOW": (36.0, 123.0), "KOREA": (34.3, 129.2),
    "JPN_S": (33.0, 137.0), "PHIL_E": (16.0, 128.0), "PNG_E": (-4.0, 153.5), "CORAL": (-18.0, 156.0),
    "AUS_E": (-34.2, 152.0), "BASS": (-39.3, 147.5), "JAVA": (-5.3, 110.0), "LOMBOK": (-9.0, 115.8),
    "AUS_NW": (-20.0, 112.0), "AUS_SW": (-32.5, 114.8), "CGH": (-35.6, 19.0), "SAF_E": (-30.5, 32.0),
    "MOZ": (-20.0, 40.5), "EAF": (-5.0, 41.5), "WAF_S": (-10.0, 8.0), "GOG": (3.0, 4.0),
    "WAF_N": (14.5, -18.5), "CANARY": (28.5, -15.0), "SATL_BR": (-24.5, -44.0), "BR_NE": (-6.0, -34.0),
    "SAM_W": (-12.2, -78.5), "CHILE": (-33.3, -72.5),
}

# chokepoints shown on the map and fed to the geopolitical agent
CHOKEPOINTS: dict[str, dict] = {
    "suez": {"name": "Suez Canal", "lat": 30.5, "lon": 32.35},
    "bab_el_mandeb": {"name": "Bab-el-Mandeb / Red Sea", "lat": 12.6, "lon": 43.4},
    "hormuz": {"name": "Strait of Hormuz", "lat": 26.5, "lon": 56.4},
    "malacca": {"name": "Strait of Malacca", "lat": 3.0, "lon": 100.5},
    "panama": {"name": "Panama Canal", "lat": 9.1, "lon": -79.7},
    "gibraltar": {"name": "Strait of Gibraltar", "lat": 35.95, "lon": -5.6},
    "taiwan": {"name": "Taiwan Strait", "lat": 24.3, "lon": 119.6},
    "dover": {"name": "Dover Strait", "lat": 51.0, "lon": 1.5},
    "cape": {"name": "Cape of Good Hope", "lat": -35.6, "lon": 19.0},
    "bosphorus": {"name": "Turkish Straits", "lat": 40.6, "lon": 26.6},
    "danish": {"name": "Danish Straits", "lat": 55.6, "lon": 12.7},
}

# (a, b, waypoints, chokepoint)
EDGES: list[tuple[str, str, list[tuple[float, float]], str | None]] = [
    ("NPAC_W", "NPAC_MID", [], None), ("NPAC_MID", "NPAC_E", [], None),
    ("NPAC_E", "USWC", [], None), ("NPAC_E", "USWC_N", [], None), ("USWC", "USWC_N", [(40.0, -125.5)], None),
    ("USWC", "MEX_W", [(24.0, -113.0)], None), ("MEX_W", "PANAMA_P", [(12.0, -92.0), (7.0, -81.0)], None),
    ("PANAMA_P", "PANAMA_A", [], "panama"), ("PANAMA_P", "SAM_W", [(0.0, -82.0)], None),
    ("SAM_W", "CHILE", [(-22.0, -72.5)], None),
    ("PANAMA_A", "CAR", [(12.0, -78.0)], None), ("CAR", "GOM", [(20.5, -85.8)], None),
    ("GOM", "FLA", [(24.0, -84.0)], None), ("FLA", "USEC_S", [(27.5, -79.6)], None),
    ("CAR", "USEC_S", [(20.2, -73.7), (25.0, -74.0)], None), ("USEC_S", "USEC_N", [(35.0, -74.8)], None),
    ("USEC_N", "NATL", [], None), ("NATL", "NEU_APP", [], None), ("NEU_APP", "CHANNEL", [], "dover"),
    ("CHANNEL", "NSEA", [(51.0, 1.6)], "dover"), ("NEU_APP", "BISCAY", [], None), ("BISCAY", "GIB", [(37.0, -9.6)], None),
    ("GIB", "WMED", [], "gibraltar"), ("WMED", "EMED", [(37.2, 11.5), (36.0, 15.5)], None),
    ("EMED", "SUEZ_N", [], None), ("SUEZ_N", "SUEZ_S", [], "suez"), ("SUEZ_S", "REDSEA", [(27.5, 33.9)], None),
    ("REDSEA", "BAB", [(15.0, 41.8)], "bab_el_mandeb"), ("BAB", "GOA", [], "bab_el_mandeb"),
    ("GOA", "ARAB", [], None), ("ARAB", "OMAN", [], None), ("OMAN", "HORMUZ", [], "hormuz"),
    ("HORMUZ", "GULF", [], "hormuz"), ("ARAB", "INDIA_W", [], None), ("ARAB", "LKA", [(8.0, 70.0)], None),
    ("INDIA_W", "LKA", [(8.0, 76.0)], None), ("LKA", "BOB", [], None), ("LKA", "MALACCA_W", [], None),
    ("BOB", "MALACCA_W", [], None), ("MALACCA_W", "SGP", [(3.0, 100.5)], "malacca"),
    ("SGP", "SCS", [(4.0, 106.0)], None), ("SCS", "SCS_N", [], None), ("SCS_N", "TWN", [], "taiwan"),
    ("TWN", "ECS", [], "taiwan"), ("ECS", "YELLOW", [], None), ("ECS", "KOREA", [], None),
    ("KOREA", "JPN_S", [], None), ("JPN_S", "NPAC_W", [], None), ("ECS", "NPAC_W", [(30.0, 131.5)], None),
    ("SCS_N", "PHIL_E", [(20.8, 121.0)], None), ("ECS", "TWN_E", [], None),
    ("TWN_E", "SCS_N", [(20.8, 121.0)], None), ("TWN_E", "PHIL_E", [], None), ("PHIL_E", "NPAC_W", [], None),
    ("PHIL_E", "PNG_E", [(5.0, 140.0)], None), ("PNG_E", "CORAL", [], None), ("CORAL", "AUS_E", [(-28.0, 154.5)], None),
    ("AUS_E", "BASS", [], None), ("SGP", "JAVA", [], None), ("JAVA", "LOMBOK", [(-7.5, 115.0)], None),
    ("LOMBOK", "AUS_NW", [], None), ("AUS_NW", "AUS_SW", [], None),
    ("GIB", "CANARY", [], None), ("BISCAY", "CANARY", [(38.0, -14.0)], None), ("CANARY", "WAF_N", [], None),
    ("WAF_N", "GOG", [(8.0, -15.5), (4.0, -9.0), (3.5, -2.0)], None), ("GOG", "WAF_S", [], None),
    ("WAF_S", "CGH", [(-25.0, 10.0)], None), ("CGH", "SAF_E", [(-36.0, 25.0)], "cape"),
    ("SAF_E", "MOZ", [], None), ("MOZ", "EAF", [(-12.0, 44.0)], None), ("EAF", "GOA", [(2.0, 50.0), (10.0, 53.0)], None),
    ("EAF", "LKA", [(0.0, 62.0)], None), ("LKA", "CGH", [(-10.0, 72.0), (-30.0, 45.0), (-37.0, 27.0)], "cape"),
    ("CGH", "SATL_BR", [(-30.0, -10.0)], None), ("SATL_BR", "BR_NE", [(-15.0, -37.0)], None),
    ("BR_NE", "CAR", [(8.0, -50.0), (12.5, -62.0)], None), ("BR_NE", "WAF_N", [(2.0, -28.0)], None),
    ("NATL", "GIB", [(38.0, -25.0)], None), ("CANARY", "NATL", [(35.0, -30.0)], None),
]

# --------------------------------------------------------------------------
# Seaports: code -> dict(name, country, lat, lon, hub, via)
# --------------------------------------------------------------------------
_P = [
    # code,   name,                     cc,   lat,     lon,      hub,        via
    ("CNSHA", "Shanghai (Yangshan)", "CN", 30.62, 122.06, "ECS", []),
    ("CNNGB", "Ningbo-Zhoushan", "CN", 29.93, 121.85, "ECS", []),
    ("CNYTN", "Shenzhen (Yantian)", "CN", 22.57, 114.27, "SCS_N", []),
    ("CNNSA", "Guangzhou (Nansha)", "CN", 22.75, 113.62, "SCS_N", [(22.0, 113.9)]),
    ("HKHKG", "Hong Kong", "HK", 22.30, 114.17, "SCS_N", []),
    ("CNXMN", "Xiamen", "CN", 24.45, 118.07, "TWN", []),
    ("CNTAO", "Qingdao", "CN", 36.07, 120.30, "YELLOW", []),
    ("CNTXG", "Tianjin", "CN", 38.97, 117.80, "YELLOW", [(38.5, 120.0)]),
    ("CNDLC", "Dalian", "CN", 38.93, 121.65, "YELLOW", []),
    ("KRPUS", "Busan", "KR", 35.10, 129.04, "KOREA", []),
    ("JPTYO", "Tokyo", "JP", 35.60, 139.80, "JPN_S", [(34.9, 139.8)]),
    ("JPYOK", "Yokohama", "JP", 35.45, 139.65, "JPN_S", [(34.9, 139.8)]),
    ("JPUKB", "Kobe", "JP", 34.67, 135.20, "JPN_S", [(33.9, 135.0)]),
    ("TWKHH", "Kaohsiung", "TW", 22.60, 120.28, "SCS_N", []),
    ("SGSIN", "Singapore", "SG", 1.26, 103.84, "SGP", []),
    ("MYPKG", "Port Klang", "MY", 3.00, 101.39, "MALACCA_W", [(3.0, 100.5)]),
    ("MYTPP", "Tanjung Pelepas", "MY", 1.36, 103.55, "SGP", []),
    ("VNSGN", "Ho Chi Minh City (Cat Lai)", "VN", 10.76, 106.75, "SCS", [(10.2, 107.2)]),
    ("VNHPH", "Hai Phong", "VN", 20.85, 106.70, "SCS", [(19.5, 107.5), (17.0, 109.8)]),
    ("THLCH", "Laem Chabang", "TH", 13.08, 100.88, "SCS", [(10.0, 102.0), (7.5, 105.0), (8.5, 109.0)]),
    ("IDJKT", "Jakarta (Tanjung Priok)", "ID", -6.10, 106.88, "JAVA", []),
    ("IDSUB", "Surabaya", "ID", -7.20, 112.73, "JAVA", [(-6.8, 112.8)]),
    ("PHMNL", "Manila", "PH", 14.60, 120.95, "SCS", [(14.3, 120.4)]),
    ("INNSA", "Nhava Sheva (JNPT)", "IN", 18.95, 72.95, "INDIA_W", []),
    ("INMUN", "Mundra", "IN", 22.74, 69.70, "INDIA_W", []),
    ("INMAA", "Chennai", "IN", 13.10, 80.30, "BOB", []),
    ("LKCMB", "Colombo", "LK", 6.95, 79.84, "LKA", []),
    ("BDCGP", "Chittagong", "BD", 22.30, 91.80, "BOB", [(21.0, 91.0)]),
    ("PKKHI", "Karachi", "PK", 24.80, 66.98, "ARAB", []),
    ("AEJEA", "Jebel Ali (Dubai)", "AE", 25.00, 55.06, "GULF", []),
    ("SADMM", "Dammam", "SA", 26.50, 50.20, "GULF", []),
    ("SAJED", "Jeddah", "SA", 21.48, 39.17, "REDSEA", []),
    ("OMSLL", "Salalah", "OM", 16.95, 54.00, "ARAB", []),
    ("QAHMD", "Hamad", "QA", 25.00, 51.60, "GULF", []),
    ("JOAQJ", "Aqaba", "JO", 29.50, 35.00, "REDSEA", [(27.9, 34.5)]),
    ("EGPSD", "Port Said", "EG", 31.26, 32.30, "SUEZ_N", []),
    ("ILHFA", "Haifa", "IL", 32.82, 35.00, "EMED", []),
    ("TRMER", "Mersin", "TR", 36.78, 34.60, "EMED", []),
    ("TRAMR", "Istanbul (Ambarli)", "TR", 40.97, 28.68, "EMED", [(40.6, 26.6), (39.5, 26.0)]),
    ("GRPIR", "Piraeus", "GR", 37.94, 23.63, "EMED", [(37.0, 24.0)]),
    ("ESVLC", "Valencia", "ES", 39.44, -0.32, "WMED", []),
    ("ESBCN", "Barcelona", "ES", 41.35, 2.16, "WMED", []),
    ("ESALG", "Algeciras", "ES", 36.13, -5.43, "GIB", []),
    ("ITGOA", "Genoa", "IT", 44.40, 8.92, "WMED", [(43.0, 8.5)]),
    ("ITGIT", "Gioia Tauro", "IT", 38.45, 15.90, "WMED", [(38.2, 15.6)]),
    ("FRMRS", "Marseille-Fos", "FR", 43.33, 5.33, "WMED", []),
    ("MAPTM", "Tanger Med", "MA", 35.88, -5.50, "GIB", []),
    ("MACAS", "Casablanca", "MA", 33.60, -7.60, "CANARY", []),
    ("PTSIE", "Sines", "PT", 37.95, -8.87, "BISCAY", []),
    ("NLRTM", "Rotterdam", "NL", 51.95, 4.05, "NSEA", []),
    ("BEANR", "Antwerp-Bruges", "BE", 51.27, 4.30, "NSEA", [(51.45, 3.5)]),
    ("DEHAM", "Hamburg", "DE", 53.54, 9.97, "NSEA", [(53.9, 8.5)]),
    ("DEBRV", "Bremerhaven", "DE", 53.55, 8.55, "NSEA", [(53.9, 8.2)]),
    ("GBFXT", "Felixstowe", "GB", 51.95, 1.33, "NSEA", []),
    ("GBLGP", "London Gateway", "GB", 51.50, 0.47, "NSEA", [(51.5, 1.3)]),
    ("GBSOU", "Southampton", "GB", 50.90, -1.40, "CHANNEL", [(50.6, -1.2)]),
    ("FRLEH", "Le Havre", "FR", 49.48, 0.10, "CHANNEL", []),
    ("PLGDN", "Gdansk", "PL", 54.40, 18.66, "NSEA", [(57.8, 10.6), (56.0, 12.7), (54.9, 14.5)]),
    ("SEGOT", "Gothenburg", "SE", 57.70, 11.90, "NSEA", [(57.8, 10.6)]),
    ("IEDUB", "Dublin", "IE", 53.35, -6.20, "NEU_APP", [(51.8, -6.0)]),
    ("NGAPP", "Lagos (Apapa)", "NG", 6.44, 3.38, "GOG", []),
    ("NGTIN", "Lagos (Tin Can Island)", "NG", 6.43, 3.35, "GOG", []),
    ("NGONN", "Onne", "NG", 4.70, 7.15, "GOG", []),
    ("GHTEM", "Tema", "GH", 5.63, 0.02, "GOG", []),
    ("CIABJ", "Abidjan", "CI", 5.25, -4.00, "GOG", [(4.0, -3.0)]),
    ("TGLFW", "Lome", "TG", 6.13, 1.28, "GOG", []),
    ("CMDLA", "Douala", "CM", 4.05, 9.70, "GOG", [(3.5, 8.5)]),
    ("SNDKR", "Dakar", "SN", 14.68, -17.43, "WAF_N", []),
    ("KEMBA", "Mombasa", "KE", -4.06, 39.67, "EAF", []),
    ("TZDAR", "Dar es Salaam", "TZ", -6.82, 39.30, "EAF", []),
    ("DJJIB", "Djibouti", "DJ", 11.60, 43.15, "GOA", []),
    ("ZADUR", "Durban", "ZA", -29.87, 31.03, "SAF_E", []),
    ("ZACPT", "Cape Town", "ZA", -33.90, 18.43, "CGH", []),
    ("USLAX", "Los Angeles", "US", 33.74, -118.27, "USWC", []),
    ("USLGB", "Long Beach", "US", 33.75, -118.20, "USWC", []),
    ("USOAK", "Oakland", "US", 37.80, -122.30, "USWC", [(37.7, -123.2)]),
    ("USSEA", "Seattle-Tacoma", "US", 47.60, -122.35, "USWC_N", [(48.2, -123.0), (48.45, -124.8)]),
    ("CAVAN", "Vancouver", "CA", 49.29, -123.10, "USWC_N", [(48.9, -123.3), (48.45, -124.8)]),
    ("MXZLO", "Manzanillo (MX)", "MX", 19.05, -104.30, "MEX_W", []),
    ("USNYC", "New York / New Jersey", "US", 40.67, -74.05, "USEC_N", [(40.4, -73.8)]),
    ("USSAV", "Savannah", "US", 32.08, -81.10, "USEC_S", []),
    ("USCHS", "Charleston", "US", 32.78, -79.92, "USEC_S", []),
    ("USORF", "Norfolk (Virginia)", "US", 36.90, -76.30, "USEC_N", [(36.95, -75.8)]),
    ("USBAL", "Baltimore", "US", 39.27, -76.58, "USEC_N", [(38.0, -76.2), (36.95, -75.8)]),
    ("USHOU", "Houston", "US", 29.73, -95.27, "GOM", [(29.3, -94.7)]),
    ("USMSY", "New Orleans", "US", 29.93, -90.06, "GOM", [(29.0, -89.3)]),
    ("USMIA", "Miami", "US", 25.77, -80.17, "FLA", []),
    ("CAMTR", "Montreal", "CA", 45.50, -73.55, "NATL", [(47.5, -70.0), (49.3, -65.0), (47.3, -60.5), (45.0, -57.0)]),
    ("CAHAL", "Halifax", "CA", 44.65, -63.57, "USEC_N", [(43.0, -65.5)]),
    ("PAMIT", "Colon (Manzanillo, PA)", "PA", 9.36, -79.90, "PANAMA_A", []),
    ("PABLB", "Balboa", "PA", 8.95, -79.57, "PANAMA_P", []),
    ("COCTG", "Cartagena (CO)", "CO", 10.40, -75.53, "CAR", []),
    ("JMKIN", "Kingston", "JM", 17.97, -76.80, "CAR", []),
    ("DOCAU", "Caucedo", "DO", 18.42, -69.63, "CAR", [(17.0, -70.0)]),
    ("MXVER", "Veracruz", "MX", 19.20, -96.13, "GOM", []),
    ("BRSSZ", "Santos", "BR", -23.98, -46.30, "SATL_BR", []),
    ("BRRIO", "Rio de Janeiro", "BR", -22.90, -43.17, "SATL_BR", []),
    ("ARBUE", "Buenos Aires", "AR", -34.60, -58.37, "SATL_BR", [(-35.3, -56.5), (-35.5, -53.5)]),
    ("UYMVD", "Montevideo", "UY", -34.90, -56.20, "SATL_BR", [(-35.5, -53.5)]),
    ("PECLL", "Callao", "PE", -12.05, -77.15, "SAM_W", []),
    ("CLSAI", "San Antonio (CL)", "CL", -33.60, -71.62, "CHILE", []),
    ("ECGYE", "Guayaquil", "EC", -2.27, -79.90, "SAM_W", [(-3.0, -80.8)]),
    ("AUSYD", "Sydney (Port Botany)", "AU", -33.97, 151.22, "AUS_E", []),
    ("AUMEL", "Melbourne", "AU", -37.83, 144.92, "BASS", [(-38.3, 144.6), (-38.8, 145.2)]),
    ("AUBNE", "Brisbane", "AU", -27.38, 153.17, "CORAL", [(-27.0, 154.0)]),
    ("AUFRE", "Fremantle", "AU", -32.05, 115.74, "AUS_SW", []),
    ("NZAKL", "Auckland", "NZ", -36.84, 174.77, "CORAL", [(-34.0, 175.0), (-28.0, 165.0)]),
]

PORTS: dict[str, dict] = {
    c: {"code": c, "name": n, "country": cc, "lat": la, "lon": lo, "hub": h, "via": v}
    for c, n, cc, la, lo, h, v in _P
}

# Default ocean gateway per country (first is preferred).
COUNTRY_GATEWAYS: dict[str, list[str]] = {}
for _c, _p in PORTS.items():
    COUNTRY_GATEWAYS.setdefault(_p["country"], []).append(_c)
# Landlocked / no-port countries -> nearest gateway ports
COUNTRY_GATEWAYS.update({
    "AT": ["DEHAM", "ITGOA"], "CH": ["NLRTM", "ITGOA"], "CZ": ["DEHAM"], "HU": ["DEHAM"],
    "ET": ["DJJIB"], "UG": ["KEMBA"], "BJ": ["NGAPP", "TGLFW"], "KH": ["VNSGN"], "MM": ["SGSIN"],
    "KW": ["SADMM"], "DK": ["DEHAM", "SEGOT"], "NO": ["SEGOT"], "FI": ["PLGDN"], "RO": ["TRAMR"],
})
# Preferred gateway ordering for big countries
COUNTRY_GATEWAYS["CN"] = ["CNSHA", "CNNGB", "CNYTN", "CNNSA", "CNTAO", "CNTXG", "CNXMN", "CNDLC"]
COUNTRY_GATEWAYS["US"] = ["USLAX", "USLGB", "USNYC", "USSAV", "USHOU", "USOAK", "USSEA", "USCHS", "USORF", "USMIA", "USBAL", "USMSY"]
COUNTRY_GATEWAYS["NG"] = ["NGAPP", "NGTIN", "NGONN"]
COUNTRY_GATEWAYS["GB"] = ["GBFXT", "GBSOU", "GBLGP"]

# --------------------------------------------------------------------------
# Cities: name -> (country, lat, lon, gateway port)
# --------------------------------------------------------------------------
CITIES: dict[str, tuple[str, float, float, str]] = {
    "shanghai": ("CN", 31.23, 121.47, "CNSHA"), "ningbo": ("CN", 29.87, 121.54, "CNNGB"),
    "yiwu": ("CN", 29.31, 120.08, "CNNGB"), "hangzhou": ("CN", 30.27, 120.15, "CNSHA"),
    "suzhou": ("CN", 31.30, 120.62, "CNSHA"), "nanjing": ("CN", 32.06, 118.80, "CNSHA"),
    "shenzhen": ("CN", 22.54, 114.06, "CNYTN"), "guangzhou": ("CN", 23.13, 113.26, "CNNSA"),
    "dongguan": ("CN", 23.02, 113.75, "CNYTN"), "foshan": ("CN", 23.02, 113.12, "CNNSA"),
    "xiamen": ("CN", 24.48, 118.09, "CNXMN"), "qingdao": ("CN", 36.07, 120.38, "CNTAO"),
    "tianjin": ("CN", 39.13, 117.20, "CNTXG"), "beijing": ("CN", 39.90, 116.40, "CNTXG"),
    "dalian": ("CN", 38.91, 121.60, "CNDLC"), "chongqing": ("CN", 29.56, 106.55, "CNSHA"),
    "chengdu": ("CN", 30.57, 104.07, "CNSHA"), "wuhan": ("CN", 30.59, 114.31, "CNSHA"),
    "xi'an": ("CN", 34.34, 108.94, "CNTAO"), "xian": ("CN", 34.34, 108.94, "CNTAO"),
    "hong kong": ("HK", 22.32, 114.17, "HKHKG"), "taipei": ("TW", 25.03, 121.57, "TWKHH"),
    "kaohsiung": ("TW", 22.63, 120.30, "TWKHH"), "busan": ("KR", 35.18, 129.08, "KRPUS"),
    "seoul": ("KR", 37.57, 126.98, "KRPUS"), "tokyo": ("JP", 35.68, 139.69, "JPTYO"),
    "yokohama": ("JP", 35.44, 139.64, "JPYOK"), "osaka": ("JP", 34.69, 135.50, "JPUKB"),
    "kobe": ("JP", 34.69, 135.20, "JPUKB"), "singapore": ("SG", 1.35, 103.82, "SGSIN"),
    "kuala lumpur": ("MY", 3.14, 101.69, "MYPKG"), "ho chi minh city": ("VN", 10.82, 106.63, "VNSGN"),
    "saigon": ("VN", 10.82, 106.63, "VNSGN"), "hanoi": ("VN", 21.03, 105.85, "VNHPH"),
    "hai phong": ("VN", 20.84, 106.69, "VNHPH"), "bangkok": ("TH", 13.76, 100.50, "THLCH"),
    "jakarta": ("ID", -6.21, 106.85, "IDJKT"), "surabaya": ("ID", -7.25, 112.75, "IDSUB"),
    "manila": ("PH", 14.60, 120.98, "PHMNL"), "phnom penh": ("KH", 11.56, 104.93, "VNSGN"),
    "mumbai": ("IN", 19.08, 72.88, "INNSA"), "delhi": ("IN", 28.70, 77.10, "INMUN"),
    "new delhi": ("IN", 28.61, 77.21, "INMUN"), "chennai": ("IN", 13.08, 80.27, "INMAA"),
    "bangalore": ("IN", 12.97, 77.59, "INMAA"), "bengaluru": ("IN", 12.97, 77.59, "INMAA"),
    "ahmedabad": ("IN", 23.02, 72.57, "INMUN"), "tiruppur": ("IN", 11.11, 77.34, "INMAA"),
    "kolkata": ("IN", 22.57, 88.36, "INMAA"), "dhaka": ("BD", 23.81, 90.41, "BDCGP"),
    "chittagong": ("BD", 22.36, 91.78, "BDCGP"), "colombo": ("LK", 6.93, 79.85, "LKCMB"),
    "karachi": ("PK", 24.86, 67.01, "PKKHI"), "lahore": ("PK", 31.55, 74.34, "PKKHI"),
    "dubai": ("AE", 25.20, 55.27, "AEJEA"), "abu dhabi": ("AE", 24.45, 54.38, "AEJEA"),
    "riyadh": ("SA", 24.71, 46.68, "SADMM"), "jeddah": ("SA", 21.49, 39.19, "SAJED"),
    "doha": ("QA", 25.29, 51.53, "QAHMD"), "istanbul": ("TR", 41.01, 28.98, "TRAMR"),
    "izmir": ("TR", 38.42, 27.14, "TRAMR"), "cairo": ("EG", 30.04, 31.24, "EGPSD"),
    "alexandria": ("EG", 31.20, 29.92, "EGPSD"), "tel aviv": ("IL", 32.09, 34.78, "ILHFA"),
    "rotterdam": ("NL", 51.92, 4.48, "NLRTM"), "amsterdam": ("NL", 52.37, 4.90, "NLRTM"),
    "antwerp": ("BE", 51.22, 4.40, "BEANR"), "brussels": ("BE", 50.85, 4.35, "BEANR"),
    "hamburg": ("DE", 53.55, 9.99, "DEHAM"), "berlin": ("DE", 52.52, 13.40, "DEHAM"),
    "munich": ("DE", 48.14, 11.58, "DEHAM"), "frankfurt": ("DE", 50.11, 8.68, "NLRTM"),
    "duisburg": ("DE", 51.43, 6.76, "NLRTM"), "cologne": ("DE", 50.94, 6.96, "NLRTM"),
    "paris": ("FR", 48.86, 2.35, "FRLEH"), "lyon": ("FR", 45.76, 4.84, "FRMRS"),
    "marseille": ("FR", 43.30, 5.37, "FRMRS"), "london": ("GB", 51.51, -0.13, "GBLGP"),
    "manchester": ("GB", 53.48, -2.24, "GBFXT"), "birmingham": ("GB", 52.49, -1.89, "GBFXT"),
    "felixstowe": ("GB", 51.96, 1.35, "GBFXT"), "dublin": ("IE", 53.35, -6.26, "IEDUB"),
    "madrid": ("ES", 40.42, -3.70, "ESVLC"), "barcelona": ("ES", 41.39, 2.17, "ESBCN"),
    "valencia": ("ES", 39.47, -0.38, "ESVLC"), "lisbon": ("PT", 38.72, -9.14, "PTSIE"),
    "milan": ("IT", 45.46, 9.19, "ITGOA"), "genoa": ("IT", 44.41, 8.93, "ITGOA"),
    "rome": ("IT", 41.90, 12.50, "ITGOA"), "naples": ("IT", 40.85, 14.27, "ITGIT"),
    "athens": ("GR", 37.98, 23.73, "GRPIR"), "warsaw": ("PL", 52.23, 21.01, "PLGDN"),
    "gdansk": ("PL", 54.35, 18.65, "PLGDN"), "stockholm": ("SE", 59.33, 18.07, "SEGOT"),
    "gothenburg": ("SE", 57.71, 11.97, "SEGOT"), "copenhagen": ("DK", 55.68, 12.57, "SEGOT"),
    "oslo": ("NO", 59.91, 10.75, "SEGOT"), "vienna": ("AT", 48.21, 16.37, "DEHAM"),
    "zurich": ("CH", 47.38, 8.54, "NLRTM"), "prague": ("CZ", 50.08, 14.44, "DEHAM"),
    "budapest": ("HU", 47.50, 19.04, "DEHAM"), "casablanca": ("MA", 33.57, -7.59, "MACAS"),
    "tangier": ("MA", 35.76, -5.83, "MAPTM"),
    "lagos": ("NG", 6.52, 3.38, "NGAPP"), "abuja": ("NG", 9.08, 7.40, "NGAPP"),
    "kano": ("NG", 12.00, 8.52, "NGAPP"), "port harcourt": ("NG", 4.82, 7.03, "NGONN"),
    "ibadan": ("NG", 7.38, 3.94, "NGAPP"), "accra": ("GH", 5.60, -0.19, "GHTEM"),
    "tema": ("GH", 5.67, 0.02, "GHTEM"), "abidjan": ("CI", 5.36, -4.01, "CIABJ"),
    "lome": ("TG", 6.13, 1.22, "TGLFW"), "cotonou": ("BJ", 6.37, 2.39, "NGAPP"),
    "dakar": ("SN", 14.72, -17.47, "SNDKR"), "douala": ("CM", 4.05, 9.77, "CMDLA"),
    "nairobi": ("KE", -1.29, 36.82, "KEMBA"), "mombasa": ("KE", -4.04, 39.67, "KEMBA"),
    "dar es salaam": ("TZ", -6.79, 39.21, "TZDAR"), "addis ababa": ("ET", 9.03, 38.74, "DJJIB"),
    "kampala": ("UG", 0.35, 32.58, "KEMBA"), "johannesburg": ("ZA", -26.20, 28.05, "ZADUR"),
    "durban": ("ZA", -29.86, 31.02, "ZADUR"), "cape town": ("ZA", -33.92, 18.42, "ZACPT"),
    "los angeles": ("US", 34.05, -118.24, "USLAX"), "long beach": ("US", 33.77, -118.19, "USLGB"),
    "san francisco": ("US", 37.77, -122.42, "USOAK"), "oakland": ("US", 37.80, -122.27, "USOAK"),
    "seattle": ("US", 47.61, -122.33, "USSEA"), "portland": ("US", 45.52, -122.68, "USSEA"),
    "phoenix": ("US", 33.45, -112.07, "USLAX"), "las vegas": ("US", 36.17, -115.14, "USLAX"),
    "denver": ("US", 39.74, -104.99, "USLAX"), "dallas": ("US", 32.78, -96.80, "USHOU"),
    "houston": ("US", 29.76, -95.37, "USHOU"), "austin": ("US", 30.27, -97.74, "USHOU"),
    "chicago": ("US", 41.88, -87.63, "USNYC"), "detroit": ("US", 42.33, -83.05, "USNYC"),
    "atlanta": ("US", 33.75, -84.39, "USSAV"), "savannah": ("US", 32.08, -81.09, "USSAV"),
    "charleston": ("US", 32.78, -79.93, "USCHS"), "miami": ("US", 25.76, -80.19, "USMIA"),
    "orlando": ("US", 28.54, -81.38, "USSAV"), "new york": ("US", 40.71, -74.01, "USNYC"),
    "new jersey": ("US", 40.73, -74.17, "USNYC"), "boston": ("US", 42.36, -71.06, "USNYC"),
    "philadelphia": ("US", 39.95, -75.17, "USNYC"), "baltimore": ("US", 39.29, -76.61, "USBAL"),
    "washington": ("US", 38.91, -77.04, "USBAL"), "norfolk": ("US", 36.85, -76.29, "USORF"),
    "new orleans": ("US", 29.95, -90.07, "USMSY"), "memphis": ("US", 35.15, -90.05, "USSAV"),
    "toronto": ("CA", 43.65, -79.38, "CAMTR"), "montreal": ("CA", 45.50, -73.57, "CAMTR"),
    "vancouver": ("CA", 49.28, -123.12, "CAVAN"), "halifax": ("CA", 44.65, -63.58, "CAHAL"),
    "mexico city": ("MX", 19.43, -99.13, "MXVER"), "guadalajara": ("MX", 20.66, -103.35, "MXZLO"),
    "monterrey": ("MX", 25.69, -100.32, "USHOU"), "panama city": ("PA", 8.98, -79.52, "PABLB"),
    "bogota": ("CO", 4.71, -74.07, "COCTG"), "kingston": ("JM", 17.97, -76.79, "JMKIN"),
    "santo domingo": ("DO", 18.49, -69.93, "DOCAU"), "sao paulo": ("BR", -23.55, -46.63, "BRSSZ"),
    "rio de janeiro": ("BR", -22.91, -43.17, "BRRIO"), "buenos aires": ("AR", -34.60, -58.38, "ARBUE"),
    "montevideo": ("UY", -34.90, -56.16, "UYMVD"), "lima": ("PE", -12.05, -77.04, "PECLL"),
    "santiago": ("CL", -33.45, -70.67, "CLSAI"), "guayaquil": ("EC", -2.19, -79.89, "ECGYE"),
    "sydney": ("AU", -33.87, 151.21, "AUSYD"), "melbourne": ("AU", -37.81, 144.96, "AUMEL"),
    "brisbane": ("AU", -27.47, 153.03, "AUBNE"), "perth": ("AU", -31.95, 115.86, "AUFRE"),
    "auckland": ("NZ", -36.85, 174.76, "NZAKL"),
}

# Country centroids (fallback when only a country is given)
COUNTRY_CENTROIDS: dict[str, tuple[float, float]] = {
    "CN": (31.2, 121.5), "US": (39.8, -98.6), "NL": (52.1, 5.3), "BD": (23.8, 90.4), "IN": (21.0, 78.0),
    "VN": (14.1, 108.3), "DE": (51.2, 10.4), "NG": (6.5, 3.4), "GB": (52.4, -1.5), "FR": (46.6, 2.4),
    "IT": (42.8, 12.6), "ES": (40.4, -3.7), "JP": (35.7, 139.7), "KR": (36.5, 127.8), "TH": (13.8, 100.5),
    "ID": (-6.2, 106.8), "MY": (3.1, 101.7), "BR": (-23.5, -46.6), "MX": (19.4, -99.1), "CA": (45.4, -75.7),
    "AU": (-33.9, 151.2), "AE": (25.2, 55.3), "TR": (41.0, 29.0), "PK": (24.9, 67.0), "GH": (5.6, -0.2),
    "KE": (-1.3, 36.8), "ZA": (-26.2, 28.0), "EG": (30.0, 31.2), "SA": (24.7, 46.7), "PL": (52.2, 21.0),
}


def find_city(text: str | None):
    """Match free text like 'Shenzhen, China' to a CITIES entry. Returns (key, tuple) or (None, None)."""
    if not text:
        return None, None
    t = text.lower().strip()
    first = t.split(",")[0].strip()
    if first in CITIES:
        return first, CITIES[first]
    for k in sorted(CITIES, key=len, reverse=True):
        if k in t:
            return k, CITIES[k]
    return None, None


def find_port_by_name(text: str | None) -> str | None:
    if not text:
        return None
    t = text.lower()
    up = text.strip().upper()
    if up in PORTS:
        return up
    for code, p in PORTS.items():
        base = p["name"].lower().split(" (")[0]
        if base and base in t:
            return code
    return None
