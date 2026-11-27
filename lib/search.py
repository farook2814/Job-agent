"""Builds a page of pre-filtered search links (recent postings, 1-3 yrs where the
portal supports it) for every target role x location x portal."""
import urllib.parse

from . import util
from .skills import _js_join
from .util import escapeHtml, slugify

INDIA_LOCS = ['Chennai', 'Bengaluru', 'Hyderabad', 'Pune', 'India']
UAE_LOCS = ['Dubai', 'Abu Dhabi']


def enc(s):
    """encodeURIComponent"""
    return urllib.parse.quote(s if isinstance(s, str) else util.js_str(s), safe="-_.!~*'()")


def _s(v):
    return v if isinstance(v, str) else util.js_str(v)


def google(site, role, loc):
    return f'https://www.google.com/search?q={enc(f"site:{site} \"{_s(role)}\" {_s(loc)}")}&tbs=qdr:w'


PORTALS = [
    {'name': 'LinkedIn', 'regions': ['India', 'UAE'], 'note': 'Past week, Entry + Associate level, newest first. Use "Easy Apply" filter for speed.',
     'url': lambda r, l, reg=None: f"https://www.linkedin.com/jobs/search/?keywords={enc(r)}&location={enc('India' if l == 'India' else _s(l) + ', ' + ('United Arab Emirates' if reg == 'UAE' else 'India'))}&f_TPR=r604800&f_E=2%2C3&sortBy=DD"},
    {'name': 'Naukri', 'regions': ['India'], 'note': 'Last 7 days, 2 years experience.',
     'url': lambda r, l, reg=None: f'https://www.naukri.com/{slugify(r)}-jobs?experience=2&jobAge=7' if l == 'India' else f'https://www.naukri.com/{slugify(r)}-jobs-in-{slugify(l)}?experience=2&jobAge=7'},
    {'name': 'Indeed', 'regions': ['India', 'UAE'], 'note': 'Last 7 days, sorted by date.',
     'url': lambda r, l, reg=None: f"https://{'ae' if reg == 'UAE' else 'in'}.indeed.com/jobs?q={enc(r)}&l={enc(l)}&fromage=7&sort=date"},
    {'name': 'Foundit', 'regions': ['India', 'UAE'], 'note': 'Foundit India / Foundit Gulf, 1-3 years.',
     'url': lambda r, l, reg=None: (f'https://www.founditgulf.com/srp/results?query={enc(r)}&locations={enc(l)}&experienceRanges=1~3' if reg == 'UAE'
                                    else f'https://www.foundit.in/srp/results?query={enc(r)}&locations={enc(l)}&experienceRanges=1~3')},
    {'name': 'Instahyre', 'regions': ['India'], 'note': 'Google search of Instahyre postings from the past week. Instahyre works best with a completed profile, since recruiters reach out to you.',
     'url': lambda r, l, reg=None: google('instahyre.com', r, l)},
    {'name': 'Wellfound', 'regions': ['India', 'UAE'], 'note': 'Startups. Google search of the past week. Many listings show salary up front.',
     'url': lambda r, l, reg=None: google('wellfound.com/jobs', r, l)},
    {'name': 'GulfTalent', 'regions': ['UAE'], 'note': 'Google search of GulfTalent postings from the past week.',
     'url': lambda r, l, reg=None: google('gulftalent.com', r, l)},
    {'name': 'Bayt', 'regions': ['UAE'], 'note': 'Bayt UAE role search.',
     'url': lambda r, l=None, reg=None: f'https://www.bayt.com/en/uae/jobs/{slugify(r)}-jobs/'},
    {'name': 'Google Jobs', 'regions': ['India', 'UAE'], 'note': 'Aggregates many portals and company career pages.',
     'url': lambda r, l, reg=None: f"https://www.google.com/search?q={enc(f'{_s(r)} jobs {_s(l)}')}&ibp=htl;jobs"},
]


def buildSearchPage(profile):
    roles = profile.get('targetRoles')
    e = escapeHtml
    sections = []
    for p in PORTALS:
        locs = ([(l, 'India') for l in INDIA_LOCS] if 'India' in p['regions'] else []) + \
               ([(l, 'UAE') for l in UAE_LOCS] if 'UAE' in p['regions'] else [])
        rows = '\n'.join(
            f'<tr><th scope="row">{e(r)}</th>'
            + ''.join(f'<td><a href="{e(p["url"](r, l, reg))}" target="_blank" rel="noopener">{e(l)}</a></td>' for l, reg in locs)
            + '</tr>'
            for r in roles)
        head = ''.join(f'<th scope="col">{e(l)}</th>' for l, _ in locs)
        sections.append(f'''<section><h2>{e(p['name'])}</h2><p class="note">{e(p['note'])}</p>
<table><thead><tr><th scope="col">Role</th>{head}</tr></thead><tbody>
{rows}
</tbody></table></section>''')
    sections = '\n'.join(sections)

    return f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Job search links</title>
<style>
  body {{ font-family: Segoe UI, Arial, sans-serif; margin: 24px; color: #1a1a1a; max-width: 1200px; }}
  h1 {{ margin-bottom: 4px; }} h2 {{ margin: 28px 0 4px; }}
  .note {{ color: #444; margin: 0 0 8px; }}
  table {{ border-collapse: collapse; width: 100%; }}
  th, td {{ border: 1px solid #ccc; padding: 6px 8px; text-align: left; font-size: 14px; }}
  thead th {{ background: #f0f3f7; }}
  a {{ color: #0b57d0; }} a:visited {{ color: #6a1b9a; }}
  a:focus {{ outline: 2px solid #0b57d0; outline-offset: 2px; }}
  .box {{ background: #eef6ee; border: 1px solid #9c9; padding: 12px 16px; border-radius: 6px; }}
  .box li {{ margin: 4px 0; }}
</style></head><body>
<h1>Job search links</h1>
<p>Generated for: {e(_js_join(roles, ' | '))}. Visited links turn purple, so you can see where you have already checked.</p>
<div class="box"><strong>Daily routine (about 45 minutes)</strong><ol>
<li>Open LinkedIn and Naukri for your top 2 roles first. Most fresh postings show up there.</li>
<li>Skip anything asking 5+ years, Senior or Lead, or Java/Selenium-only stacks.</li>
<li>For each promising job, copy <code>jobs/TEMPLATE.txt</code> into <code>jobs/inbox/</code>, then paste the header fields and the full JD.</li>
<li>Run <code>py agent.py analyze</code>, then <code>py agent.py list</code>, and apply to the top-ranked jobs the same day. Early applicants get shortlisted more.</li>
<li>Target 5-8 quality applications a day, plus a LinkedIn note to the recruiter for each Strong match.</li>
</ol></div>
{sections}
</body></html>
'''
