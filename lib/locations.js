'use strict';
// Every location you can pick in your profile, and how each job board searches it.
//   li: LinkedIn location text   naukri: naukri.com city slug ('' = all India)
//   ng: naukrigulf.com place slug  re: how to recognise the place in a job's location text
const L = (key, label, group, o) => ({ key, label, group, ...o });

const LOCATIONS = [
  // ---- India
  L('india', 'India (anywhere)', 'India', { li: 'India', naukri: '', re: 'india' }),
  L('chennai', 'Chennai', 'India', { li: 'Chennai, Tamil Nadu, India', naukri: 'chennai', re: 'chennai' }),
  L('bengaluru', 'Bengaluru', 'India', { li: 'Bengaluru, Karnataka, India', naukri: 'bengaluru', re: 'bengaluru|bangalore' }),
  L('hyderabad', 'Hyderabad', 'India', { li: 'Hyderabad, Telangana, India', naukri: 'hyderabad', re: 'hyderabad' }),
  L('pune', 'Pune', 'India', { li: 'Pune, Maharashtra, India', naukri: 'pune', re: 'pune' }),
  L('mumbai', 'Mumbai', 'India', { li: 'Mumbai, Maharashtra, India', naukri: 'mumbai', re: 'mumbai|navi mumbai|thane' }),
  L('delhi', 'Delhi NCR', 'India', { li: 'Delhi, India', naukri: 'delhi-ncr', re: 'delhi|noida|gurgaon|gurugram|ghaziabad|faridabad|ncr' }),
  L('kolkata', 'Kolkata', 'India', { li: 'Kolkata, West Bengal, India', naukri: 'kolkata', re: 'kolkata' }),
  L('coimbatore', 'Coimbatore', 'India', { li: 'Coimbatore, Tamil Nadu, India', naukri: 'coimbatore', re: 'coimbatore' }),
  L('kochi', 'Kochi', 'India', { li: 'Kochi, Kerala, India', naukri: 'kochi', re: 'kochi|cochin' }),
  L('ahmedabad', 'Ahmedabad', 'India', { li: 'Ahmedabad, Gujarat, India', naukri: 'ahmedabad', re: 'ahmedabad' }),
  L('remote', 'Remote (India)', 'Remote', { li: 'India', liRemote: true, re: 'remote|work from home|wfh' }),
  // ---- UAE
  L('uae', 'UAE (anywhere)', 'UAE', { li: 'United Arab Emirates', ng: 'uae', re: 'uae|united arab emirates|dubai|abu dhabi|sharjah|ajman' }),
  L('dubai', 'Dubai', 'UAE', { li: 'Dubai, United Arab Emirates', ng: 'dubai', re: 'dubai' }),
  L('abudhabi', 'Abu Dhabi', 'UAE', { li: 'Abu Dhabi, United Arab Emirates', ng: 'abu-dhabi', re: 'abu dhabi' }),
  L('sharjah', 'Sharjah', 'UAE', { li: 'Sharjah, United Arab Emirates', ng: 'sharjah', re: 'sharjah' }),
  // ---- United Kingdom
  L('uk', 'UK (anywhere)', 'UK', { li: 'United Kingdom', re: 'united kingdom|\\buk\\b|england|scotland|wales|northern ireland|london|manchester|birmingham|edinburgh|glasgow|leeds|bristol' }),
  L('london', 'London', 'UK', { li: 'London, England, United Kingdom', re: 'london' }),
  L('manchester', 'Manchester', 'UK', { li: 'Manchester, England, United Kingdom', re: 'manchester' }),
  L('birmingham', 'Birmingham', 'UK', { li: 'Birmingham, England, United Kingdom', re: 'birmingham' }),
  L('edinburgh', 'Edinburgh', 'UK', { li: 'Edinburgh, Scotland, United Kingdom', re: 'edinburgh' }),
  // ---- Europe
  L('europe', 'Europe (anywhere)', 'Europe', { li: 'European Union', re: 'european union|germany|deutschland|netherlands|nederland|ireland|france|spain|españa|poland|polska|sweden|belgium|switzerland|portugal|italy|italia|austria|denmark|finland|norway|luxembourg|czech|romania' }),
  L('germany', 'Germany', 'Europe', { li: 'Germany', re: 'germany|deutschland|berlin|munich|münchen|hamburg|frankfurt|cologne|köln|stuttgart|düsseldorf' }),
  L('netherlands', 'Netherlands', 'Europe', { li: 'Netherlands', re: 'netherlands|nederland|amsterdam|rotterdam|utrecht|eindhoven|the hague|den haag' }),
  L('ireland', 'Ireland', 'Europe', { li: 'Ireland', re: 'ireland|dublin|cork|galway|limerick' }),
  L('france', 'France', 'Europe', { li: 'France', re: 'france|paris|lyon|toulouse|nantes|lille' }),
  L('spain', 'Spain', 'Europe', { li: 'Spain', re: 'spain|españa|madrid|barcelona|valencia|málaga|malaga' }),
  L('poland', 'Poland', 'Europe', { li: 'Poland', re: 'poland|polska|warsaw|warszawa|kraków|krakow|wrocław|wroclaw|gdańsk|gdansk' }),
  L('sweden', 'Sweden', 'Europe', { li: 'Sweden', re: 'sweden|stockholm|gothenburg|göteborg|malmö|malmo' }),
  L('belgium', 'Belgium', 'Europe', { li: 'Belgium', re: 'belgium|brussels|antwerp|ghent' }),
  L('switzerland', 'Switzerland', 'Europe', { li: 'Switzerland', re: 'switzerland|zurich|zürich|geneva|basel|bern|lausanne' }),
  L('portugal', 'Portugal', 'Europe', { li: 'Portugal', re: 'portugal|lisbon|lisboa|porto' }),
  L('italy', 'Italy', 'Europe', { li: 'Italy', re: 'italy|italia|milan|milano|rome|roma|turin|torino' }),
  L('austria', 'Austria', 'Europe', { li: 'Austria', re: 'austria|österreich|vienna|wien|graz|linz' }),
  L('denmark', 'Denmark', 'Europe', { li: 'Denmark', re: 'denmark|copenhagen|københavn|aarhus' }),
  // ---- Indonesia
  L('indonesia', 'Indonesia (anywhere)', 'Indonesia', { li: 'Indonesia', re: 'indonesia|jakarta|surabaya|bandung|medan|palembang|yogyakarta|semarang|tangerang|bekasi|depok|bogor|makassar|bali|denpasar' }),
  L('jakarta', 'Jakarta', 'Indonesia', { li: 'Jakarta, Indonesia', re: 'jakarta|tangerang|bekasi|depok|bogor' }),
  L('surabaya', 'Surabaya', 'Indonesia', { li: 'Surabaya, East Java, Indonesia', re: 'surabaya' }),
  L('bandung', 'Bandung', 'Indonesia', { li: 'Bandung, West Java, Indonesia', re: 'bandung' }),
  L('medan', 'Medan', 'Indonesia', { li: 'Medan, North Sumatra, Indonesia', re: 'medan' }),
  L('palembang', 'Palembang', 'Indonesia', { li: 'Palembang, South Sumatra, Indonesia', re: 'palembang' }),
  L('yogyakarta', 'Yogyakarta', 'Indonesia', { li: 'Yogyakarta, Indonesia', re: 'yogyakarta|jogja' }),
  L('semarang', 'Semarang', 'Indonesia', { li: 'Semarang, Central Java, Indonesia', re: 'semarang' }),
];

