import { fillCertificateVariables, newCertificateElement } from './certificateUtils.js';

// ── Text objects (the Google Slides model) ───────────────────────────────────
// A text element is not a box the person sizes; it is the text itself. The
// editor keeps the stored x/y/width/height fields (every renderer reads them)
// but DERIVES them from the text: the line box is font_size × line_height per
// line, the width is the measured text (or a wider "fit width" the person
// dragged out for names that vary), and x follows the anchor + alignment.
//
// The stored height is deliberately taller than the visible line box: the
// external generator's text engine (webinar certificates) draws NOTHING when a
// box is shorter than about 1.7 × the font size (measured 6 Sep 2026 at 12, 28
// and 48 pt on a throwaway template). Every renderer is top-anchored for
// vertical_align 'top', so the extra height below the line is invisible.
export const GENERATOR_MIN_HEIGHT_RATIO = 2;
export const TEXT_MIN_FONT = 6;
export const TEXT_MAX_FONT = 300;
// Room added to the measured width so a renderer whose font metrics run a
// little wider than the browser's (the generator wraps + halves the font when a
// line does not fit) never wraps a line the editor showed on one line.
const WIDTH_HEADROOM = 1.08;
const WIDTH_PADDING = 6;

const round2 = (value) => Math.round(value * 100) / 100;

export const isQrElement = (element) => /\{\{\s*qr\s*\}\}/i.test(String(element?.content || ''));
export const isTextObject = (element) => element?.element_type === 'text' && !isQrElement(element);

export const textLines = (content) => String(content ?? '').split('\n');

// The CSS font string the canvas overlay uses — measurement must use the same.
export const elementFontCss = (element, scale = 1) => {
  const style = element.is_italic || element.font_style === 'italic' ? 'italic' : 'normal';
  const weight = element.is_bold ? 700 : (element.font_weight || 400);
  const size = Math.max(1, Number(element.font_size) || 24) * scale;
  return `${style} ${weight} ${size}px "${element.font_family || 'Helvetica'}"`;
};

let measureContext = null;
// Width of one fragment in the element's font (bold or not), in PDF points.
// Uses a 2D canvas; a caller (tests) may pass its own measurer(fragment, element).
const fragmentWidth = (fragment, element, bold, measurer) => {
  if (!fragment) return 0;
  const styled = bold ? { ...element, is_bold: true } : element;
  if (measurer) return measurer(fragment, styled);
  if (typeof document === 'undefined') return fragment.length * (Number(element.font_size) || 24) * 0.55;
  if (!measureContext) measureContext = document.createElement('canvas').getContext('2d');
  measureContext.font = elementFontCss(styled);
  return measureContext.measureText(fragment).width;
};

// [{ text, bold }] for text with **bold** markers.
export const runsOf = (text) => {
  const out = [];
  const re = /\*\*(.+?)\*\*/gs;
  let pos = 0;
  let m;
  const s = String(text ?? '');
  while ((m = re.exec(s))) {
    if (m.index > pos) out.push({ text: s.slice(pos, m.index), bold: false });
    out.push({ text: m[1], bold: true });
    pos = m.index + m[0].length;
  }
  if (pos < s.length) out.push({ text: s.slice(pos), bold: false });
  return out.length ? out : [{ text: '', bold: false }];
};

const lineWidth = (line, element, measurer) => {
  const spacing = Number(element.letter_spacing) || 0;
  let total = 0;
  let n = 0;
  line.forEach((run) => { total += fragmentWidth(run.text, element, run.bold, measurer); n += run.text.length; });
  return total + spacing * Math.max(0, n - 1);
};

// Break `text` into lines of runs that fit `width` (words, then characters
// for a word wider than the line); explicit newlines are kept. Mirrors
// config/certificate_text.wrap_lines.
export const wrapLines = (text, width, element, measurer) => {
  const spacing = Number(element.letter_spacing) || 0;
  const w = (frag, bold) => (frag ? fragmentWidth(frag, element, bold, measurer) + spacing * Math.max(0, frag.length - 1) : 0);
  const lines = [];
  String(text ?? '').split('\n').forEach((para) => {
    const tokens = [];
    runsOf(para).forEach((run) => (run.text.match(/[^ \t]+|[ \t]+/g) || []).forEach((piece) => tokens.push({ text: piece, bold: run.bold })));
    let current = [];
    let currentW = 0;
    tokens.forEach((tok) => {
      const pw = w(tok.text, tok.bold);
      if (/^[ \t]+$/.test(tok.text)) { if (current.length) { current.push(tok); currentW += pw; } return; }
      if (current.length && currentW + pw > width + 0.01) {
        while (current.length && /^[ \t]+$/.test(current[current.length - 1].text)) current.pop();
        lines.push(current); current = []; currentW = 0;
      }
      if (pw > width + 0.01 && !current.length) {
        let chunk = '';
        for (const ch of tok.text) {
          if (w(chunk + ch, tok.bold) > width && chunk) { lines.push([{ text: chunk, bold: tok.bold }]); chunk = ''; }
          chunk += ch;
        }
        current = [{ text: chunk, bold: tok.bold }]; currentW = w(chunk, tok.bold);
        return;
      }
      current.push(tok); currentW += pw;
    });
    while (current.length && /^[ \t]+$/.test(current[current.length - 1].text)) current.pop();
    lines.push(current);
  });
  return lines.map((line) => line.reduce((acc, run) => {
    if (acc.length && acc[acc.length - 1].bold === run.bold) acc[acc.length - 1] = { text: acc[acc.length - 1].text + run.text, bold: run.bold };
    else acc.push({ ...run });
    return acc;
  }, []));
};

