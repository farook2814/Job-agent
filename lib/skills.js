'use strict';
// Skill taxonomy used to read job descriptions.
// group = resume section; alt = family of interchangeable tools
// (if a JD says "Selenium or Playwright", knowing one covers the family).
const SKILLS = [
  { key: 'playwright', label: 'Playwright (Python)', group: 'Automation', alt: 'uitool', patterns: [/\bplaywright\b/i] },
  { key: 'selenium', label: 'Selenium WebDriver', group: 'Automation', alt: 'uitool', patterns: [/\bselenium\b/i, /\bwebdriver\b/i] },
  { key: 'cypress', label: 'Cypress', group: 'Automation', alt: 'uitool', patterns: [/\bcypress\b/i] },
  { key: 'appium', label: 'Appium', group: 'Automation', alt: 'mobiletool', patterns: [/\bappium\b/i] },
  { key: 'pom', label: 'Page Object Model (POM)', group: 'Automation', patterns: [/page[- ]object/i, /\bpom\b/i] },
  { key: 'framework', label: 'Automation framework development', group: 'Automation', patterns: [/\bframeworks?\b/i] },
  { key: 'bdd', label: 'Cucumber / BDD', group: 'Automation', alt: 'runner', patterns: [/\bcucumber\b/i, /\bbdd\b/i, /\bgherkin\b/i] },
  { key: 'testng', label: 'TestNG / JUnit', group: 'Automation', alt: 'runner', patterns: [/\btestng\b/i, /\bjunit\b/i] },
  { key: 'pytest', label: 'Pytest', group: 'Automation', alt: 'runner', patterns: [/\bpytest\b/i] },
  { key: 'jsrunner', label: 'Jest / Mocha', group: 'Automation', alt: 'runner', patterns: [/\bjest\b/i, /\bmocha\b/i] },

  { key: 'python', label: 'Python', group: 'Programming', alt: 'lang', patterns: [/\bpython\b/i] },
  { key: 'javascript', label: 'JavaScript', group: 'Programming', alt: 'lang', patterns: [/\bjavascript\b/i, /\bjs\b/i, /node\.?js/i] },
  { key: 'typescript', label: 'TypeScript', group: 'Programming', alt: 'lang', patterns: [/\btypescript\b/i] },
  { key: 'java', label: 'Java', group: 'Programming', alt: 'lang', patterns: [/\bjava\b/i] },
  { key: 'csharp', label: 'C# / .NET', group: 'Programming', alt: 'lang', patterns: [/c#/i, /\.net\b/i] },

  { key: 'api', label: 'API testing (REST)', group: 'API', patterns: [/\bapis?\b/i, /\brestful\b/i] },
  { key: 'postman', label: 'Postman', group: 'API', alt: 'apitool', patterns: [/\bpostman\b/i, /\bnewman\b/i] },
  { key: 'restassured', label: 'REST Assured', group: 'API', alt: 'apitool', patterns: [/rest[- ]?assured/i] },

  { key: 'manual', label: 'Manual testing', group: 'Testing', patterns: [/\bmanual\b/i] },
  { key: 'functional', label: 'Functional testing', group: 'Testing', patterns: [/\bfunctional\b/i] },
  { key: 'regression', label: 'Regression testing', group: 'Testing', patterns: [/\bregression\b/i] },
  { key: 'smoke', label: 'Smoke / sanity testing', group: 'Testing', patterns: [/\bsmoke\b/i, /\bsanity\b/i] },
  // "end-to-end recruitment / sales" is not testing: needs a testing word right after it.
  { key: 'e2e', label: 'End-to-end testing', group: 'Testing', patterns: [/end[- ]to[- ]end (?:\w+ )?(?:test|tests|testing|automation|scenarios?|flows?)\b/i, /\be2e\b/i] },
  { key: 'integration', label: 'Integration testing', group: 'Testing', patterns: [/integration test/i, /system integration/i, /integration,/i] },
  { key: 'testdesign', label: 'Test plans, scenarios & test cases', group: 'Testing', patterns: [/test ?cases?/i, /test scenarios?/i, /test plan/i, /test design/i, /test strateg/i] },
  { key: 'web', label: 'Web application testing', group: 'Testing', patterns: [/\bweb\b/i] },
  { key: 'mobile', label: 'Mobile / device testing', group: 'Testing', patterns: [/\bmobile\b/i, /\bandroid\b/i, /\bios\b/i] },
  { key: 'crossbrowser', label: 'Cross-browser testing', group: 'Testing', patterns: [/cross[- ]browser/i] },
  { key: 'performance', label: 'Performance testing (JMeter/k6)', group: 'Testing', patterns: [/\bjmeter\b/i, /performance testing/i, /load testing/i, /\bk6\b/i, /\bgatling\b/i] },
  { key: 'security', label: 'Security testing', group: 'Testing', patterns: [/security testing/i, /\bowasp\b/i, /penetration test/i] },
  { key: 'devices', label: 'Consumer devices & streaming (Fire TV, Alexa, OTT)', group: 'Domain', patterns: [/fire ?tv/i, /\balexa\b/i, /\bott\b/i, /streaming/i, /video playback/i, /smart ?tv/i, /\biot\b/i, /\bdevices?\b/i] },

  { key: 'sdlc', label: 'SDLC / STLC', group: 'Process', patterns: [/\bsdlc\b/i, /\bstlc\b/i, /(development|testing) life ?cycle/i] },
  { key: 'defects', label: 'Bug reporting & defect lifecycle', group: 'Process', patterns: [/\bbugs?\b/i, /\bdefects?\b/i] },
  { key: 'agile', label: 'Agile / Scrum', group: 'Process', patterns: [/\bagile\b/i, /\bscrum\b/i] },

  { key: 'jira', label: 'Jira', group: 'Tools', alt: 'tracker', patterns: [/\bjira\b/i] },
  { key: 'sql', label: 'SQL', group: 'Tools', patterns: [/\bsql\b/i, /\bmysql\b/i, /postgres/i, /\boracle\b/i, /\bdatabases?\b/i] },
  { key: 'adb', label: 'ADB logs / logcat', group: 'Tools', patterns: [/\badb\b/i, /logcat/i] },
  { key: 'git', label: 'Git / GitHub', group: 'Tools', patterns: [/\bgit\b/i, /github/i, /gitlab/i, /bitbucket/i] },
  { key: 'cloudgrid', label: 'BrowserStack / Sauce Labs', group: 'Tools', patterns: [/browserstack/i, /sauce ?labs/i, /lambdatest/i] },
  { key: 'genai', label: 'GenAI tools', group: 'Tools', patterns: [/gen ?ai\b/i, /generative ai/i, /\bllms?\b/i] },

  // A "sales pipeline" is not CI/CD: only build / deployment / CI pipelines count.
  { key: 'cicd', label: 'CI/CD', group: 'DevOps', patterns: [/ci\s*\/\s*cd/i, /continuous (integration|delivery|deployment)/i, /\b(ci|cd|build|deployment|release|jenkins|azure devops|gitlab|github actions)\s+pipelines?\b/i] },
  { key: 'jenkins', label: 'Jenkins', group: 'DevOps', alt: 'ci', patterns: [/\bjenkins\b/i] },
  { key: 'ghactions', label: 'GitHub Actions', group: 'DevOps', alt: 'ci', patterns: [/github actions/i] },
  { key: 'docker', label: 'Docker / Kubernetes', group: 'DevOps', patterns: [/\bdocker\b/i, /kubernetes/i, /\bk8s\b/i] },
  { key: 'cloud', label: 'Cloud (AWS / Azure / GCP)', group: 'DevOps', patterns: [/\baws\b/i, /\bazure\b/i, /\bgcp\b/i] },

  { key: 'istqb', label: 'ISTQB certification', group: 'Certification', patterns: [/istqb/i] },
];

const BY_KEY = Object.fromEntries(SKILLS.map((s) => [s.key, s]));

// How to close common gaps quickly - honest, practical guidance.
const GAP_ADVICE = {
  selenium: 'Concepts carry over from Playwright (locators, waits, POM). 3-4 evenings with Selenium + Python on a demo site is enough to discuss it honestly.',
  java: 'Many Java-stack QA roles still accept Python/JS automation. Learning core Java (OOP, collections) takes 2-3 weeks; until then, apply only where Java is optional.',
  restassured: 'REST Assured needs Java. Lead with your Postman API testing; mention you can automate APIs with Playwright request context or Python requests.',
  cypress: 'Very close to Playwright JS/TS. A weekend building a small Cypress suite lets you talk about it credibly.',
  appium: 'Your device testing helps, but Appium is a separate skill. Learn basic Appium + Android emulator before claiming it.',
  performance: 'Do a short JMeter tutorial (thread groups, assertions, reports). Mention it as "learning", not experience.',
  pytest: 'If you already run Playwright Python with pytest-playwright, set pytest to "strong" in profile.json. If not, learn fixtures/markers/parametrize - 2-3 days.',
  testng: 'Java test runner. Only relevant if you take up Java.',
  bdd: 'Cucumber/Gherkin basics take 1-2 days; pytest-bdd or playwright-bdd lets you show it with your current stack.',
  cloudgrid: 'BrowserStack/Sauce Labs have free trials. Running your Playwright suite on one takes an afternoon.',
  crossbrowser: 'Playwright runs Chromium, Firefox and WebKit out of the box. If you have done this, set crossbrowser to "working".',
  docker: 'Learn to run Playwright tests in the official mcr.microsoft.com/playwright Docker image - one day of practice.',
  cloud: 'Learn the basics of one cloud (e.g. running tests in AWS or Azure pipelines), and do not claim cloud skills you have not used.',
  ghactions: 'Add a GitHub Actions workflow running your Playwright suite to a public repo - about one afternoon, and a good portfolio item.',
  cicd: 'Build one Jenkins or GitHub Actions pipeline that runs your tests and publishes a report.',
  jenkins: 'Build one Jenkins pipeline that runs your tests and publishes a report.',
  istqb: 'ISTQB Foundation (CTFL) can be done in 2-4 weeks of study. Useful for UAE roles in particular.',
  csharp: 'Likely a hard requirement for .NET shops. Usually better to skip these roles.',
  integration: 'You probably already do this as part of E2E/module testing. If true, set integration to "working".',
  security: 'Learn OWASP Top 10 basics before claiming any security testing.',
  genai: 'Being able to discuss using AI tools for test-case generation is a quick win, but only claim what you have actually used.',
};

module.exports = { SKILLS, BY_KEY, GAP_ADVICE };
