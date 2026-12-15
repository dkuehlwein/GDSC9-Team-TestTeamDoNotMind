"""Built-in search aliases for the ~40 biggest coastal states: local-language / endonym
names (Deutschland, España, Brasil, Nihon...) and the English demonym/adjective form
("Spanish" so a search for the EEZ by adjective works). Keyed by ISO3.

These are overlaid onto whatever aliases the release already carries for a place; they
are extra matches for search only and never change a place's canonical name. Derived at
load time, so release/ stays read-only.
"""
from __future__ import annotations

# ISO3 -> extra names (endonyms, common short forms, local spellings)
ENDONYMS: dict[str, list[str]] = {
    "DEU": ["Deutschland"],
    "ESP": ["España", "Espana", "Reino de España"],
    "BRA": ["Brasil"],
    "JPN": ["Nihon", "Nippon", "日本"],
    "FRA": ["France métropolitaine", "République française"],
    "ITA": ["Italia"],
    "GRC": ["Hellas", "Elláda", "Ελλάδα"],
    "CHN": ["Zhongguo", "中国", "People's Republic of China", "PRC"],
    "KOR": ["Hanguk", "South Korea", "Republic of Korea", "대한민국"],
    "PRK": ["North Korea", "Choson", "조선"],
    "RUS": ["Rossiya", "Россия", "Russian Federation"],
    "EGY": ["Misr", "مصر"],
    "MAR": ["Al Maghrib", "المغرب", "Maroc"],
    "DZA": ["Al Jazair", "Algérie", "الجزائر"],
    "TUR": ["Türkiye", "Turkiye"],
    "SAU": ["As Suudiyah", "السعودية", "Kingdom of Saudi Arabia", "KSA"],
    "IRN": ["Iran", "Persia", "ایران"],
    "IND": ["Bharat", "भारत"],
    "IDN": ["Indonesia", "Nusantara"],
    "THA": ["Prathet Thai", "ประเทศไทย", "Siam"],
    "VNM": ["Viet Nam", "Việt Nam"],
    "PHL": ["Pilipinas", "Filipinas"],
    "MYS": ["Malaysia"],
    "MEX": ["México", "Estados Unidos Mexicanos"],
    "USA": ["United States", "United States of America", "US", "America"],
    "CAN": ["Canada"],
    "AUS": ["Australia", "Oz"],
    "NZL": ["Aotearoa", "New Zealand"],
    "ZAF": ["South Africa", "Mzansi", "Suid-Afrika"],
    "NGA": ["Nigeria"],
    "ARG": ["Argentina", "República Argentina"],
    "CHL": ["Chile"],
    "PER": ["Perú"],
    "COL": ["Colombia"],
    "NOR": ["Norge", "Noreg"],
    "SWE": ["Sverige"],
    "FIN": ["Suomi"],
    "DNK": ["Danmark"],
    "NLD": ["Nederland", "Holland", "The Netherlands"],
    "PRT": ["Portugal"],
    "GBR": ["United Kingdom", "Britain", "Great Britain", "UK"],
    "IRL": ["Éire", "Ireland"],
    "POL": ["Polska"],
}

# ISO3 -> adjective / demonym, so "Spanish" matches Spain and its EEZ ("Spanish ... EEZ").
ADJECTIVES: dict[str, list[str]] = {
    "DEU": ["German"], "ESP": ["Spanish"], "BRA": ["Brazilian"], "JPN": ["Japanese"],
    "FRA": ["French"], "ITA": ["Italian"], "GRC": ["Greek"], "CHN": ["Chinese"],
    "KOR": ["Korean", "South Korean"], "PRK": ["North Korean"], "RUS": ["Russian"],
    "EGY": ["Egyptian"], "MAR": ["Moroccan"], "DZA": ["Algerian"], "TUR": ["Turkish"],
    "SAU": ["Saudi", "Saudi Arabian"], "IRN": ["Iranian", "Persian"], "IND": ["Indian"],
    "IDN": ["Indonesian"], "THA": ["Thai"], "VNM": ["Vietnamese"], "PHL": ["Philippine", "Filipino"],
    "MYS": ["Malaysian"], "MEX": ["Mexican"], "USA": ["American"], "CAN": ["Canadian"],
    "AUS": ["Australian"], "NZL": ["New Zealand"], "ZAF": ["South African"], "NGA": ["Nigerian"],
    "ARG": ["Argentine", "Argentinian"], "CHL": ["Chilean"], "PER": ["Peruvian"],
    "COL": ["Colombian"], "NOR": ["Norwegian"], "SWE": ["Swedish"], "FIN": ["Finnish"],
    "DNK": ["Danish"], "NLD": ["Dutch"], "PRT": ["Portuguese"], "GBR": ["British", "UK"],
    "IRL": ["Irish"], "POL": ["Polish"],
}


def extra_aliases(iso3: str | None) -> list[str]:
    if not iso3:
        return []
    code = iso3.upper()
    return ENDONYMS.get(code, []) + ADJECTIVES.get(code, [])


def adjective_norms(iso3: str | None) -> list[str]:
    """Normalised adjective forms for a country's ISO3 (for matching EEZ names by demonym)."""
    from .text import norm
    if not iso3:
        return []
    return [norm(a) for a in ADJECTIVES.get(iso3.upper(), [])]