// The lines a text object shows for `text`: wrapped at its width when it is
// a paragraph (wrap), else split at explicit newlines only.
export const layoutLines = (element, text, measurer) => {
  const padding = (Number(element.padding_left) || 0) + (Number(element.padding_right) || 0);
  if (element.wrap) return wrapLines(text, Math.max(1, (Number(element.width) || 0) - padding), element, measurer);
  return textLines(text).map((line) => runsOf(line));
};

// Width of `text` in the element's font, in PDF points (widest line, bold runs honoured).
export const measureTextWidth = (text, element, measurer) => Math.max(
  ...textLines(text).map((line) => lineWidth(runsOf(line), element, measurer)), 0,
);

// How many lines the object shows (wrapped when it is a paragraph).
export const lineCount = (element, text, measurer) => layoutLines(element, text ?? element.content, measurer).length;

// Visible line box of a text object (what the person sees and grabs).
export const textLineBoxHeight = (element, text, measurer) => {
  const size = Number(element.font_size) || 24;
  const lineHeight = Number(element.line_height) || 1.2;
  return size * lineHeight * lineCount(element, text, measurer);
};

// Stored box height: the line box, but never below the generator's floor.
export const derivedTextHeight = (element, text, measurer) => {
  const size = Number(element.font_size) || 24;
  const lines = lineCount(element, text, measurer);
  const padding = (Number(element.padding_top) || 0) + (Number(element.padding_bottom) || 0);
  const lineBox = textLineBoxHeight(element, text, measurer);
  const floor = size * GENERATOR_MIN_HEIGHT_RATIO + (lines - 1) * size * (Number(element.line_height) || 1.2);
  return round2(Math.max(lineBox, floor) + padding);
};

// Where the text is anchored horizontally: its left edge, centre or right edge.
export const textAnchorX = (element) => {
  if (element.text_align === 'center') return element.x + element.width / 2;
  if (element.text_align === 'right') return element.x + element.width;
  return element.x;
};

export const xFromAnchor = (anchorX, width, align) => {
  if (align === 'center') return anchorX - width / 2;
  if (align === 'right') return anchorX - width;
  return anchorX;
};

// The narrowest stored width that shows `text` on one line in every renderer.
export const minimumTextWidth = (element, text, measurer) => {
  const padding = (Number(element.padding_left) || 0) + (Number(element.padding_right) || 0);
  return Math.ceil(measureTextWidth(text, element, measurer) * WIDTH_HEADROOM + WIDTH_PADDING + padding);
};

// Re-derive the stored box of a text object from its text, keeping its anchor.
//   fitWidth:   the width the person dragged out (defaults to the stored width)
//   sampleText: what will actually be rendered (variables filled) — the box is
//               never narrower than the longer of content and sample.
export const layoutTextObject = (element, { fitWidth, sampleText, measurer } = {}) => {
  if (!isTextObject(element)) return element;
  const anchorX = textAnchorX(element);
  // A paragraph (wrap) keeps the width it was given: text breaks inside it
  // and the object grows downward instead. A one-line object grows to fit.
  const needed = element.wrap ? 24 : Math.max(
    minimumTextWidth(element, element.content, measurer),
    sampleText != null ? minimumTextWidth(element, sampleText, measurer) : 0,
  );
  const width = round2(Math.max(fitWidth ?? element.width ?? 0, needed));
  const sized = { ...element, width };
  return {
    ...sized,
    height: derivedTextHeight(sized, undefined, measurer),
    x: round2(xFromAnchor(anchorX, width, element.text_align)),
    vertical_align: element.wrap ? (element.vertical_align || 'top') : 'top',
    clip_overflow: false,
  };
};

// An element saved by the old box editor: keep the text exactly where it was
// drawn (its line box may have sat in the middle or bottom of a taller box).
export const adoptTextObject = (element, options = {}) => {
  if (!isTextObject(element)) return element;
  const lineBox = textLineBoxHeight(element);
  const padTop = Number(element.padding_top) || 0;
  const padBottom = Number(element.padding_bottom) || 0;
  const inner = Math.max(0, (Number(element.height) || 0) - padTop - padBottom);
  let lineTop = 0;
  if (element.vertical_align === 'middle') lineTop = Math.max(0, (inner - lineBox) / 2);
  else if (element.vertical_align === 'bottom') lineTop = Math.max(0, inner - lineBox);
  return layoutTextObject({ ...element, y: round2(element.y + lineTop) }, options);
};

