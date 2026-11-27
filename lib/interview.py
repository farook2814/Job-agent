"""Interview prep generator. Answers are grounded in facts from profile.json.
[Square brackets] mark places where YOU must add a real detail from your own work.
Do not fill them with anything that did not happen."""
import functools

from . import util
from .skills import GAP_ADVICE, _js_re, _truthy, _js_join
from .documents import joinList

BANK = [
    # ---------------- Manual testing ----------------
    {'topic': "Manual Testing Fundamentals", 'skills': ['manual', 'defects', 'testdesign', 'sdlc'], 'q': "What is the difference between severity and priority? Give examples.",
     'a': "Severity is the technical impact of a defect. Priority is how urgently the business needs it fixed. Device examples: an app crashing on launch on Fire TV is high severity and high priority. A misspelt brand name on the home screen is low severity but high priority, because customers see it. A crash in a rarely used settings path on an old firmware version can be high severity but lower priority."},
    {'topic': "Manual Testing Fundamentals", 'skills': ['defects', 'jira'], 'q': "Explain the defect life cycle.",
     'a': "New -> Assigned -> Open/In Progress -> Fixed -> Ready for Retest -> Verified -> Closed. Side paths are Rejected (not a bug), Duplicate, Deferred and Reopened (the fix failed retest). At {company} I tracked defects in Jira through this flow, including retesting fixes and reopening ones that failed. [Add the workflow states your team actually used.]"},
    {'topic': "Manual Testing Fundamentals", 'skills': ['defects'], 'q': "What makes a good bug report?",
     'a': "A clear title (what, where, when), build or firmware version, device or environment, preconditions, numbered steps, expected vs actual result, reproduction rate (e.g. 3/5), and evidence: screenshots, video, and logs. On device bugs I attach ADB logcat output with timestamps so developers can find the failure quickly."},
    {'topic': "Manual Testing Fundamentals", 'skills': ['smoke', 'regression'], 'q': "Smoke vs sanity, and regression vs retesting?",
     'a': "Smoke is a broad, shallow check that a new build is stable enough to test (does it boot, launch and play?). Sanity is a narrow check on a specific fix or area after a small change. Retesting confirms that a specific fixed defect is now fixed. Regression checks that the change did not break anything that used to work. [Mention the builds or releases you ran these cycles on at {company}.]"},
    {'topic': "Manual Testing Fundamentals", 'skills': ['testdesign'], 'q': "Which test design techniques do you use?",
     'a': "Equivalence partitioning, boundary value analysis, decision tables, state transition testing and error guessing. Example: for a PIN field accepting 4 digits I test 3, 4 and 5 digits, non-numeric input and empty input. For playback, state transitions matter: play -> pause -> seek -> background -> resume."},
    {'topic': "Manual Testing Fundamentals", 'skills': ['testdesign', 'sdlc'], 'q': "What goes into a test plan?",
     'a': "Scope (in and out), objectives, test approach and types, environments and devices, entry and exit criteria, schedule, roles, risks and mitigations, deliverables and defect process. [If you have written test plans at {company}, name the area in general terms.]"},
    {'topic': "Manual Testing Fundamentals", 'skills': ['sdlc'], 'q': "Explain STLC.",
     'a': "Requirement analysis -> test planning -> test case design -> environment setup -> test execution -> test cycle closure. Each phase has entry and exit criteria. In Agile, these phases repeat inside every sprint instead of running once."},
    {'topic': "Manual Testing Fundamentals", 'skills': ['defects'], 'q': "A developer says your bug is \"not reproducible\" or \"works as designed\". What do you do?",
     'a': "I re-verify on the latest build, then share exact steps, the build, device, logs and a video. If it is intermittent I give the reproduction rate and the conditions. For \"as designed\", I check the requirement or acceptance criteria and bring in the product owner if the expected behaviour is unclear. I keep it about the customer impact, not about who is right."},
    {'topic': "Manual Testing Fundamentals", 'skills': ['manual', 'framework'], 'q': "What would you automate and what would you keep manual?",
     'a': "Automate stable, repetitive, high-value flows: smoke, regression and data-driven checks. Keep exploratory, usability, one-off and fast-changing UI checks manual. Physical device behaviour (remote input, HDMI, audio/video quality) often needs manual verification too."},

    # ---------------- Real-time scenarios ----------------
    {'topic': "Real-Time Scenarios", 'skills': ['devices'], 'q': "How would you test video playback in an app like Prime Video or Netflix on a streaming device?",
     'a': "Functional: play, pause, seek, fast forward, next episode, resume from last position, subtitles and audio tracks. Quality: start-up time, buffering, resolution changes when bandwidth drops, HDR/4K on supported devices. Interruptions: network loss, device sleep, Home button, HDMI unplug, incoming Alexa command. Long-play stability and memory. Logs: watch ADB logcat for player errors. [If you have tested streaming or video apps, add one real issue type you found, without confidential details.]"},
    {'topic': "Real-Time Scenarios", 'skills': ['devices'], 'q': "How would you test an Alexa voice command on an Echo device?",
     'a': "Wake word detection at different distances and noise levels. Different accents and phrasings of the same intent. Correct response and action. Multi-turn follow-ups. Behaviour with no network. Interaction with other running media (ducking volume). Multi-device arbitration when two Echos hear the command. Plus regression after firmware updates."},
    {'topic': "Real-Time Scenarios", 'skills': ['adb', 'defects'], 'q': "You have an intermittent bug you cannot reproduce reliably. How do you handle it?",
     'a': "Record exact conditions each time: build, device, network, time and preceding actions. Clear and capture logs (adb logcat -c, then adb logcat > log.txt). Try to narrow the variables one at a time. Log it with the reproduction rate and all logs, even if it is not 100% reproducible, because intermittent crashes still reach customers."},
    {'topic': "Real-Time Scenarios", 'skills': ['regression', 'smoke'], 'q': "The release is tomorrow and you do not have time to run full regression. What do you do?",
     'a': "Risk-based testing: run smoke first, then prioritise the areas changed in this release, critical customer flows (sign-in, playback, purchase) and areas with a history of defects. Communicate clearly what was and was not covered so the release decision is informed."},
    {'topic': "Real-Time Scenarios", 'skills': ['defects'], 'q': "You find a critical bug just before release. What do you do?",
     'a': "Reproduce it and confirm it on the release build. Log it with full evidence and mark it as a blocker. Immediately inform the dev lead and the release owner with the customer impact. Suggest options (fix, feature flag, known issue) but leave the go/no-go decision to the owners. Retest the fix plus nearby regression."},
    {'topic': "Real-Time Scenarios", 'skills': ['web', 'functional'], 'q': "How would you test a login page?",
     'a': "Valid and invalid credentials, empty fields, field boundaries, case sensitivity, password masking, lockout after failed attempts, forgot password flow, session timeout, remember-me, back button after logout, SQL injection or script input in fields, error message wording, keyboard and screen-reader accessibility, and API response codes behind the form."},

    # ---------------- Playwright ----------------
    {'topic': "Playwright Automation", 'skills': ['playwright'], 'q': "Why Playwright over Selenium?",
     'a': "Built-in auto-waiting and web-first assertions (fewer flaky waits), one API for Chromium, Firefox and WebKit, browser contexts for fast isolated sessions, network interception and mocking, trace viewer, codegen, and parallel execution in Playwright Test. Selenium has a larger ecosystem and more language bindings."},
    {'topic': "Playwright Automation", 'skills': ['playwright'], 'q': "What is auto-waiting?",
     'a': "Before an action like click, Playwright checks the element is attached, visible, stable, enabled and receiving events, and retries until a timeout. Assertions like expect(locator).to_have_text() also retry. So you rarely need sleeps. Hard-coded waits are a code smell."},
    {'topic': "Playwright Automation", 'skills': ['playwright'], 'q': "Which locator strategies do you prefer?",
     'a': "User-facing locators first: get_by_role, get_by_label, get_by_placeholder, get_by_text, then get_by_test_id when the team adds data-testid attributes. CSS next, XPath last. Chaining and filter(has_text=...) keep locators readable and resilient to layout changes."},
    {'topic': "Playwright Automation", 'skills': ['playwright'], 'q': "Explain Browser, BrowserContext and Page.",
     'a': "Browser is the launched browser process. BrowserContext is an isolated incognito-like session with its own cookies and storage, and is cheap to create (one per test). Page is a tab inside a context. Multiple contexts let you test two users interacting in the same test."},
    {'topic': "Playwright Automation", 'skills': ['playwright', 'pom', 'python'], 'q': "How do you implement the Page Object Model in Playwright with Python?",
     'a': "One class per page holding locators and actions, so tests read like user steps:\n\n```python\nclass LoginPage:\n    def __init__(self, page):\n        self.page = page\n        self.username = page.get_by_label(\"Username\")\n        self.password = page.get_by_label(\"Password\")\n        self.submit = page.get_by_role(\"button\", name=\"Sign in\")\n\n    def login(self, user, pwd):\n        self.username.fill(user)\n        self.password.fill(pwd)\n        self.submit.click()\n```\n\nTests call LoginPage(page).login(...) and assert with expect(). Locator changes then live in one place. [Describe where you used POM at {company} and the module you automated.]"},
    {'topic': "Playwright Automation", 'skills': ['playwright'], 'q': "How do you handle iframes, new tabs and alerts?",
     'a': "Iframes: page.frame_locator(\"#frame\").get_by_role(...). New tab: with context.expect_page() as new_page_info: click..., then new_page = new_page_info.value. Dialogs: page.on(\"dialog\", lambda d: d.accept()), registered before the action that triggers it."},
    {'topic': "Playwright Automation", 'skills': ['playwright', 'api'], 'q': "How do you mock or intercept network calls?",
     'a': "page.route(\"**/api/items\", handler), then route.fulfill(json=...) to mock, route.abort() to simulate failures, or route.continue_() to modify requests. Useful for testing error states and empty states without depending on the backend. page.expect_response() waits for and validates a real call."},
    {'topic': "Playwright Automation", 'skills': ['playwright'], 'q': "How do you avoid logging in before every test?",
     'a': "Log in once in a setup step and save context.storage_state(path=\"auth.json\"). Then create contexts with storage_state=\"auth.json\". This cuts run time and reduces flakiness from the login UI."},
    {'topic': "Playwright Automation", 'skills': ['playwright', 'framework'], 'q': "How do you debug and reduce flaky tests?",
     'a': "Use the trace viewer (trace on first retry), screenshots and video on failure, and headed or debug mode with PWDEBUG=1. Common fixes: replace sleeps with web-first assertions, use stable locators, isolate test data, avoid test order dependence, and mock unstable third-party calls. Retries are a safety net, not a fix."},
    {'topic': "Playwright Automation", 'skills': ['playwright', 'cicd'], 'q': "How do you run Playwright tests in parallel and in CI?",
     'a': "Playwright Test runs files in parallel across workers (--workers) and supports --shard=1/3 to split across CI machines. In Python, pytest-xdist gives parallelism. In CI: install browsers with playwright install --with-deps, run headless, publish the HTML report and traces as artifacts. My CI/CD experience is basic Jenkins exposure. Be honest about this level."},
    {'topic': "Playwright Automation", 'skills': ['playwright', 'api'], 'q': "Can Playwright do API testing?",
     'a': "Yes, through APIRequestContext (request fixture in TS, playwright.request.new_context() in Python). You can call endpoints directly to seed data or validate the backend, then verify the UI. That combines UI and API checks in one framework."},
    {'topic': "Playwright Automation", 'skills': ['playwright', 'typescript'], 'q': "What are fixtures in Playwright Test?",
     'a': "Fixtures provide setup and teardown to tests on demand, e.g. page, context and request are built in. You can extend test with custom fixtures, such as a loggedInPage or page objects, so tests only declare what they need. pytest-playwright gives the same idea through pytest fixtures."},

    # ---------------- JavaScript / TypeScript ----------------
    {'topic': "JavaScript / TypeScript", 'skills': ['javascript', 'typescript'], 'q': "var vs let vs const?",
     'a': "var is function-scoped and hoisted (initialised as undefined). let and const are block-scoped and in the temporal dead zone until declared. const cannot be reassigned, but objects it points to can still be mutated. Use const by default and let when you need to reassign."},
    {'topic': "JavaScript / TypeScript", 'skills': ['javascript'], 'q': "== vs ===?",
     'a': "== compares after type coercion (\"5\" == 5 is true). === compares value and type without coercion (\"5\" === 5 is false). Always use === in tests to avoid surprises."},
    {'topic': "JavaScript / TypeScript", 'skills': ['javascript', 'playwright'], 'q': "Explain Promises and async/await, and why every Playwright action is awaited.",
     'a': "A Promise represents a future result: pending, then fulfilled or rejected. async functions return Promises, and await pauses the function until the Promise settles. Playwright actions talk to the browser asynchronously, so a missing await lets the test continue before the click finishes. That causes flaky failures. Use try/catch for errors and Promise.all for parallel waits, e.g. waiting for a popup and clicking at the same time."},
    {'topic': "JavaScript / TypeScript", 'skills': ['javascript'], 'q': "What is a closure?",
     'a': "A function that remembers variables from the scope where it was created, even after that scope has finished. Example: function counter() { let n = 0; return () => ++n; }. Each call to the returned function increments the same n."},
    {'topic': "JavaScript / TypeScript", 'skills': ['javascript'], 'q': "Arrow functions vs normal functions?",
     'a': "Arrow functions are shorter and do not have their own this, arguments or prototype. They take this from the surrounding scope. That makes them good for callbacks, but they should not be used as object methods that need their own this."},
    {'topic': "JavaScript / TypeScript", 'skills': ['typescript'], 'q': "Why use TypeScript for test automation? Interface vs type?",
     'a': "Types catch mistakes before running (wrong argument, typo in a property) and give autocomplete for page objects and test data. An interface describes object shapes and can be extended or merged. A type alias can also express unions, intersections and primitives. For page-object data both work; teams usually pick one style."},
    {'topic': "JavaScript / TypeScript", 'skills': ['javascript'], 'q': "Coding: find duplicate values in an array.",
     'a': "```js\nfunction duplicates(arr) {\n  const seen = new Set(), dup = new Set();\n  for (const x of arr) (seen.has(x) ? dup : seen).add(x);\n  return [...dup];\n}\nduplicates([1, 2, 2, 3, 3, 3]); // [2, 3]\n```\nO(n) time using Sets. Also practise reverse a string, count characters, and the second largest number."},

    # ---------------- Python ----------------
    {'topic': "Python", 'skills': ['python'], 'q': "List vs tuple vs dict vs set?",
     'a': "List: ordered and mutable. Tuple: ordered and immutable (good for fixed records or dict keys). Dict: key-value mapping. Set: unordered unique values, good for de-duplication and fast lookups."},
    {'topic': "Python", 'skills': ['python', 'pytest'], 'q': "What are pytest fixtures and parametrize?",
     'a': "Fixtures provide reusable setup and teardown injected by name (scope: function, class, module, session). @pytest.mark.parametrize runs one test with many data sets. pytest-playwright provides page, context and browser fixtures. Only claim this if you have used pytest. If not, say you ran Playwright Python and are learning pytest."},
    {'topic': "Python", 'skills': ['python'], 'q': "Coding: count the occurrences of each character in a string.",
     'a': "```python\nfrom collections import Counter\nprint(Counter(\"banana\"))  # {'a': 3, 'n': 2, 'b': 1}\n```\nWithout imports: loop and use d[c] = d.get(c, 0) + 1."},

    # ---------------- API / Postman ----------------
    {'topic': "API Testing & Postman", 'skills': ['api', 'postman'], 'q': "Explain common HTTP status codes.",
     'a': "200 OK, 201 Created, 204 No Content, 400 Bad Request, 401 Unauthorized (not authenticated), 403 Forbidden (authenticated but not allowed), 404 Not Found, 409 Conflict, 422 Validation error, 429 Too Many Requests, 500 Internal Server Error, 502/503 upstream or unavailable."},
    {'topic': "API Testing & Postman", 'skills': ['api'], 'q': "GET vs POST vs PUT vs PATCH vs DELETE, and idempotency?",
     'a': "GET reads, POST creates, PUT replaces the full resource, PATCH updates part of it, and DELETE removes it. Idempotent means repeating the call gives the same result: GET, PUT and DELETE are idempotent. POST is not, because two POSTs can create two records."},
    {'topic': "API Testing & Postman", 'skills': ['api', 'postman'], 'q': "What do you validate in an API test?",
     'a': "Status code, response body values, schema and data types, headers (content-type, caching), response time, and error messages for negative cases. Also auth rules (401/403), boundary and invalid inputs, missing fields, and data consistency with the DB or UI."},
    {'topic': "API Testing & Postman", 'skills': ['postman'], 'q': "How do you chain requests in Postman?",
     'a': "Extract a value in the Tests or post-response script and store it, e.g. pm.environment.set(\"token\", pm.response.json().token). Then use {{token}} in the next request header. Environments switch base URLs and credentials between QA and staging."},
    {'topic': "API Testing & Postman", 'skills': ['postman'], 'q': "Write a Postman test script.",
     'a': "```js\npm.test(\"status is 200\", () => pm.response.to.have.status(200));\npm.test(\"has id\", () => {\n  const body = pm.response.json();\n  pm.expect(body.id).to.be.a(\"number\");\n});\npm.test(\"fast enough\", () => pm.expect(pm.response.responseTime).to.be.below(800));\n```"},
    {'topic': "API Testing & Postman", 'skills': ['postman', 'cicd'], 'q': "How do you run Postman collections in CI?",
     'a': "Use the Collection Runner locally, and Newman in CI: newman run collection.json -e qa.json -r cli,junit. The JUnit report is published in Jenkins. Only describe hands-on Newman use if you have actually done it."},
    {'topic': "API Testing & Postman", 'skills': ['api'], 'q': "Authentication types you have tested?",
     'a': "API key, Basic auth, Bearer tokens/JWT and OAuth 2.0 flows. Tests: valid token, expired token, missing token (401), and valid token without permission (403). [Mention only the types you have actually used.]"},

    # ---------------- SQL ----------------
    {'topic': "SQL", 'skills': ['sql'], 'q': "Explain the types of JOIN.",
     'a': "INNER JOIN returns only matching rows. LEFT JOIN returns all left rows plus matches (NULL if none). RIGHT JOIN is the reverse. FULL OUTER JOIN returns all rows from both sides. A self join joins a table to itself, e.g. employee and manager."},
    {'topic': "SQL", 'skills': ['sql'], 'q': "Find the second highest salary.",
     'a': "```sql\nSELECT MAX(salary) FROM employees\nWHERE salary < (SELECT MAX(salary) FROM employees);\n-- or\nSELECT DISTINCT salary FROM employees ORDER BY salary DESC LIMIT 1 OFFSET 1;\n```"},
    {'topic': "SQL", 'skills': ['sql'], 'q': "Find duplicate records.",
     'a': "```sql\nSELECT email, COUNT(*) FROM users\nGROUP BY email HAVING COUNT(*) > 1;\n```\nWHERE filters rows before grouping. HAVING filters groups after aggregation."},
    {'topic': "SQL", 'skills': ['sql', 'api'], 'q': "How do you use SQL in testing?",
     'a': "To verify that UI or API actions wrote the correct data, set up or clean test data, check constraints and edge cases, and investigate defects by checking what the backend actually stored."},

    # ---------------- ADB / devices ----------------
    {'topic': "ADB & Device Testing", 'skills': ['adb', 'devices', 'mobile'], 'q': "Which ADB commands do you use while testing?",
     'a': "adb devices (list devices), adb connect <ip>:5555 (network debugging, common for Fire TV), adb logcat / adb logcat -c / adb logcat *:E (errors only) / grep by tag, adb install -r app.apk, adb shell (dumpsys, pm list packages), adb shell screencap and screenrecord, and adb bugreport for full diagnostics."},
    {'topic': "ADB & Device Testing", 'skills': ['adb', 'defects'], 'q': "How do you read logs to find the cause of a crash?",
     'a': "Clear logs, reproduce, and capture logcat. Search for FATAL EXCEPTION, ANR, or the app package name around the timestamp. Note the exception type and the top of the stack trace, and attach the trimmed log to the bug. That helped developers fix device issues faster. [Give one real example in general terms.]"},

    # ---------------- Git / CI ----------------
    {'topic': "Git & CI/CD", 'skills': ['git'], 'q': "git fetch vs git pull, and merge vs rebase?",
     'a': "fetch downloads remote changes without changing your branch. pull = fetch + merge (or rebase). merge keeps history and adds a merge commit. rebase replays your commits on top for a linear history. Do not rebase shared branches. Typical flow: feature branch -> commit -> push -> pull request -> review -> merge."},
    {'topic': "Git & CI/CD", 'skills': ['jenkins', 'cicd'], 'q': "How would you add your test suite to a Jenkins pipeline?",
     'a': "A Jenkinsfile with stages: checkout -> install dependencies (pip install -r requirements.txt, playwright install --with-deps) -> run tests (pytest --junitxml=results.xml) -> publish the JUnit and HTML report and archive traces. Trigger on pull request or nightly. Say honestly that your Jenkins experience is basic."},

    # ---------------- Behavioural ----------------
    {'topic': "HR & Behavioural", 'skills': [], 'q': "Tell me about yourself.", 'dynamic': "intro"},
    {'topic': "HR & Behavioural", 'skills': [], 'q': "Why do you want to leave {company}?",
     'a': "Keep it positive and forward-looking: \"{company} gave me strong fundamentals in [the kind of testing you did there], and recognition for my work. I now want a role where automation is a bigger part of my day, especially Playwright and API automation, and where I can grow toward an SDET path faster.\" Never criticise your current employer."},
    {'topic': "HR & Behavioural", 'skills': [], 'q': "What is your biggest achievement?",
     'a': "Use STAR (Situation, Task, Action, Result). Candidates from your profile: {achievements}. [Explain the situation behind it and its measurable result. This is the answer interviewers remember, so prepare it well.]"},
    {'topic': "HR & Behavioural", 'skills': [], 'q': "Tell me about a disagreement with a developer.",
     'a': "STAR. Focus on data (logs, steps, customer impact), collaboration and outcome, not on winning. [Use a real case, e.g. a bug first rejected that you proved with logs.]"},
    {'topic': "HR & Behavioural", 'skills': [], 'q': "What are your salary expectations and notice period?", 'dynamic': "salary"},
]

