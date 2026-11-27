"""Every location you can pick in your profile, and how each job board searches it.
  li: LinkedIn location text   naukri: naukri.com city slug ('' = all India)
  ng: naukrigulf.com place slug  re: how to recognise the place in a job's location text"""
from . import util
from .skills import _js_re, _js_trim, _truthy


def L(key, label, group, o):
    return {'key': key, 'label': label, 'group': group, **o}


LOCATIONS = [
    # ---- India
    L('india', 'India (anywhere)', 'India', {'li': 'India', 'naukri': '', 're': 'india'}),
    L('chennai', 'Chennai', 'India', {'li': 'Chennai, Tamil Nadu, India', 'naukri': 'chennai', 're': 'chennai'}),
    L('bengaluru', 'Bengaluru', 'India', {'li': 'Bengaluru, Karnataka, India', 'naukri': 'bengaluru', 're': 'bengaluru|bangalore'}),
    L('hyderabad', 'Hyderabad', 'India', {'li': 'Hyderabad, Telangana, India', 'naukri': 'hyderabad', 're': 'hyderabad'}),
    L('pune', 'Pune', 'India', {'li': 'Pune, Maharashtra, India', 'naukri': 'pune', 're': 'pune'}),
    L('mumbai', 'Mumbai', 'India', {'li': 'Mumbai, Maharashtra, India', 'naukri': 'mumbai', 're': 'mumbai|navi mumbai|thane'}),
    L('delhi', 'Delhi NCR', 'India', {'li': 'Delhi, India', 'naukri': 'delhi-ncr', 're': 'delhi|noida|gurgaon|gurugram|ghaziabad|faridabad|ncr'}),
    L('kolkata', 'Kolkata', 'India', {'li': 'Kolkata, West Bengal, India', 'naukri': 'kolkata', 're': 'kolkata'}),
    L('coimbatore', 'Coimbatore', 'India', {'li': 'Coimbatore, Tamil Nadu, India', 'naukri': 'coimbatore', 're': 'coimbatore'}),
    L('kochi', 'Kochi', 'India', {'li': 'Kochi, Kerala, India', 'naukri': 'kochi', 're': 'kochi|cochin'}),
    L('ahmedabad', 'Ahmedabad', 'India', {'li': 'Ahmedabad, Gujarat, India', 'naukri': 'ahmedabad', 're': 'ahmedabad'}),
    L('remote', 'Remote (India)', 'Remote', {'li': 'India', 'liRemote': True, 're': 'remote|work from home|wfh'}),
    # ---- UAE
    L('uae', 'UAE (anywhere)', 'UAE', {'li': 'United Arab Emirates', 'ng': 'uae', 're': 'uae|united arab emirates|dubai|abu dhabi|sharjah|ajman'}),
    L('dubai', 'Dubai', 'UAE', {'li': 'Dubai, United Arab Emirates', 'ng': 'dubai', 're': 'dubai'}),
    L('abudhabi', 'Abu Dhabi', 'UAE', {'li': 'Abu Dhabi, United Arab Emirates', 'ng': 'abu-dhabi', 're': 'abu dhabi'}),
    L('sharjah', 'Sharjah', 'UAE', {'li': 'Sharjah, United Arab Emirates', 'ng': 'sharjah', 're': 'sharjah'}),
    # ---- United Kingdom
    L('uk', 'UK (anywhere)', 'UK', {'li': 'United Kingdom', 're': 'united kingdom|\\buk\\b|england|scotland|wales|northern ireland|london|manchester|birmingham|edinburgh|glasgow|leeds|bristol'}),
    L('london', 'London', 'UK', {'li': 'London, England, United Kingdom', 're': 'london'}),
    L('manchester', 'Manchester', 'UK', {'li': 'Manchester, England, United Kingdom', 're': 'manchester'}),
    L('birmingham', 'Birmingham', 'UK', {'li': 'Birmingham, England, United Kingdom', 're': 'birmingham'}),
    L('edinburgh', 'Edinburgh', 'UK', {'li': 'Edinburgh, Scotland, United Kingdom', 're': 'edinburgh'}),
    # ---- Europe
    L('europe', 'Europe (anywhere)', 'Europe', {'li': 'European Union', 're': 'european union|germany|deutschland|netherlands|nederland|ireland|france|spain|españa|poland|polska|sweden|belgium|switzerland|portugal|italy|italia|austria|denmark|finland|norway|luxembourg|czech|romania'}),
    L('germany', 'Germany', 'Europe', {'li': 'Germany', 're': 'germany|deutschland|berlin|munich|münchen|hamburg|frankfurt|cologne|köln|stuttgart|düsseldorf'}),
    L('netherlands', 'Netherlands', 'Europe', {'li': 'Netherlands', 're': 'netherlands|nederland|amsterdam|rotterdam|utrecht|eindhoven|the hague|den haag'}),
    L('ireland', 'Ireland', 'Europe', {'li': 'Ireland', 're': 'ireland|dublin|cork|galway|limerick'}),
    L('france', 'France', 'Europe', {'li': 'France', 're': 'france|paris|lyon|toulouse|nantes|lille'}),
    L('spain', 'Spain', 'Europe', {'li': 'Spain', 're': 'spain|españa|madrid|barcelona|valencia|málaga|malaga'}),
    L('poland', 'Poland', 'Europe', {'li': 'Poland', 're': 'poland|polska|warsaw|warszawa|kraków|krakow|wrocław|wroclaw|gdańsk|gdansk'}),
    L('sweden', 'Sweden', 'Europe', {'li': 'Sweden', 're': 'sweden|stockholm|gothenburg|göteborg|malmö|malmo'}),
    L('belgium', 'Belgium', 'Europe', {'li': 'Belgium', 're': 'belgium|brussels|antwerp|ghent'}),
    L('switzerland', 'Switzerland', 'Europe', {'li': 'Switzerland', 're': 'switzerland|zurich|zürich|geneva|basel|bern|lausanne'}),
    L('portugal', 'Portugal', 'Europe', {'li': 'Portugal', 're': 'portugal|lisbon|lisboa|porto'}),
    L('italy', 'Italy', 'Europe', {'li': 'Italy', 're': 'italy|italia|milan|milano|rome|roma|turin|torino'}),
    L('austria', 'Austria', 'Europe', {'li': 'Austria', 're': 'austria|österreich|vienna|wien|graz|linz'}),
    L('denmark', 'Denmark', 'Europe', {'li': 'Denmark', 're': 'denmark|copenhagen|københavn|aarhus'}),
    # ---- Indonesia
    L('indonesia', 'Indonesia (anywhere)', 'Indonesia', {'li': 'Indonesia', 're': 'indonesia|jakarta|surabaya|bandung|medan|palembang|yogyakarta|semarang|tangerang|bekasi|depok|bogor|makassar|bali|denpasar'}),
    L('jakarta', 'Jakarta', 'Indonesia', {'li': 'Jakarta, Indonesia', 're': 'jakarta|tangerang|bekasi|depok|bogor'}),
    L('surabaya', 'Surabaya', 'Indonesia', {'li': 'Surabaya, East Java, Indonesia', 're': 'surabaya'}),
    L('bandung', 'Bandung', 'Indonesia', {'li': 'Bandung, West Java, Indonesia', 're': 'bandung'}),
    L('medan', 'Medan', 'Indonesia', {'li': 'Medan, North Sumatra, Indonesia', 're': 'medan'}),
    L('palembang', 'Palembang', 'Indonesia', {'li': 'Palembang, South Sumatra, Indonesia', 're': 'palembang'}),
    L('yogyakarta', 'Yogyakarta', 'Indonesia', {'li': 'Yogyakarta, Indonesia', 're': 'yogyakarta|jogja'}),
    L('semarang', 'Semarang', 'Indonesia', {'li': 'Semarang, Central Java, Indonesia', 're': 'semarang'}),
]

