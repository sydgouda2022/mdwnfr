/* A failed index write must roll back the document write. Recover the in-memory
   artwork in another tab while the original editor still has unsaved changes. */
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {chromium, webkit} from 'playwright';
import {exercise} from './engines.mjs';

async function openLibrary(context, errors) {
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('http://127.0.0.1:8123/', {waitUntil: 'domcontentloaded'});
  await page.waitForFunction(() => document.querySelector('#create-document')?.disabled === false,
    null, {timeout: 180000});
  return page;
}

async function savedDocuments(page) {
  return page.evaluate(async () => {
    const {list, load} = await import('/storage.js');
    return Promise.all((await list()).map(entry => load(entry.id)));
  });
}

for (const engine of [chromium, webkit]) {
  if (!exercise(engine)) continue;
  const phone = engine === chromium;
  const browser = await engine.launch({headless: true, args: phone ? ['--disable-dev-shm-usage'] : []});
  try {
    const context = await browser.newContext({
      viewport: phone ? {width: 390, height: 844} : {width: 1024, height: 768},
      acceptDownloads: true, serviceWorkers: 'block', isMobile: true, hasTouch: true
    });
    const errors = [];
    const editor = await openLibrary(context, errors);
    await editor.locator('#create-document').click();
    await editor.locator('#editor-screen').waitFor({state: 'visible'});
    const [original] = await savedDocuments(editor);
    assert.equal(original.items.length, 0);

    // Only this disposable tab fails. The transaction has already queued docs.put().
    await editor.evaluate(() => {
      const put = IDBObjectStore.prototype.put;
      IDBObjectStore.prototype.put = function (...args) {
        if (this.name === 'document-index' && this.transaction.objectStoreNames.contains('documents')) {
          throw new DOMException('Simulated full storage', 'QuotaExceededError');
        }
        return put.apply(this, args);
      };
    });
    await editor.locator('#format-toggle').click();
    await editor.locator('#insert-clipart').click();
    await editor.locator('#artwork-grid .artwork-choice').first().click();
    await editor.waitForFunction(() => !document.getElementById('insert-sheet-confirm')?.disabled,
      null, {timeout: 90000});
    await editor.locator('#insert-sheet-confirm').click();
    await editor.locator('#export-unsaved').waitFor({state: 'visible', timeout: 90000});
    assert.deepEqual(await savedDocuments(editor), [original]);
    const event = editor.waitForEvent('download');
    await editor.locator('#export-unsaved').click();
    const download = await event;
    assert.ok(download.suggestedFilename().endsWith('.mdwnfr'));
    const path = await download.path();
    const backup = JSON.parse(await readFile(path, 'utf8')).document;
    assert.equal(backup.revision, original.revision + 1);
    assert.equal(backup.items.length, 1);
    assert.ok(backup.items[0].asset_snapshot.data_url.startsWith('data:image/png'));

    const library = await openLibrary(context, errors);
    // Playwright's backing path is an extensionless UUID. Use the exported filename.
    await library.locator('#library-import-file').setInputFiles({name:download.suggestedFilename(),mimeType:'application/json',buffer:await readFile(path)});
    await library.locator('#library-input-ok').click();
    await library.waitForFunction(() => document.querySelectorAll('#doc-list .document-card').length === 2);
    const documents = await savedDocuments(library);
    assert.deepEqual(documents.find(doc => doc.id === original.id), original);
    const recovered = documents.find(doc => doc.id !== original.id);
    assert.deepEqual(recovered.items, backup.items);
    await library.locator('#doc-list .document-card').filter({hasText: recovered.name})
      .locator('.document-open').click();
    await library.locator('.paper .clipart-object img').first().waitFor({state: 'visible'});
    assert.deepEqual(errors, []);
    console.log('PASS', engine.name(), 'quota failure, atomic rollback, emergency download and reopen');
  } finally {
    await browser.close();
  }
}
