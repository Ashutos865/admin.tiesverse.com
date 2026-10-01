import test from 'node:test';
import assert from 'node:assert/strict';
import {
  articleDraftFields, articleRecoveryKey, canAutoSaveDraft,
  clearArticleRecovery, readArticleRecovery, writeArticleRecovery,
} from './articleDraft.js';

function memoryStorage() {
  const entries = new Map();
  return {
    getItem: (key) => entries.get(key) || null,
    setItem: (key, value) => entries.set(key, value),
    removeItem: (key) => entries.delete(key),
  };
}

test('recovery is scoped to the signed-in author and article', () => {
  const storage = memoryStorage();
  const key = articleRecoveryKey(8, 'posts', 42);
  assert.notEqual(key, articleRecoveryKey(9, 'posts', 42));
  assert.notEqual(key, articleRecoveryKey(8, 'posts', 43));
  assert.equal(articleRecoveryKey(8, 'pages', 42), null);
  assert.equal(writeArticleRecovery(storage, key, { title: 'A', content: '<p>Words</p>', categories: [2], _tagNames: 'news' }, 42, '5'), true);
  assert.deepEqual(readArticleRecovery(storage, key).form, {
    title: 'A', content: '<p>Words</p>', excerpt: '', status: 'draft',
    categories: [2], tags: [], _tagNames: 'news', featured_media: 0,
  });
  assert.equal(readArticleRecovery(storage, key).authorChoice, '5');
  assert.equal(readArticleRecovery(storage, articleRecoveryKey(9, 'posts', 42)), null);
  clearArticleRecovery(storage, key);
  assert.equal(readArticleRecovery(storage, key), null);
});

test('only new or existing WordPress drafts are server-autosaved', () => {
  assert.equal(canAutoSaveDraft({}), true);
  assert.equal(canAutoSaveDraft({ id: 1, status: 'draft' }), true);
  assert.equal(canAutoSaveDraft({ id: 1, status: 'publish' }), false);
  assert.equal(canAutoSaveDraft({ id: 1, status: 'private' }), false);
  assert.equal(canAutoSaveDraft({ id: 1, status: 'pending' }), false);
});

test('invalid or blocked browser storage never crashes the editor', () => {
  const storage = memoryStorage();
  storage.setItem('broken', '{');
  assert.equal(readArticleRecovery(storage, 'broken'), null);
  assert.equal(readArticleRecovery(null, 'broken'), null);
  assert.equal(writeArticleRecovery(null, 'broken', {}, null, ''), false);
  assert.equal(writeArticleRecovery({ setItem() { throw new Error('quota'); } }, 'broken', {}, null, ''), false);
  assert.deepEqual(articleDraftFields({ title: 'A' }).categories, []);
});
