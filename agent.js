#!/usr/bin/env node
'use strict';
// Command-line interface. The main app is the web UI: double-click "Start Job Agent.bat" (or run: node server.js).
const core = require('./lib/core');
const { openTarget, copyToClipboard } = require('./lib/util');

function help() {
  console.log(`
Job Application Agent (CLI). For the app, run: node server.js

  node agent.js search                 Build and open job portal search links
  node agent.js analyze                Process JD text files in jobs/inbox
  node agent.js analyze --rebuild      Re-score all tracked jobs (after editing profile.json)
  node agent.js list [--all]           Ranked list of opportunities
  node agent.js show <ID>              Match analysis for a job
  node agent.js apply <ID> [--force]   Open apply page + resume, copy email, mark Applied
  node agent.js status <ID> <Status> [note]   Statuses: ${core.STATUSES.join(', ')}
  node agent.js prep <ID>              Generate interview prep
`);
}

function warnProfile() {
  const ph = core.profilePlaceholders(core.loadProfile());
  if (ph.length) console.log(`\n! profile.json still has ${ph.length} FILL_ME placeholder(s). Fill them in before applying.\n`);
}

function printList(all) {
  const rows = core.listJobs()
    .filter((r) => all || !['Skipped', 'Excluded', 'Withdrawn'].includes(r.Status))
    .sort((a, b) => Number(b['Match Score']) - Number(a['Match Score']));
  if (!rows.length) { console.log('\nNo jobs to show yet.'); return; }
  const cut = (s, n) => (String(s).length > n ? String(s).slice(0, n - 1) + '~' : String(s)).padEnd(n);
  console.log(`\n${cut('ID', 6)}${cut('Score', 7)}${cut('Status', 13)}${cut('Company', 22)}${cut('Title', 36)}${cut('Location', 18)}Exp`);
  console.log('-'.repeat(110));
  for (const r of rows) console.log(`${cut(r.ID, 6)}${cut(r['Match Score'], 7)}${cut(r.Status, 13)}${cut(r.Company, 22)}${cut(r['Job Title'], 36)}${cut(r.Location, 18)}${r['Experience Required']}`);
}

function main() {
  core.ensureDirs();
  const [cmd, ...args] = process.argv.slice(2);
  try {
    switch ((cmd || 'help').toLowerCase()) {
      case 'search': {
        const out = core.writeSearchPage();
        console.log(`Search links written: ${out}`);
        if (!args.includes('--no-open')) openTarget(out);
        return;
      }
      case 'analyze': {
        warnProfile();
        if (args.includes('--rebuild')) console.log(`Rebuilt ${core.rebuildAll()} job(s).`);
        for (const r of core.processInbox()) {
          console.log(r.ok ? `+ ${r.record.ID} ${r.record.Company} - ${r.record['Job Title']}: ${r.analysis.total}/100 ${r.analysis.verdict}` : `${r.duplicate ? '=' : 'x'} ${r.file}: ${r.error}`);
        }
        return printList(false);
      }
      case 'list': return printList(args.includes('--all'));
      case 'show': {
        const d = core.getJobDetails(args[0]);
        return console.log(d.analysisMd);
      }
      case 'apply': {
        const { record, email } = core.markApplied(args[0], args.includes('--force'));
        const copied = email && copyToClipboard(email);
        try { openTarget(core.resumeHtmlPath(record.ID)); } catch { /* excluded jobs have no resume */ }
        if (record['Application Link']) openTarget(record['Application Link']);
        console.log(`${record.ID} marked Applied on ${record['Application Date']}. Email ${copied ? 'copied to clipboard' : 'not copied'}.`);
        return;
      }
      case 'status': {
        const { record, prep } = core.setStatus(args[0], args[1], args.slice(2).join(' '));
        console.log(`${record.ID} -> ${record.Status}${prep ? `\nInterview prep: ${prep.file}` : ''}`);
        return;
      }
      case 'prep': return console.log(`Interview prep: ${core.generatePrep(args[0]).file}`);
      default: return help();
    }
  } catch (e) {
    console.error(`Error: ${e.message}`);
    process.exit(1);
  }
}

main();
