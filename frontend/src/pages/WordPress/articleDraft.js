const PREFIX = 'tiesverse:article-recovery:v1';

export function articleRecoveryKey(userId, type, postId) {
  if (!userId || type !== 'posts') return null;
  return `${PREFIX}:${userId}:${postId || 'new'}`;
}

export function articleDraftFields(form) {
  return {
    title: form.title || '',
    content: form.content || '',
    excerpt: form.excerpt || '',
    status: form.status || 'draft',
    categories: Array.isArray(form.categories) ? form.categories : [],
    tags: Array.isArray(form.tags) ? form.tags : [],
    _tagNames: form._tagNames || '',
    featured_media: form.featured_media || 0,
  };
}

export function canAutoSaveDraft(post) {
  return !post.id || post.status === 'draft' || post.status === 'auto-draft';
}

export function readArticleRecovery(storage, key) {
  if (!storage || !key) return null;
  try {
    const saved = JSON.parse(storage.getItem(key) || 'null');
    return saved?.version === 1 && saved.form && typeof saved.form === 'object' ? saved : null;
  } catch {
    return null;
  }
}

export function writeArticleRecovery(storage, key, form, postId, authorChoice) {
  if (!storage || !key) return false;
  try {
    storage.setItem(key, JSON.stringify({
      version: 1,
      savedAt: Date.now(),
      postId: postId || null,
      authorChoice: authorChoice || '',
      form: articleDraftFields(form),
    }));
    return true;
  } catch {
    return false;
  }
}

export function clearArticleRecovery(storage, key) {
  if (!storage || !key) return;
  try { storage.removeItem(key); } catch { /* Storage may be disabled. */ }
}