ALWAYS_TOPICS = ['Manual Testing Fundamentals', 'Real-Time Scenarios', 'Playwright Automation', 'JavaScript / TypeScript', 'API Testing & Postman', 'HR & Behavioural']


def _tpl(obj, key):
    """`${obj.key}` in a template literal: missing -> 'undefined', null -> 'null'."""
    if not isinstance(obj, dict) or key not in obj:
        return 'undefined'
    return util.js_str(obj[key])


def _matched_kws(analysis):
    """(analysis.keywords && analysis.keywords.matched) || []"""
    k = analysis.get('keywords')
    m = k.get('matched') if _truthy(k) else k
    return m if _truthy(m) else []


def _sign(x):
    return (x > 0) - (x < 0)


# Questions for any field, built from the job title, your current role and your resume keywords.
def roleQuestions(profile, job, analysis):
    T = 'Role & Experience'
    role = profile.get('currentRole') if _truthy(profile.get('currentRole')) else 'your current role'
    role = util.js_str(role)
    allk = list(_matched_kws(analysis)) + list(profile.get('keywords') or [])
    low = [k.lower() for k in allk]
    kws = [k for i, k in enumerate(allk) if low.index(low[i]) == i][0:6]
    star = 'Answer with STAR: Situation (where/when), Task (what was needed), Action (what YOU did), Result (a number if possible).'
    title, company = _tpl(job, 'title'), _tpl(job, 'company')

    def q(question, a):
        return {'topic': T, 'skills': [], 'q': question, 'a': a}
    return [
        q(f'Walk me through your experience as {role}.', f'Pick the 2-3 parts of your {role} work closest to "{title}". For each, say what you did, for whom, and one result. [Use the points from your Experience section.]'),
        q(f'Why are you interested in this {title} role at {company}?', f"Link 2 things: what the role needs (read the description) and what you've already done. Mention one thing about {company} you looked up. Avoid salary as the reason."),
        *[q(f'Give an example of when you used {util.js_str(k)}.', f'{star} [Pick a real example from your resume that involves {util.js_str(k)}.]') for k in kws],
        q('Tell me about a difficult situation with a customer, colleague or student, and how you handled it.', f'{star} Focus on listening, staying calm and the outcome, not on who was wrong.'),
        q('How do you organise your work when you have several deadlines?', 'Explain how you list and prioritise tasks (urgent vs important), the tools you use (calendar, Excel, to-do list) and how you tell people early if something will be late. [Give a real week as an example.]'),
        q('What would you focus on in your first 30 days?', f"Learning the team, tools and processes, meeting the people you'll work with, and delivering one small, visible result. Tie it to what \"{title}\" needs."),
    ]


