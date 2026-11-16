"""Country codes published by the IMO and IOI result pages -> ISO 3166-1 alpha-2.

Each row was read off the official IMO 2026 individual results page
(www.imo-official.org, 2026-11-11): the code and country name exactly as
published, next to the ISO alpha-2/alpha-3 codes for that country. The IMO
uses its own three-letter codes (ALG, GER, SUI, UNK ...), not ISO alpha-3.

A code resolves only when the published country name agrees with it, so a
reused, historical or source-specific code yields nothing instead of a wrong
country. Kosovo (IMO "KSV") has no ISO 3166-1 code and is left out on purpose.
"""
from __future__ import annotations

# ISO2 ISO3 IMO  published name[; other unambiguous English names]
_ROWS = """
AL ALB ALB Albania
DZ DZA ALG Algeria
AR ARG ARG Argentina
AM ARM ARM Armenia
AU AUS AUS Australia
AT AUT AUT Austria
AZ AZE AZE Azerbaijan
BE BEL BEL Belgium
BD BGD BGD Bangladesh
BG BGR BGR Bulgaria
BA BIH BIH Bosnia and Herzegovina
BY BLR BLR Belarus
BO BOL BOL Bolivia
BR BRA BRA Brazil
BT BTN BTN Bhutan
BW BWA BWA Botswana
CA CAN CAN Canada
CL CHL CHI Chile
CN CHN CHN People's Republic of China; China
CI CIV CIV Ivory Coast; Côte d'Ivoire
CM CMR CMR Cameroon
CO COL COL Colombia
CR CRI CRI Costa Rica
CU CUB CUB Cuba
CY CYP CYP Cyprus
CZ CZE CZE Czech Republic; Czechia
DK DNK DEN Denmark
DO DOM DOM Dominican Republic
EC ECU ECU Ecuador
ES ESP ESP Spain
EE EST EST Estonia
FI FIN FIN Finland
FR FRA FRA France
GE GEO GEO Georgia
DE DEU GER Germany
GH GHA GHA Ghana
GR GRC HEL Greece
HK HKG HKG Hong Kong
HN HND HND Honduras
HR HRV HRV Croatia
HU HUN HUN Hungary
ID IDN IDN Indonesia
IN IND IND India
IE IRL IRL Ireland
IR IRN IRN Islamic Republic of Iran; Iran
IQ IRQ IRQ Iraq
IS ISL ISL Iceland
IL ISR ISR Israel
IT ITA ITA Italy
JP JPN JPN Japan
KZ KAZ KAZ Kazakhstan
KE KEN KEN Kenya
KG KGZ KGZ Kyrgyzstan
KH KHM KHM Cambodia
KR KOR KOR Republic of Korea; South Korea
LY LBY LBY Libya
LK LKA LKA Sri Lanka
LT LTU LTU Lithuania
LU LUX LUX Luxembourg
LV LVA LVA Latvia
MO MAC MAC Macau; Macao
MA MAR MAR Morocco
MY MYS MAS Malaysia
MD MDA MDA Republic of Moldova; Moldova
MX MEX MEX Mexico
MK MKD MKD North Macedonia
MM MMR MMR Myanmar
ME MNE MNE Montenegro
MN MNG MNG Mongolia
NA NAM NAM Namibia
NL NLD NLD Netherlands
NO NOR NOR Norway
NP NPL NPL Nepal
NZ NZL NZL New Zealand
OM OMN OMN Oman
PK PAK PAK Pakistan
PA PAN PAN Panama
PY PRY PAR Paraguay
PE PER PER Peru
PH PHL PHI Philippines
PL POL POL Poland
PT PRT POR Portugal
PR PRI PRI Puerto Rico
KP PRK PRK Democratic People's Republic of Korea; North Korea
PS PSE PSE Palestine
QA QAT QAT Qatar
RO ROU ROU Romania
RU RUS RUS Russian Federation; Russia
RW RWA RWA Rwanda
ZA ZAF SAF South Africa
SA SAU SAU Saudi Arabia
SN SEN SEN Senegal
SG SGP SGP Singapore
SV SLV SLV El Salvador
RS SRB SRB Serbia
CH CHE SUI Switzerland
SK SVK SVK Slovakia
SI SVN SVN Slovenia
SE SWE SWE Sweden
SY SYR SYR Syria
TH THA THA Thailand
TJ TJK TJK Tajikistan
TM TKM TKM Turkmenistan
TN TUN TUN Tunisia
TR TUR TUR Türkiye; Turkey
TW TWN TWN Taiwan
TZ TZA TZA Tanzania
AE ARE UAE United Arab Emirates
UG UGA UGA Uganda
UA UKR UKR Ukraine
GB GBR UNK United Kingdom
UY URY URY Uruguay
US USA USA United States of America; United States
UZ UZB UZB Uzbekistan
VE VEN VEN Venezuela
VN VNM VNM Vietnam; Viet Nam
"""


def _key(name):
    return " ".join(str(name or "").replace("’", "'").casefold().split())


def _build():
    tables = {"iso3": {}, "imo": {}}
    for line in _ROWS.strip().splitlines():
        iso2, iso3, imo, names = line.split(None, 3)
        entry = (iso2, frozenset(_key(name) for name in names.split(";")))
        tables["iso3"][iso3] = entry
        tables["imo"][imo] = entry
    return tables


_TABLES = _build()


def country_code(scheme, code, name):
    """ISO alpha-2 for a published (code, country name) pair, else None.

    scheme: "imo" for IMO's own codes, "iso3" for ISO alpha-3 delegation codes.
    """
    entry = _TABLES[scheme].get(str(code or ""))
    if not entry or _key(name) not in entry[1]:
        return None
    return entry[0]