GROUPS = ['India', 'Remote', 'UAE', 'UK', 'Europe', 'Indonesia']
BY_KEY = {l['key']: l for l in LOCATIONS}
REGEX = {l['key']: _js_re(l['re'], 'i') for l in LOCATIONS}

_REGION_KEYS = {'India': 'india', 'UAE': 'uae', 'Remote': 'remote', 'UK': 'uk', 'Europe': 'europe', 'Indonesia': 'indonesia'}


def _known(k):
    return isinstance(k, str) and k in BY_KEY


def _str(v):
    return v if isinstance(v, str) else util.js_str(v)


# Older profiles only had preferredRegions; turn them into location keys.
def preferredLocations(profile):
    saved = [k for k in (profile.get('preferredLocations') or []) if _known(k)]
    if saved:
        return saved
    out = []
    loc = profile.get('location')
    city = _js_trim((util.js_str(loc) if _truthy(loc) else '').split(',')[0]).lower()
    city_loc = next((l for l in LOCATIONS if l['group'] == 'India' and l['key'] != 'india' and REGEX[l['key']].search(city)), None)
    if city_loc:
        out.append(city_loc['key'])
    regions = profile.get('preferredRegions')
    for r in (regions if _truthy(regions) else ['India']):
        k = _REGION_KEYS.get(r) if isinstance(r, str) else None
        if k and k not in out:
            out.append(k)
    return out if out else ['india']


def regionsOf(keys):
    return [g for g in GROUPS if any(_known(k) and BY_KEY[k]['group'] == g for k in keys)]


# Which region a job's location text belongs to (falls back to the region it was searched in).
def regionOfText(text, fallback=''):
    t = _str(text) if _truthy(text) else ''
    if REGEX['uae'].search(t):
        return 'UAE'
    if REGEX['indonesia'].search(t):
        return 'Indonesia'
    if REGEX['uk'].search(t):
        return 'UK'
    if REGEX['europe'].search(t) and not REGEX['india'].search(t):
        return 'Europe'
    if REGEX['remote'].search(t) and fallback == 'Remote':
        return 'Remote'
    if REGEX['india'].search(t) or any(l['group'] == 'India' and l['key'] != 'india' and REGEX[l['key']].search(t) for l in LOCATIONS):
        return 'India'
    return fallback


# For the browser: labels, groups and matching patterns (as strings).
def publicList():
    out = []
    for l in LOCATIONS:
        boards = []
        if _truthy(l.get('li')):
            boards.append('LinkedIn')
        if 'naukri' in l or _truthy(l.get('ng')):
            boards.append('Naukri')
        out.append({'key': l['key'], 'label': l['label'], 'group': l['group'], 're': l['re'], 'boards': boards})
    return out
