/**
 * Search that forgives spelling.
 *
 * Names arrive in every spelling their owners use — Ashutosh, Ashutos,
 * Asutosh — and a plain "contains" finds only the one typed. Each word of the
 * query must either appear inside the text or sit within a letter or two of
 * some word in it, so one spelling finds the others while short tokens
 * (an ID fragment, "IWT") still have to match exactly.
 */
const tolerance = (len) => (len >= 8 ? 2 : len >= 5 ? 1 : 0);

function editDistance(a, b) {
  if (a === b) return 0;
  if (!a.length) return b.length;
  if (!b.length) return a.length;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    const cur = [i];
    for (let j = 1; j <= b.length; j += 1) {
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    prev = cur;
  }
  return prev[b.length];
}

const norm = (v) => String(v ?? '').toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '');

/** True when every word of `query` is found (exactly or nearly) in any of `fields`. */
export function fuzzyMatch(query, fields) {
  const tokens = norm(query).split(/\s+/).filter(Boolean);
  if (!tokens.length) return true;
  const hay = fields.map(norm).filter(Boolean).join(' ');
  if (!hay) return false;
  const words = hay.split(/[^a-z0-9@.+-]+/).filter(Boolean);
  return tokens.every((t) => {
    if (hay.includes(t)) return true;
    const tol = tolerance(t.length);
    if (!tol) return false;
    return words.some((w) => Math.abs(w.length - t.length) <= tol && editDistance(t, w) <= tol);
  });
}
