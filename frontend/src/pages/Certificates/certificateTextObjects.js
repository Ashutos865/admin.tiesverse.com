import { newCertificateElement } from './certificateUtils.js';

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
// Width of `text` in the element's font, in PDF points. Uses a 2D canvas; a
// caller (tests) may pass its own measurer(line, element) instead.
export const measureTextWidth = (text, element, measurer) => {
  const lines = textLines(text);
  const spacing = Number(element.letter_spacing) || 0;
  const widthOf = (line) => {
    if (!line) return 0;
    let base;
    if (measurer) base = measurer(line, element);
    else if (typeof document === 'undefined') base = line.length * (Number(element.font_size) || 24) * 0.55;
    else {
      if (!measureContext) measureContext = document.createElement('canvas').getContext('2d');
      measureContext.font = elementFontCss(element);
      base = measureContext.measureText(line).width;
    }
    return base + spacing * Math.max(0, line.length - 1);
  };
  return Math.max(...lines.map(widthOf), 0);
};

// Visible line box of a text object (what the person sees and grabs).
export const textLineBoxHeight = (element) => {
  const size = Number(element.font_size) || 24;
  const lineHeight = Number(element.line_height) || 1.2;
  return size * lineHeight * textLines(element.content).length;
};

// Stored box height: the line box, but never below the generator's floor.
export const derivedTextHeight = (element) => {
  const size = Number(element.font_size) || 24;
  const lines = textLines(element.content).length;
  const padding = (Number(element.padding_top) || 0) + (Number(element.padding_bottom) || 0);
  const lineBox = textLineBoxHeight(element);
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
  const needed = Math.max(
    minimumTextWidth(element, element.content, measurer),
    sampleText != null ? minimumTextWidth(element, sampleText, measurer) : 0,
  );
  const width = round2(Math.max(fitWidth ?? element.width ?? 0, needed));
  return {
    ...element,
    width,
    height: derivedTextHeight(element),
    x: round2(xFromAnchor(anchorX, width, element.text_align)),
    vertical_align: 'top',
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

// Properties that make up a text object's "look" — what "match style" copies.
export const TEXT_STYLE_KEYS = [
  'font_family', 'font_size', 'font_weight', 'font_style', 'is_bold', 'is_italic', 'is_underline',
  'is_strikethrough', 'text_color', 'text_opacity', 'text_align', 'line_height', 'letter_spacing',
];