// Scale a text object: the font (and the fit width, letter spacing) change
// proportionally and the derived box follows. Position is left to the caller.
export const scaleTextObject = (element, factor, options = {}) => {
  const current = Number(element.font_size) || 24;
  const size = Math.min(TEXT_MAX_FONT, Math.max(TEXT_MIN_FONT, current * factor));
  const applied = size / current;
  return layoutTextObject({
    ...element,
    font_size: Math.round(size * 10) / 10,
    letter_spacing: round2((Number(element.letter_spacing) || 0) * applied),
  }, { ...options, fitWidth: (Number(element.width) || 0) * applied });
};

// The one-line fit rule the campaign renderer applies (overlay_values): shrink
// in 0.5 pt steps until the text fits the box, never below 7 pt.
export const fittedFontSize = (element, text, measurer) => {
  const padding = (Number(element.padding_left) || 0) + (Number(element.padding_right) || 0);
  const inner = Math.max(0, (Number(element.width) || 0) - padding);
  let size = Number(element.font_size) || 24;
  if (!inner || !text) return size;
  if (element.wrap) {
    // A paragraph wraps instead of shrinking; it only shrinks past its
    // "most lines" limit (0 = no limit).
    const max = Number(element.max_lines) || 0;
    if (!max) return size;
    while (size > 7 && lineCount({ ...element, font_size: size }, text, measurer) > max) size -= 0.5;
    return size;
  }
  while (size > 7 && measureTextWidth(text, { ...element, font_size: size }, measurer) > inner) size -= 0.5;
  return size;
};

export const newQrElement = (pageNumber, zIndex, size = 90) => ({
  ...newCertificateElement(pageNumber, zIndex, 'qr'),
  content: '{{qr}}',
  width: size,
  height: size,
  font_size: 8,
  text_align: 'center',
  vertical_align: 'middle',
  clip_overflow: false,
});

// Where the browser puts a glyph baseline inside a CSS line box versus where
// the PDF renderer puts it. The renderer's rule (overlay_values): baseline =
// line top + (line_h − fs) / 2 + 0.80 × fs. CSS: line top + half-leading +
// ascent, with half-leading = (line_h − (ascent + descent)) / 2. The
// difference, in points, is what the preview shifts its text by so that the
// studio shows the exact line the PDF will carry. Metrics come from the real
// (loaded) font; cached per font string.
const metricsCache = new Map();
export const fontMetrics = (element) => {
  if (typeof document === 'undefined') return { ascent: 0.905, descent: 0.212 };
  const key = elementFontCss({ ...element, font_size: 100 });
  if (metricsCache.has(key)) return metricsCache.get(key);
  if (!measureContext) measureContext = document.createElement('canvas').getContext('2d');
  measureContext.font = key;
  const m = measureContext.measureText('Hgjy');
  const ascent = (m.fontBoundingBoxAscent || 90.5) / 100;
  const descent = (m.fontBoundingBoxDescent || 21.2) / 100;
  const out = { ascent, descent };
  metricsCache.set(key, out);
  return out;
};

export const baselineShift = (element) => {
  const size = Number(element.font_size) || 24;
  const { ascent, descent } = fontMetrics(element);
  return 0.3 * size - ((ascent - descent) / 2) * size;
};

// Below this size a name on a certificate stops looking like a name.
export const FIT_WARN_PT = 10;

// Run every row through the fit rule the renderer applies (shrink in 0.5 pt
// steps to a 7 pt floor) and report what would shrink, and what would shrink
// below FIT_WARN_PT, before a single PDF is made.
export const fitReportFor = (template, rows) => {
  const elements = (template?.text_elements || []).filter((e) => isTextObject(e) && /\{\{/.test(String(e.content || '')));
  const variables = template?.variables || [];
  const findings = [];
  rows.forEach((row, index) => {
    const data = Object.fromEntries(Object.entries(row || {}).map(([k, v]) => [String(k).toLowerCase(), v]));
    elements.forEach((element) => {
      const text = fillCertificateVariables(element.content, data, variables);
      if (!text.trim()) return;
      const fitted = fittedFontSize(element, text);
      if (fitted < element.font_size) {
        findings.push({ index, text, from: element.font_size, to: fitted, bad: fitted < FIT_WARN_PT, element });
      }
    });
  });
  return {
    total: rows.length,
    shrunk: new Set(findings.map((f) => f.index)).size,
    bad: new Set(findings.filter((f) => f.bad).map((f) => f.index)).size,
    findings: findings.sort((a, b) => a.to - b.to),
  };
};

// Properties that make up a text object's "look" — what "match style" copies.
export const TEXT_STYLE_KEYS = [
  'font_family', 'font_size', 'font_weight', 'font_style', 'is_bold', 'is_italic', 'is_underline',
  'is_strikethrough', 'text_color', 'text_opacity', 'text_align', 'line_height', 'letter_spacing',
];