def dynamicAnswer(kind, profile, job, analysis):
    from . import fields
    title, company = _tpl(job, 'title'), _tpl(job, 'company')
    if kind == 'intro' and not fields.isQaProfile(profile):
        kws = _matched_kws(analysis)[0:4]
        cr, cc, et = profile.get('currentRole'), profile.get('currentCompany'), profile.get('experienceText')
        return (f"Template (60-90 seconds): \"I'm a {util.js_str(cr) if _truthy(cr) else '[your role]'}"
                f"{(' at ' + util.js_str(cc)) if _truthy(cc) else ''}"
                f"{(' with ' + util.js_str(et) + ' of experience') if _truthy(et) else ''}. "
                "[One line on your main responsibilities.] [One result you're proud of, with a number.] "
                f"{('For this ' + title + ' role, my experience with ' + joinList(kws) + ' is directly relevant. ') if len(kws) else ''}"
                f"I'm interested in {company} because [one specific reason].\"")
    if kind == 'intro':
        top = [s['label'] for s in analysis['skills']['strong'] if s['key'] not in ['devices', 'web', 'manual']][0:4]
        return (f"Template (60-90 seconds): \"I'm a {_tpl(profile, 'currentRole')} at {_tpl(profile, 'currentCompany')} "
                f"with {_tpl(profile, 'experienceText')} of experience in manual and automation testing. "
                "[Add one line on what you own, e.g. a component, a module or your automation framework.] "
                "[One result you're proud of, with a number.] "
                f"{('For this ' + title + ' role, my experience with ' + joinList(top) + ' is directly relevant. ') if len(top) else ''}"
                f"I'm looking to grow further in automation, which is why {company} interests me.\"")
    if kind == 'salary':
        s = profile.get('expectedSalary')
        if analysis.get('region') == 'UAE':
            return ("\"I'm open and negotiable for the right UAE opportunity; I'd like to understand the full package (base, housing, visa, flights, medical) first.\" "
                    f"Research the market rate on GulfTalent and Bayt salary pages before the call. Notice period: {_tpl(profile, 'noticePeriod')}.")
        return (f"\"I'm looking for {_tpl(s, 'indiaMinLPA')}-{_tpl(s, 'indiaMaxLPA')} LPA, and I'm flexible depending on the role and growth.\" "
                f"Notice period: {_tpl(profile, 'noticePeriod')}. If they need someone earlier, say you'll ask about early release, but do not promise it.")
    return ''


