#!/usr/bin/env python3
"""Command-line interface. The main app is the web UI: double-click "Start Job Agent.bat" (or run: py server.py)."""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
# The bundled (embeddable) Python does not add the script folder to the module path, so add it here.
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
for _s in (sys.stdout, sys.stderr):
    if _s is not None and hasattr(_s, 'reconfigure'):
        try:
            _s.reconfigure(errors='replace')
        except Exception:
            pass

from lib import core  # noqa: E402
from lib import util  # noqa: E402
from lib.util import openTarget, copyToClipboard  # noqa: E402


def help():
    print(f"""
Job Application Agent (CLI). For the app, run: py server.py

  py agent.py search                 Build and open job portal search links
  py agent.py analyze                Process JD text files in jobs/inbox
  py agent.py analyze --rebuild      Re-score all tracked jobs (after editing profile.json)
  py agent.py list [--all]           Ranked list of opportunities
  py agent.py show <ID>              Match analysis for a job
  py agent.py apply <ID> [--force]   Open apply page + resume, copy email, mark Applied
  py agent.py status <ID> <Status> [note]   Statuses: {', '.join(core.STATUSES)}
  py agent.py prep <ID>              Generate interview prep
  py agent.py reset-password         Forgot the login password: remove it and log out every device
""")


def warnProfile():
    ph = core.profilePlaceholders(core.loadProfile())
    if ph:
        print(f'\n! profile.json still has {len(ph)} FILL_ME placeholder(s). Fill them in before applying.\n')


def _score(r):
    n = util.js_number(r.get('Match Score'))
    return 0 if n != n else n  # NaN sorts as equal in the JavaScript version


def printList(all):
    rows = [r for r in core.listJobs() if all or r.get('Status') not in ('Skipped', 'Excluded', 'Withdrawn')]
    rows.sort(key=_score, reverse=True)
    if not rows:
        print('\nNo jobs to show yet.')
        return

    def cut(s, n):
        s = util.js_str(s)
        return (s[:n - 1] + '~' if len(s) > n else s).ljust(n)

    print(f"\n{cut('ID', 6)}{cut('Score', 7)}{cut('Status', 13)}{cut('Company', 22)}{cut('Title', 36)}{cut('Location', 18)}Exp")
    print('-' * 110)
    for r in rows:
        print(f"{cut(r['ID'], 6)}{cut(r['Match Score'], 7)}{cut(r['Status'], 13)}{cut(r['Company'], 22)}{cut(r['Job Title'], 36)}{cut(r['Location'], 18)}{r['Experience Required']}")


def main():
    core.ensureDirs()
    argv = sys.argv[1:]
    cmd, args = (argv[0] if argv else None), argv[1:]
    arg = lambda i: args[i] if len(args) > i else None
    try:
        c = (cmd or 'help').lower()
        if c == 'search':
            out = core.writeSearchPage()
            print(f'Search links written: {out}')
            if '--no-open' not in args:
                openTarget(out)
        elif c == 'analyze':
            warnProfile()
            if '--rebuild' in args:
                print(f'Rebuilt {core.rebuildAll()} job(s).')
            for r in core.processInbox():
                if r['ok']:
                    rec = r['record']
                    print(f"+ {rec['ID']} {rec['Company']} - {rec['Job Title']}: {r['analysis']['total']}/100 {r['analysis']['verdict']}")
                else:
                    print(f"{'=' if r.get('duplicate') else 'x'} {r['file']}: {r['error']}")
            printList(False)
        elif c == 'list':
            printList('--all' in args)
        elif c == 'show':
            print(core.getJobDetails(arg(0))['analysisMd'])
        elif c == 'apply':
            res = core.markApplied(arg(0), '--force' in args)
            record, email = res['record'], res.get('email')
            copied = bool(email) and copyToClipboard(email)
            try:
                openTarget(core.resumeHtmlPath(record['ID']))
            except Exception:
                pass  # excluded jobs have no resume
            if record.get('Application Link'):
                openTarget(record['Application Link'])
            print(f"{record['ID']} marked Applied on {record['Application Date']}. Email {'copied to clipboard' if copied else 'not copied'}.")
        elif c == 'status':
            res = core.setStatus(arg(0), args[1] if len(args) > 1 else core._UNDEF, ' '.join(args[2:]))
            prep = res.get('prep')
            print(f"{res['record']['ID']} -> {res['record']['Status']}" + (f"\nInterview prep: {prep['file']}" if prep else ''))
        elif c == 'prep':
            print(f"Interview prep: {core.generatePrep(arg(0))['file']}")
        elif c == 'reset-password':
            from lib import auth
            had = auth.passwordSet()
            auth.reset()
            print('Password removed, every device logged out and phone access turned off.' if had else 'No password was set.')
            print('Open Job Agent on this PC and set a new one in Settings > Login & phone.')
        else:
            help()
    except Exception as e:
        print(f'Error: {getattr(e, "message", None) or e}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