const GROUPS = ['India', 'Remote', 'UAE', 'UK', 'Europe', 'Indonesia'];
const BY_KEY = Object.fromEntries(LOCATIONS.map((l) => [l.key, l]));
const REGEX = Object.fromEntries(LOCATIONS.map((l) => [l.key, new RegExp(l.re, 'i')]));

// Older profiles only had preferredRegions; turn them into location keys.
function preferredLocations(profile) {
  const saved = (profile.preferredLocations || []).filter((k) => BY_KEY[k]);
  if (saved.length) return saved;
  const out = [];
  const city = String(profile.location || '').split(',')[0].trim().toLowerCase();
  const cityLoc = LOCATIONS.find((l) => l.group === 'India' && l.key !== 'india' && REGEX[l.key].test(city));
  if (cityLoc) out.push(cityLoc.key);
  for (const r of profile.preferredRegions || ['India']) {
    const k = { India: 'india', UAE: 'uae', Remote: 'remote', UK: 'uk', Europe: 'europe', Indonesia: 'indonesia' }[r];
    if (k && !out.includes(k)) out.push(k);
  }
  return out.length ? out : ['india'];
}

function regionsOf(keys) {
  return GROUPS.filter((g) => keys.some((k) => BY_KEY[k] && BY_KEY[k].group === g));
}

// Which region a job's location text belongs to (falls back to the region it was searched in).
function regionOfText(text, fallback = '') {
  const t = String(text || '');
  if (REGEX.uae.test(t)) return 'UAE';
  if (REGEX.indonesia.test(t)) return 'Indonesia';
  if (REGEX.uk.test(t)) return 'UK';
  if (REGEX.europe.test(t) && !REGEX.india.test(t)) return 'Europe';
  if (REGEX.remote.test(t) && fallback === 'Remote') return 'Remote';
  if (REGEX.india.test(t) || LOCATIONS.some((l) => l.group === 'India' && l.key !== 'india' && REGEX[l.key].test(t))) return 'India';
  return fallback;
}

// For the browser: labels, groups and matching patterns (as strings).
function publicList() {
  return LOCATIONS.map((l) => ({ key: l.key, label: l.label, group: l.group, re: l.re, boards: [l.li && 'LinkedIn', (l.naukri !== undefined || l.ng) && 'Naukri'].filter(Boolean) }));
}

module.exports = { LOCATIONS, GROUPS, BY_KEY, REGEX, preferredLocations, regionsOf, regionOfText, publicList };