_RE_LEAVE_DEV = _js_re('leave|developer', 'i')
_RE_COMPANY = _js_re(r'\{company\}', 'g')
_RE_ACHIEVEMENTS = _js_re(r'\{achievements\}', 'g')


def _js_replace_all(rx, s, repl):
    """s.replace(/rx/g, repl) with a string replacement, including JavaScript's $$, $&, $` and $' patterns
    (rx has no capture groups, so $1 etc. stay literal)."""
    def sub(m):
        out, i, n = [], 0, len(repl)
        while i < n:
            ch = repl[i]
            if ch == '$' and i + 1 < n:
                d = repl[i + 1]
                if d == '$':
                    out.append('$'); i += 2; continue
                if d == '&':
                    out.append(m.group(0)); i += 2; continue
                if d == '`':
                    out.append(s[:m.start()]); i += 2; continue
                if d == "'":
                    out.append(s[m.end():]); i += 2; continue
            out.append(ch)
            i += 1
        return ''.join(out)
    return rx.sub(sub, s)


def buildInterviewPrep(profile, job, analysis, id):
    jdW = {i['key']: i['weight'] for i in analysis['skills']['items']}

    def relevance(qa):
        s = 0
        for k in qa['skills']:
            w = jdW.get(k)
            s = s + (w if _truthy(w) else 0)
        return s

    from . import fields
    qaProfile = fields.isQaProfile(profile)
    topics = {}
    # The technical bank is for QA / testing. Other fields get role questions built from the job and your resume.
    bank = BANK if qaProfile else [*roleQuestions(profile, job, analysis),
                                   *[q for q in BANK if q['topic'] == 'HR & Behavioural' and not _RE_LEAVE_DEV.search(q['q'])]]
    for qa in bank:
        topics.setdefault(qa['topic'], []).append(qa)

    def topicScore(t):
        s = 0
        for qa in topics[t]:
            s = s + relevance(qa)
        return s
    HR = 'HR & Behavioural'

    def tcmp(a, b):
        return (int(a == HR) - int(b == HR)) or (topicScore(b) - topicScore(a))
    chosen = sorted([t for t in topics.keys() if not qaProfile or t in ALWAYS_TOPICS or topicScore(t) > 0],
                    key=functools.cmp_to_key(lambda a, b: _sign(tcmp(a, b))))

    title, company = _tpl(job, 'title'), _tpl(job, 'company')
    L = []
    L += [f'# Interview prep - {title} at {company} ({util.js_str(id)})', '']
    L += ['Topics are ordered by what this job description emphasises. Questions most relevant to this JD are marked [JD]. Replace [bracketed] notes with real examples from your own work, and never invent projects or numbers.', '']
    L += ['Prep plan: day 1, the [JD] questions and coding. Day 2, scenarios and behavioural answers out loud. Day 3, a mock interview (ask a friend, or use Kiro).', '']

    for t in chosen:
        L += [f'## {t}', '']
        qs = sorted(topics[t], key=functools.cmp_to_key(lambda a, b: _sign(relevance(b) - relevance(a))))
        for i, qa in enumerate(qs):
            tag = ' [JD]' if relevance(qa) > 0 else ''
            L += [f"### {i + 1}. {qa['q']}{tag}", '']
            L += [dynamicAnswer(qa['dynamic'], profile, job, analysis) if _truthy(qa.get('dynamic')) else qa.get('a'), '']

    gaps = [*analysis['skills']['missingMust'], *[g for g in analysis['skills']['missingOther'] if not _truthy(g.get('altCovered'))]]
    if len(gaps):
        L += ['## Skill gaps - how to answer honestly', '']
        L += ['If asked about a skill you do not have, do not bluff. Say: "I haven\'t used X in production. I have used [closest skill you have], which covers [similar concept]. I\'ve started [only if true] ..." Interviewers usually value honesty plus a clear learning plan over a weak claim.', '']
        for g in gaps:
            L.append(f"- {util.js_str(g['label'])}{' (must-have in this JD)' if g['weight'] >= 2 else ''}: {GAP_ADVICE.get(g['key']) or 'Learn the basics before the interview.'}")
        L.append('')

    L += ['## Questions to ask them', '']
    L.append('- What does the current automation stack look like, and what share of testing is automated?')
    L.append('- How is QA involved in sprint planning and code review?')
    L.append('- What would success look like in the first 90 days?')
    L.append('- What are the next steps in the process, and the timeline?')
    # Personal details come only from the profile of whoever is using the app.
    company = profile.get('currentCompany') if _truthy(profile.get('currentCompany')) else 'your current company'
    achievements = _js_join([x for x in (profile.get('achievements') or []) if _truthy(x)], '; ') or '[add your achievements on the Profile tab]'
    out = _js_replace_all(_RE_COMPANY, _js_join(L, '\n'), util.js_str(company))
    return _js_replace_all(_RE_ACHIEVEMENTS, out, achievements) + '\n'
