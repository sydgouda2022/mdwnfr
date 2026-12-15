import assert from 'node:assert/strict';
import {mkdtemp, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {execFileSync} from 'node:child_process';
import {chromium, webkit} from 'playwright';
import {exercise} from './engines.mjs';

// Use the real schema without involving the editor's automatic save queue.
const doc = JSON.parse(execFileSync('python', ['-c', [
  "import sys,json; sys.path.insert(0,'core')",
  "from mdwnfr.api import handle",
  "from mdwnfr.document import word,register",
  "d=handle({'method':'new'})['document']",
  "d['items']=[register(items=[word(['𓅓'])])]",
  "print(json.dumps(d))",
].join('\n')], {encoding:'utf8'}));

async function tab(context) {
  const page = await context.newPage();
  await page.route('**/qa-storage.html', route => route.fulfill({
    contentType:'text/html', body:'<!doctype html><title>Storage test</title>',
  }));
  await page.goto('http://127.0.0.1:8123/qa-storage.html');
  await page.evaluate(async () => { window.store = await import('/storage.js'); });
  return page;
}

for (const engine of [chromium, webkit]) {
  if (!exercise(engine)) continue;
  const profile = await mkdtemp(join(tmpdir(), 'mdwnfr-profile-'));
  const launch = () => engine.launchPersistentContext(profile, {headless:true, serviceWorkers:'block'});
  let context;
  try {
    context = await launch();
    const [first, second] = await Promise.all([tab(context), tab(context)]);
    await first.evaluate(d => window.store.save(d, null), doc);
    const copy = page => page.evaluate(id => window.store.load(id), doc.id);
    const [a, b] = await Promise.all([copy(first), copy(second)]);
    assert.deepEqual(a, doc);
    assert.deepEqual(b, doc);
    const winner = {...a, revision:a.revision+1, name:'Saved revision'};
    await first.evaluate(d => window.store.save(d, d.revision-1), winner);
    await assert.rejects(second.evaluate(d => window.store.save(
      {...d, revision:d.revision+2, name:'Stale overwrite'}, d.revision), b), /Another tab modified/);
    assert.deepEqual(await copy(second), winner);
    await context.close();
    context = await launch();
    const reopened = await tab(context);
    assert.deepEqual(await copy(reopened), winner);
    const index = await reopened.evaluate(() => window.store.list());
    assert.equal(index.length, 1);
    assert.equal(index[0].id, winner.id);
    assert.equal(index[0].revision, winner.revision);
    assert.equal(index[0].name, winner.name);
    console.log('PASS',engine.name(),'stale tab rejection and persistent document/index parity');
  } finally {
    await context?.close();
    await rm(profile, {recursive:true, force:true});
  }
}
