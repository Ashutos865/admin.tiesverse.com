import { Component, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { Document, Page, pdfjs } from 'react-pdf';
import 'react-pdf/dist/Page/AnnotationLayer.css';
import 'react-pdf/dist/Page/TextLayer.css';
import {
  AlignCenter,
  AlignLeft,
  AlignRight,
  AlignCenterVertical,
  AlignEndHorizontal,
  AlignHorizontalJustifyCenter,
  AlignStartHorizontal,
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  Bold,
  Braces,
  Copy,
  FileImage,
  Italic,
  Link2,
  LoaderCircle,
  Lock,
  Minus,
  Plus,
  QrCode,
  Save,
  Sparkles,
  Trash2,
  Type,
  Unlock,
  Upload,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import {
  certificatePdfSource,
  fetchCertificateAssetBuffer,
  getCertificateTemplate,
  listCertificateFonts,
  saveCertificateLayout,
  updateCertificatePages,
  uploadCertificateFont,
} from './certificateApi';
import {
  fillCertificateVariables,
  mergeCertificateVariables,
  newCertificateElement,
  newCertificateVariable,
  normalizeCertificateElement,
  stampParagraph,
  normalizeVariableName,
} from './certificateUtils';
import {
  TEXT_MAX_FONT,
  TEXT_MIN_FONT,
  TEXT_STYLE_KEYS,
  adoptTextObject,
  baselineShift,
  fittedFontSize,
  isQrElement,
  isTextObject,
  layoutLines,
  layoutTextObject,
  lineCount,
  minimumTextWidth,
  newQrElement,
  scaleTextObject,
  textAnchorX,
  textLineBoxHeight,
  xFromAnchor,
} from './certificateTextObjects';
import './Certificates.css';

// Cache-buster (?v=2): the worker .mjs was previously cached `immutable` with a
// wrong MIME type, so a plain refresh won't re-fetch it. A new query key forces
// browsers to fetch it fresh (nginx now serves .mjs as application/javascript).
pdfjs.GlobalWorkerOptions.workerSrc = `${new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString()}?v=2`;

const numberValue = (value, fallback = 0) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
const round1 = (value) => Math.round(value * 10) / 10;

// Distance (in PDF points) within which a dragged object jumps onto a guide.
const SNAP_PT = 5;
// Where "align to the page edge" puts text.
const PAGE_MARGIN = 40;

// The height of the thing the person sees and grabs. For a text object that is
// its line box, not the (taller) stored box the renderers are given.
const visibleHeight = (element) => (isTextObject(element) ? textLineBoxHeight(element) : element.height);

const isTypingTarget = (target) => {
  if (!target || !(target instanceof Element)) return false;
  if (target.isContentEditable) return true;
  return ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName);
};

class CertificatePdfBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error) {
    this.props.onError?.(error);
  }

  render() {
    if (this.state.hasError) return this.props.fallback;
    return this.props.children;
  }
}

const CertificateEditor = () => {
  const { id } = useParams();
  const navigate = useNavigate();
  const imageInput = useRef(null);
  const fontInput = useRef(null);
  const canvasRef = useRef(null);
  const editableRef = useRef(null);
  const [template, setTemplate] = useState(null);
  const [elements, setElements] = useState([]);
  const [variables, setVariables] = useState([]);
  const [fonts, setFonts] = useState([{ family: 'Helvetica' }, { family: 'Times New Roman' }, { family: 'Courier' }]);
  const [selectedId, setSelectedId] = useState('');
  const [editingId, setEditingId] = useState('');
  const [placing, setPlacing] = useState('');
  const [guides, setGuides] = useState(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [zoom, setZoom] = useState(0.85);
  const [preview, setPreview] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [pdfError, setPdfError] = useState('');
  const [panel, setPanel] = useState('format');

  useEffect(() => {
    Promise.all([getCertificateTemplate(id), listCertificateFonts().catch(() => [])])
      .then(([data, remoteFonts]) => {
        // Elements saved by the old box editor become text objects here: the
        // text keeps its drawn position, the box around it is derived from now on.
        const normalized = (data.text_elements || []).map(normalizeCertificateElement).map((element) => adoptTextObject(element));
        setPdfError('');
        setTemplate(data);
        setElements(normalized);
        setVariables(mergeCertificateVariables(data.variables || [], normalized));
        if (remoteFonts.length) setFonts(remoteFonts);
      })
      .catch((caught) => setError(caught?.message || 'Could not load template.'));
  }, [id]);

  // Uploaded fonts live on the generator. Load them into the browser so the
  // canvas shows the real face and measures text with the real metrics.
  useEffect(() => {
    if (typeof FontFace === 'undefined' || !document.fonts) return;
    const custom = fonts.filter((font) => font.file_url && !document.fonts.check(`12px "${font.family}"`));
    if (!custom.length) return;
    let cancelled = false;
    Promise.allSettled(custom.map(async (font) => {
      const buffer = await fetchCertificateAssetBuffer(font.file_url);
      const face = new FontFace(font.family, buffer);
      await face.load();
      document.fonts.add(face);
    })).then(() => {
      if (cancelled) return;
      // With the real faces in, measured widths change: lay every text out again.
      setElements((current) => current.map((element) => layoutTextObject(element)));
    });
    return () => { cancelled = true; };
  }, [fonts]);

  const selected = elements.find((element) => element.id === selectedId) || null;
  const templateId = template?.id || '';
  const page = template?.pages?.find((item) => item.page_number === currentPage) || template?.pages?.[0];
  const pageWidth = page?.width || 842;
  const pageHeight = page?.height || 595;
  const effectiveVariables = useMemo(
    () => mergeCertificateVariables(variables, elements),
    [variables, elements],
  );
  const sampleData = useMemo(() => Object.fromEntries(effectiveVariables.map((variable) => [
    variable.name,
    variable.sample_value || variable.default_value || variable.label || variable.name,
  ])), [effectiveVariables]);
  // Right after an import the generator can answer before its storage has
  // the whole file ("Bad end offset"); a retry re-fetches with a fresh URL.
  const [pdfAttempt, setPdfAttempt] = useState(0);
  const pdfFile = useMemo(() => {
    if (!templateId) return null;
    const source = certificatePdfSource(templateId);
    return pdfAttempt ? { ...source, url: `${source.url}?retry=${pdfAttempt}` } : source;
  }, [templateId, pdfAttempt]);

  const sampleFor = useCallback(
    (element) => fillCertificateVariables(element.content, sampleData, effectiveVariables, { preview: true }),
    [sampleData, effectiveVariables],
  );

  const patchElement = (elementId, patch) => {
    setElements((current) => current.map((element) => (
      element.id === elementId ? { ...element, ...patch } : element
    )));
  };

  // Change a text object and re-derive its box from the text, about its anchor.
  const patchText = (elementId, patch, options = {}) => {
    setElements((current) => current.map((element) => (
      element.id === elementId ? layoutTextObject({ ...element, ...patch }, options) : element
    )));
  };

  const replaceElement = (next) => {
    setElements((current) => current.map((element) => (element.id === next.id ? next : element)));
  };

  const keepOnPage = (element) => ({
    ...element,
    x: clamp(element.x, 0, Math.max(0, pageWidth - element.width)),
    y: clamp(element.y, 0, Math.max(0, pageHeight - element.height)),
  });

  const pointerToPage = (event) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return { x: 0, y: 0 };
    return { x: (event.clientX - rect.left) / zoom, y: (event.clientY - rect.top) / zoom };
  };

  // ── Creating things ──────────────────────────────────────────────────────
  // "Add Text" / "Add Field" arm the cursor; the next click on the artwork
  // places the object there, centred on the click, ready to type into.
  const placeAt = (kind, point) => {
    const zIndex = elements.length + 1;
    let element;
    if (kind === 'field') {
      const name = `field_${effectiveVariables.length + 1}`;
      element = newCertificateElement(currentPage, zIndex, name);
      setVariables((current) => [...current, { ...newCertificateVariable(name), sample_value: 'Sample Name' }]);
      // A value that varies gets room for real names, not just the sample.
      element = layoutTextObject({ ...element, x: point.x, width: 0 }, { fitWidth: pageWidth * 0.45, sampleText: 'Sample Name' });
    } else if (kind === 'qr') {
      element = newQrElement(currentPage, zIndex);
    } else {
      element = layoutTextObject({ ...newCertificateElement(currentPage, zIndex), content: 'Text', x: point.x, width: 0 });
    }
    const anchorX = point.x;
    const placed = keepOnPage({
      ...element,
      x: isTextObject(element) ? xFromAnchor(anchorX, element.width, element.text_align) : point.x - element.width / 2,
      y: point.y - visibleHeight(element) / 2,
    });
    setElements((current) => [...current, placed]);
    setSelectedId(placed.id);
    setPanel('format');
    setPlacing('');
    if (kind === 'text') setEditingId(placed.id);
  };

  const armPlacing = (kind) => {
    setPlacing((current) => (current === kind ? '' : kind));
    setEditingId('');
  };

  const addButton = () => {
    const element = {
      ...newCertificateElement(currentPage, elements.length + 1, 'button_label'),
      element_type: 'button',
      content: 'Open link',
      hyperlink_url: 'https://example.com',
      width: 180,
      height: 48,
      font_size: 17,
      is_bold: true,
      text_color: '#ffffff',
      background_color: '#3525cd',
      background_opacity: 1,
      border_radius: 999,
      padding_top: 10,
      padding_right: 16,
      padding_bottom: 10,
      padding_left: 16,
    };
    setElements((current) => [...current, element]);
    setSelectedId(element.id);
  };

  const addImage = (file) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const element = {
        ...newCertificateElement(currentPage, elements.length + 1, 'image'),
        element_type: 'image',
        content: '',
        image_src: String(reader.result),
        image_alt: file.name,
        width: 180,
        height: 120,
      };
      setElements((current) => [...current, element]);
      setSelectedId(element.id);
    };
    reader.onerror = () => setError('Could not read image.');
    reader.readAsDataURL(file);
  };

  const duplicateSelected = (inPlace = false) => {
    if (!selected) return;
    const offset = inPlace ? 0 : 18;
    const clone = keepOnPage({
      ...selected,
      id: crypto.randomUUID(),
      x: selected.x + offset,
      y: selected.y + offset,
      z_index: elements.length + 1,
    });
    setElements((current) => [...current, clone]);
    setSelectedId(clone.id);
  };

  const deleteSelected = () => {
    if (!selected) return;
    setElements((current) => current.filter((element) => element.id !== selected.id));
    setSelectedId('');
    setEditingId('');
  };

  // ── Moving, with snap lines ──────────────────────────────────────────────
  const snapTargets = (element) => {
    const xs = [{ at: pageWidth / 2, guide: pageWidth / 2 }];
    const ys = [{ at: pageHeight / 2, guide: pageHeight / 2 }];
    elements.forEach((other) => {
      if (other.id === element.id || other.page_number !== element.page_number) return;
      xs.push({ at: other.x + other.width / 2, guide: other.x + other.width / 2 });
      ys.push({ at: other.y + visibleHeight(other) / 2, guide: other.y + visibleHeight(other) / 2 });
      ys.push({ at: other.y, guide: other.y, edge: true });
    });
    return { xs, ys };
  };

  const beginDrag = (event, element) => {
    if (preview || element.locked || editingId === element.id || placing) return;
    event.preventDefault();
    event.stopPropagation();
    setSelectedId(element.id);
    const start = pointerToPage(event);
    const originalX = element.x;
    const originalY = element.y;
    const targets = snapTargets(element);
    const width = element.width;
    const height = visibleHeight(element);
    const move = (moveEvent) => {
      const point = pointerToPage(moveEvent);
      let x = originalX + (point.x - start.x);
      let y = originalY + (point.y - start.y);
      const guide = {};
      if (!moveEvent.altKey) {
        const centreX = x + width / 2;
        const centreY = y + height / 2;
        const hitX = targets.xs.find((target) => Math.abs(centreX - target.at) < SNAP_PT);
        if (hitX) { x = hitX.at - width / 2; guide.x = hitX.guide; }
        const hitY = targets.ys.find((target) => Math.abs((target.edge ? y : centreY) - target.at) < SNAP_PT);
        if (hitY) { y = hitY.edge ? hitY.at : hitY.at - height / 2; guide.y = hitY.guide; }
      }
      const clamped = keepOnPage({ ...element, x, y });
      patchElement(element.id, { x: round1(clamped.x), y: round1(clamped.y) });
      setGuides(guide.x != null || guide.y != null ? guide : null);
    };
    const stop = () => {
      setGuides(null);
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
  };

  // ── Scaling by a corner, widening by a side ──────────────────────────────
  // Corner handle on text: the font scales, like scaling a text object in
  // Slides. Centred text grows about its centre; otherwise the opposite edge
  // stays put. Side handles set how wide the text is allowed to be (the width
  // a long name will be shrunk into) without touching the font.
  const beginResize = (event, element, handle) => {
    if (preview || element.locked) return;
    event.preventDefault();
    event.stopPropagation();
    setSelectedId(element.id);
    setEditingId('');
    const original = element;
    const height0 = visibleHeight(original);
    const left0 = original.x;
    const right0 = original.x + original.width;
    const top0 = original.y;
    const bottom0 = original.y + height0;
    const centred = isTextObject(original) && original.text_align === 'center';
    const fixedX = centred ? left0 + original.width / 2 : (handle.includes('w') ? right0 : left0);
    const fixedY = handle.includes('n') ? bottom0 : top0;
    const isSide = handle === 'w' || handle === 'e';

    const move = (moveEvent) => {
      const point = pointerToPage(moveEvent);
      let next;
      if (isSide) {
        const span = Math.abs(point.x - fixedX);
        const width = Math.max(minimumTextWidth(original, original.content), centred ? span * 2 : span);
        next = layoutTextObject(original, { fitWidth: width });
        if (!centred) next = { ...next, x: handle === 'w' ? fixedX - next.width : fixedX };
      } else {
        const dx0 = Math.max(1, Math.abs((handle.includes('w') ? left0 : right0) - fixedX));
        const dy0 = Math.max(1, height0);
        const ratioX = Math.abs(point.x - fixedX) / dx0;
        const ratioY = Math.abs(point.y - fixedY) / dy0;
        const factor = clamp((ratioX + ratioY) / 2, 0.05, 20);
        if (isTextObject(original)) {
          next = scaleTextObject(original, factor);
          if (!centred) next = { ...next, x: handle.includes('w') ? fixedX - next.width : fixedX };
        } else {
          const keepAspect = original.element_type === 'image' || isQrElement(original);
          const width = Math.max(12, original.width * (keepAspect ? factor : ratioX));
          const height = Math.max(12, original.height * (keepAspect ? factor : ratioY));
          next = { ...original, width: round1(width), height: round1(height), x: handle.includes('w') ? fixedX - width : fixedX };
        }
        next = { ...next, y: handle.includes('n') ? fixedY - visibleHeight(next) : fixedY };
      }
      replaceElement({ ...next, x: round1(next.x), y: round1(next.y) });
    };
    const stop = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
  };

  // ── Placing on the page ──────────────────────────────────────────────────
  const alignToPage = (where) => {
    if (!selected) return;
    if (where === 'middle') {
      replaceElement({ ...selected, y: round1((pageHeight - visibleHeight(selected)) / 2) });
      return;
    }
    if (!isTextObject(selected)) {
      const x = where === 'left' ? PAGE_MARGIN : where === 'right' ? pageWidth - PAGE_MARGIN - selected.width : (pageWidth - selected.width) / 2;
      replaceElement({ ...selected, x: round1(x) });
      return;
    }
    const align = where === 'left' ? 'left' : where === 'right' ? 'right' : 'center';
    const anchor = where === 'left' ? PAGE_MARGIN : where === 'right' ? pageWidth - PAGE_MARGIN : pageWidth / 2;
    const laid = layoutTextObject({ ...selected, text_align: align });
    replaceElement(keepOnPage({ ...laid, x: round1(xFromAnchor(anchor, laid.width, align)) }));
  };

  const nudge = (dx, dy) => {
    if (!selected || selected.locked) return;
    replaceElement(keepOnPage({ ...selected, x: round1(selected.x + dx), y: round1(selected.y + dy) }));
  };

  const setFontSize = (size) => {
    if (!selected) return;
    patchText(selected.id, { font_size: clamp(round1(size), TEXT_MIN_FONT, TEXT_MAX_FONT) });
  };

  const matchStyle = (sourceId) => {
    const source = elements.find((element) => element.id === sourceId);
    if (!source || !selected) return;
    const style = Object.fromEntries(TEXT_STYLE_KEYS.map((key) => [key, source[key]]));
    patchText(selected.id, style);
  };

  // ── Typing on the canvas ─────────────────────────────────────────────────
  useEffect(() => {
    if (!editingId) return;
    const node = editableRef.current;
    if (!node) return;
    const element = elements.find((item) => item.id === editingId);
    node.textContent = element?.content || '';
    node.focus();
    const range = document.createRange();
    range.selectNodeContents(node);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    // The element list is deliberately not a dependency: the text is written
    // into the node once, when editing starts, and typed into from then on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editingId]);

  const finishEditing = () => {
    if (!editingId) return;
    const element = elements.find((item) => item.id === editingId);
    setEditingId('');
    // An emptied text object goes away, as in Slides.
    if (element && !String(element.content || '').trim()) {
      setElements((current) => current.filter((item) => item.id !== element.id));
      setSelectedId('');
    }
  };

  // ── Keyboard ─────────────────────────────────────────────────────────────
  useEffect(() => {
    const onKey = (event) => {
      if (editingId || isTypingTarget(event.target)) return;
      if (event.key === 'Escape') {
        if (placing) setPlacing('');
        else setSelectedId('');
        return;
      }
      if (!selected) return;
      const step = event.shiftKey ? 10 : 1;
      if (event.key === 'ArrowLeft') { event.preventDefault(); nudge(-step, 0); }
      else if (event.key === 'ArrowRight') { event.preventDefault(); nudge(step, 0); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); nudge(0, -step); }
      else if (event.key === 'ArrowDown') { event.preventDefault(); nudge(0, step); }
      else if (event.key === 'Delete' || event.key === 'Backspace') { event.preventDefault(); deleteSelected(); }
      else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'd') { event.preventDefault(); duplicateSelected(true); }
      else if (event.key === 'Enter' && isTextObject(selected) && !preview) { event.preventDefault(); setEditingId(selected.id); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const save = async () => {
    if (!template) return;
    setSaving(true);
    setError('');
    setMessage('');
    finishEditing();
    try {
      const saved = await saveCertificateLayout(template.id, {
        name: template.name,
        text_elements: elements.map((element) => stampParagraph(layoutTextObject(element))),
        variables: effectiveVariables,
      });
      const normalized = (saved.text_elements || []).map(normalizeCertificateElement).map((element) => adoptTextObject(element));
      setTemplate(saved);
      setElements(normalized);
      setVariables(mergeCertificateVariables(saved.variables || [], normalized));
      setMessage('Template layout saved.');
    } catch (caught) {
      setError(caught?.message || 'Could not save template.');
    } finally {
      setSaving(false);
    }
  };

  const changePages = async (nextPages) => {
    setSaving(true);
    setError('');
    try {
      const saved = await updateCertificatePages(template.id, nextPages.map((item) => item.source_page_number));
      setTemplate(saved);
      setElements((saved.text_elements || []).map(normalizeCertificateElement).map((element) => adoptTextObject(element)));
      setCurrentPage(saved.pages?.[0]?.page_number || 1);
      setSelectedId('');
    } catch (caught) {
      setError(caught?.message || 'Could not update pages.');
    } finally {
      setSaving(false);
    }
  };

  const movePage = (target, direction) => {
    const pages = [...template.pages];
    const index = pages.findIndex((item) => item.source_page_number === target.source_page_number);
    const destination = direction === 'up' ? index - 1 : index + 1;
    if (destination < 0 || destination >= pages.length) return;
    [pages[index], pages[destination]] = [pages[destination], pages[index]];
    changePages(pages);
  };

  const renameVariable = (oldName, rawName) => {
    const name = normalizeVariableName(rawName);
    setVariables((current) => current.map((variable) => (
      variable.name === oldName ? { ...variable, name, label: variable.label || name.replaceAll('_', ' ') } : variable
    )));
    setElements((current) => current.map((element) => layoutTextObject({
      ...element,
      content: String(element.content || '').replaceAll(`{{${oldName}}}`, `{{${name}}}`),
    })));
  };

  const handleFontUpload = async (file) => {
    if (!file) return;
    setError('');
    try {
      const uploaded = await uploadCertificateFont(file);
      setFonts((current) => [...current.filter((font) => font.family !== uploaded.family), uploaded]);
      if (selected) patchText(selected.id, { font_family: uploaded.family });
      setMessage(`Font "${uploaded.family}" uploaded.`);
    } catch (caught) {
      setError(caught?.message || 'Font upload failed.');
    }
  };

  if (error && !template) return <div className="certificate-empty is-error">{error}</div>;
  if (!template || !page) return <div className="certificate-empty"><LoaderCircle className="certificate-spin" /> Loading PDF editor…</div>;

  const pageElements = elements.filter((element) => element.page_number === currentPage);
  const textObjects = elements.filter((element) => isTextObject(element));
  const hasQr = elements.some((element) => isQrElement(element));

  // The size a varying value will be drawn at: the renderer shrinks a name that
  // is wider than the room the object has been given, in 0.5 pt steps.
  const fitOf = (element) => {
    if (!isTextObject(element) || !/\{\{/.test(String(element.content || ''))) return null;
    const sample = sampleFor(element);
    const fitted = fittedFontSize(element, sample);
    return fitted < element.font_size ? fitted : null;
  };
  // For a paragraph the interesting number is how many lines the sample takes.
  const linesOf = (element) => (element.wrap ? lineCount(element, sampleFor(element)) : 0);

  const renderHandles = (element) => {
    const handles = isTextObject(element) ? ['nw', 'ne', 'sw', 'se', 'w', 'e'] : ['nw', 'ne', 'sw', 'se'];
    return handles.map((handle) => (
      <span
        key={handle}
        className={`cert-handle ${handle}`}
        data-handle={handle}
        onPointerDown={(event) => beginResize(event, element, handle)}
      />
    ));
  };

  const renderOverlay = (element) => {
    const textObject = isTextObject(element);
    const qr = isQrElement(element);
    const editing = editingId === element.id;
    const isSelected = selectedId === element.id;
    const fitted = (preview || isSelected) ? fitOf(element) : null;
    const shownSize = preview && fitted ? fitted : element.font_size;
    const content = preview ? sampleFor(element) : element.content;
    const overlayStyle = {
      left: element.x * zoom,
      top: element.y * zoom,
      width: element.width * zoom,
      height: visibleHeight(element) * zoom,
      zIndex: element.z_index,
      color: element.text_color,
      backgroundColor: element.background_color || 'transparent',
      opacity: element.text_opacity,
      fontFamily: element.font_family,
      fontSize: shownSize * zoom,
      fontWeight: element.is_bold ? 700 : element.font_weight,
      fontStyle: element.is_italic ? 'italic' : element.font_style,
      textDecoration: `${element.is_underline ? 'underline ' : ''}${element.is_strikethrough ? 'line-through' : ''}`.trim() || 'none',
      textAlign: element.text_align,
      lineHeight: textObject ? `${element.font_size * element.line_height * zoom}px` : element.line_height,
      letterSpacing: element.letter_spacing * zoom,
      border: element.border_width ? `${element.border_width * zoom}px ${element.border_style} ${element.border_color}` : undefined,
      borderRadius: element.border_radius * zoom,
      transform: `rotate(${element.rotation}deg)`,
      padding: `${element.padding_top * zoom}px ${element.padding_right * zoom}px ${element.padding_bottom * zoom}px ${element.padding_left * zoom}px`,
      overflow: !textObject && element.clip_overflow ? 'hidden' : 'visible',
      alignItems: textObject ? 'flex-start' : element.vertical_align === 'middle' ? 'center' : element.vertical_align === 'bottom' ? 'flex-end' : 'flex-start',
      justifyContent: element.text_align === 'center' ? 'center' : element.text_align === 'right' ? 'flex-end' : 'flex-start',
    };
    const className = [
      'certificate-overlay',
      `type-${element.element_type}`,
      textObject ? 'is-text-object' : '',
      qr ? 'is-qr' : '',
      isSelected ? 'is-selected' : '',
      editing ? 'is-editing' : '',
      element.locked ? 'is-locked' : '',
    ].filter(Boolean).join(' ');

    let body;
    if (element.element_type === 'image') body = <img src={element.image_src} alt={element.image_alt || ''} draggable="false" />;
    else if (qr) body = <QrCode aria-label="QR code" />;
    else if (editing) {
      // The text typed here lives in this span's own DOM (filled once when
      // editing starts, see the effect above); React never renders children
      // into it, so nothing doubles up when editing ends and the span goes.
      body = (
        <span
          key="editing"
          className="cert-editable"
          ref={editableRef}
          contentEditable="plaintext-only"
          suppressContentEditableWarning
          onInput={(event) => patchText(element.id, { content: event.currentTarget.innerText.replace(/\n$/, '') })}
          onBlur={finishEditing}
          onKeyDown={(event) => { if (event.key === 'Escape') { event.preventDefault(); finishEditing(); } }}
        />
      );
    } else if (textObject) {
      // Preview parity: nudge the glyphs onto the baseline the PDF renderer
      // uses, so the studio shows the exact line the certificate will carry.
      // Lines come from the same wrap rule as the renderer; **bold** runs
      // render bold (the markers show only while typing).
      const shift = baselineShift({ ...element, font_size: shownSize }) * zoom;
      const lines = layoutLines({ ...element, font_size: shownSize }, content);
      body = (
        <span key="view" className="cert-text-line" style={{ transform: `translateY(${shift.toFixed(2)}px)` }}>
          {lines.map((line, li) => (
            <span className="cert-text-row" key={li}>
              {line.length ? line.map((run, ri) => (run.bold ? <b key={ri}>{run.text}</b> : <span key={ri}>{run.text}</span>)) : '​'}
            </span>
          ))}
        </span>
      );
    } else body = content;

    return (
      <div
        key={element.id}
        data-element-id={element.id}
        className={className}
        style={overlayStyle}
        onPointerDown={(event) => beginDrag(event, element)}
        onDoubleClick={(event) => {
          event.stopPropagation();
          setSelectedId(element.id);
          setPanel('format');
          if (textObject && !preview && !element.locked) setEditingId(element.id);
        }}
      >
        {body}
        {isSelected && !preview && !editing && !element.locked && renderHandles(element)}
        {fitted != null && (
          <span className={`cert-fit-badge ${fitted < 10 ? 'is-bad' : ''}`} title="A longer value is shrunk to fit the room this text has. Drag a side handle to give it more.">
            {`shrinks to ${fitted} pt`}
          </span>
        )}
        {fitted == null && element.wrap && (preview || isSelected) && linesOf(element) > 1 && (
          <span className="cert-fit-badge is-info" title="With the sample values this paragraph wraps to this many lines; the objects below it do not move.">
            {`${linesOf(element)} lines`}
          </span>
        )}
      </div>
    );
  };

  const positionButtons = (
    <div className="certificate-format-buttons certificate-position-buttons">
      <button type="button" title="Align to the left edge of the page" onClick={() => alignToPage('left')}><AlignStartHorizontal /></button>
      <button type="button" title="Centre on the page" onClick={() => alignToPage('center')}><AlignHorizontalJustifyCenter /></button>
      <button type="button" title="Align to the right edge of the page" onClick={() => alignToPage('right')}><AlignEndHorizontal /></button>
      <button type="button" title="Middle of the page (vertically)" onClick={() => alignToPage('middle')}><AlignCenterVertical /></button>
    </div>
  );

  return (
    <section className="certificate-editor">
      <header className="certificate-editor-toolbar">
        <div className="certificate-editor-titlebar">
          <button type="button" className="is-icon" onClick={() => navigate('/certificates/templates')} title="Back to templates"><ArrowLeft /></button>
          <div>
            <span>Certificate Studio</span>
            <input className="certificate-template-name" value={template.name} onChange={(event) => setTemplate({ ...template, name: event.target.value })} />
          </div>
        </div>
        <div className="certificate-toolbar-group">
          <button type="button" className="is-icon" onClick={() => setZoom((value) => Math.min(1.6, value + 0.1))}><ZoomIn /></button>
          <span>{Math.round(zoom * 100)}%</span>
          <button type="button" className="is-icon" onClick={() => setZoom((value) => Math.max(0.35, value - 0.1))}><ZoomOut /></button>
        </div>
        <button type="button" className={preview ? 'is-active' : ''} onClick={() => { finishEditing(); setPreview((value) => !value); }}>Preview</button>
        <button type="button" className="is-primary" disabled={saving} onClick={save}>{saving ? <LoaderCircle className="certificate-spin" /> : <Save />} Save</button>
        <button type="button" className="is-primary" onClick={() => navigate(`/certificates/templates/${id}/generate`)}><Sparkles /> Generate</button>
      </header>

      {(error || message) && <div className={`certificate-editor-message ${error ? 'is-error' : ''}`}>{error || message}</div>}

      <div className="certificate-editor-workspace">
        <aside className="certificate-page-sidebar">
          <h2>Pages</h2>
          <Document file={pdfFile} loading={<div className="certificate-page-thumb-loading">Loading previews…</div>} onLoadError={() => {}}>
          {template.pages.map((item) => (
            <div className={`certificate-page-item ${item.page_number === currentPage ? 'is-active' : ''}`} key={item.source_page_number}>
              <button type="button" onClick={() => setCurrentPage(item.page_number)}>
                <i aria-hidden="true" />
                <span>{item.page_number}</span>
                <small>{Math.round(item.width)} × {Math.round(item.height)}</small>
              </button>
              <div>
                <button type="button" disabled={item.page_number === 1 || saving} onClick={() => movePage(item, 'up')}><ArrowUp /></button>
                <button type="button" disabled={item.page_number === template.pages.length || saving} onClick={() => movePage(item, 'down')}><ArrowDown /></button>
                <button type="button" disabled={template.pages.length <= 1 || saving} onClick={() => {
                  if (window.confirm(`Delete page ${item.page_number}?`)) changePages(template.pages.filter((pageItem) => pageItem.source_page_number !== item.source_page_number));
                }}><Trash2 /></button>
              </div>
            </div>
          ))}
          </Document>
        </aside>

        <main className="certificate-canvas-scroll" onMouseDown={() => { if (!placing) setSelectedId(''); }}>
          <div className="certificate-floating-tools" onMouseDown={(event) => event.stopPropagation()}>
            <button type="button" className={placing === 'text' ? 'is-active' : ''} onClick={() => armPlacing('text')} title="Then click where the text goes"><Type /> Add Text</button>
            <button type="button" className={placing === 'field' ? 'is-active' : ''} onClick={() => armPlacing('field')} title="A value that changes per certificate, e.g. the name"><Braces /> Add Field</button>
            <button type="button" className={placing === 'qr' ? 'is-active' : ''} disabled={hasQr} onClick={() => armPlacing('qr')} title={hasQr ? 'This template already has a QR code' : 'A verification QR code — click where it goes'}><QrCode /> Add QR</button>
            <button type="button" onClick={addButton}><Link2 /> Add Button</button>
            <button type="button" onClick={() => imageInput.current?.click()}><FileImage /> Add Image</button>
            <input ref={imageInput} hidden type="file" accept="image/*" onChange={(event) => addImage(event.target.files?.[0])} />
          </div>
          {placing && (
            <div className="cert-placing-hint" onMouseDown={(event) => event.stopPropagation()}>
              Click on the certificate where the {placing === 'qr' ? 'QR code' : placing === 'field' ? 'field' : 'text'} should go · Esc to cancel
            </div>
          )}
          <CertificatePdfBoundary
            key={`${template.id}-${page.source_page_number}`}
            onError={(caught) => setPdfError(caught?.message || 'Could not render PDF page.')}
            fallback={<div className="certificate-empty is-error">Could not render PDF page. Please refresh the editor.</div>}
          >
          <Document
            file={pdfFile}
            loading={<div className="certificate-empty">Loading PDF…</div>}
            onLoadSuccess={() => setPdfError('')}
            onLoadError={(caught) => setPdfError(caught?.message || 'Could not load PDF.')}
          >
            <div
              ref={canvasRef}
              className={`certificate-pdf-canvas ${placing ? 'is-placing' : ''}`}
              style={{ width: page.width * zoom, height: page.height * zoom }}
              onPointerDown={placing ? (event) => { event.preventDefault(); event.stopPropagation(); placeAt(placing, pointerToPage(event)); } : undefined}
            >
              <Page
                key={`${template.id}-${page.source_page_number}-${zoom}`}
                pageNumber={page.source_page_number}
                width={page.width * zoom}
                renderAnnotationLayer={false}
                renderTextLayer={false}
                loading={<div className="certificate-empty">Rendering page…</div>}
                onLoadError={(caught) => setPdfError(caught?.message || 'Could not render PDF page.')}
              />
              {/* eslint-disable-next-line react-hooks/refs -- the refs are only read inside the pointer/typing handlers this wires up, never during render */}
              {pageElements.map(renderOverlay)}
              {guides?.x != null && <span className="cert-guide v" style={{ left: guides.x * zoom }} />}
              {guides?.y != null && <span className="cert-guide h" style={{ top: guides.y * zoom }} />}
            </div>
          </Document>
          </CertificatePdfBoundary>
          {pdfError && (
            <div className="certificate-editor-message is-error">
              {pdfError}
              <button type="button" className="certificate-inline-action" style={{ marginLeft: 10 }} onClick={() => { setPdfError(''); setPdfAttempt((n) => n + 1); }}>
                Try again
              </button>
            </div>
          )}
        </main>

        <aside className="certificate-properties">
          <div className="certificate-properties-tabs">
            <button type="button" className={panel === 'format' ? 'is-active' : ''} onClick={() => setPanel('format')}>Element</button>
            <button type="button" className={panel === 'variables' ? 'is-active' : ''} onClick={() => setPanel('variables')}>Variables ({effectiveVariables.length})</button>
          </div>

          {panel === 'format' ? (
            selected ? (
              <div className="certificate-property-stack">
                <div className="certificate-properties-heading">
                  <div>
                    <strong>{isQrElement(selected) ? 'QR code' : isTextObject(selected) ? 'Text' : selected.element_type} </strong>
                    <span>Page {selected.page_number}</span>
                  </div>
                  <div>
                    <button type="button" title={selected.locked ? 'Unlock' : 'Lock in place'} onClick={() => patchElement(selected.id, { locked: !selected.locked })}>{selected.locked ? <Lock /> : <Unlock />}</button>
                    <button type="button" title="Duplicate (Ctrl+D)" onClick={() => duplicateSelected(false)}><Copy /></button>
                    <button type="button" className="is-danger" title="Delete" onClick={deleteSelected}><Trash2 /></button>
                  </div>
                </div>

                {isTextObject(selected) && (
                  <>
                    <label className="certificate-field is-wide"><span>Text</span><textarea value={selected.content} onChange={(event) => patchText(selected.id, { content: event.target.value })} /></label>
                    <div className="certificate-field is-wide">
                      <span>Position on page</span>
                      {positionButtons}
                      <small className="cert-meta-line">{Math.round(textAnchorX(selected))}, {Math.round(selected.y)} pt · room for {Math.round(selected.width)} pt · arrows nudge, Shift for 10</small>
                    </div>
                    <div className="certificate-field is-wide">
                      <span>Paragraph</span>
                      <label className="certificate-check" title="Text breaks between words at the object's width and the object grows downward, at the same size. Drag a side handle to set the width.">
                        <input type="checkbox" checked={!!selected.wrap} onChange={(event) => patchText(selected.id, { wrap: event.target.checked })} /> Wrap at width
                      </label>
                      {selected.wrap && (
                        <div className="certificate-field-grid">
                          <label className="certificate-field"><span>Most lines (0 = any)</span><input type="number" min="0" max="40" value={selected.max_lines || 0} onChange={(event) => patchText(selected.id, { max_lines: Math.max(0, Math.round(numberValue(event.target.value, 0))) })} /></label>
                          <label className="certificate-field"><span>Grows from</span>
                            <select value={selected.vertical_align || 'top'} onChange={(event) => patchText(selected.id, { vertical_align: event.target.value })}>
                              <option value="top">top (down)</option>
                              <option value="middle">middle (both ways)</option>
                              <option value="bottom">bottom (up)</option>
                            </select>
                          </label>
                        </div>
                      )}
                      <small className="cert-meta-line">
                        Write <code>{'{{title}}'}</code> for a value, <code>**bold**</code> for bold, <code>[[ only if {'{{speakers}}'} has a value ]]</code> for an optional part; several names separated by ; read as “A, B and C”; <code>Speaker(s)</code> pluralises.
                      </small>
                    </div>
                  </>
                )}

                {isQrElement(selected) && (
                  <>
                    <div className="certificate-field-grid">
                      <label className="certificate-field"><span>Size</span><input type="number" min="24" max="400" value={Math.round(selected.width)} onChange={(event) => { const size = clamp(numberValue(event.target.value, selected.width), 24, 400); patchElement(selected.id, { width: size, height: size }); }} /></label>
                    </div>
                    <div className="certificate-field is-wide"><span>Position on page</span>{positionButtons}</div>
                    <small className="cert-meta-line">Drawn as a square QR code that verifies the certificate. Drag a corner to resize.</small>
                  </>
                )}

                {selected.element_type === 'button' && (
                  <>
                    <label className="certificate-field is-wide"><span>Content</span><textarea value={selected.content} onChange={(event) => patchElement(selected.id, { content: event.target.value })} /></label>
                    <label className="certificate-field is-wide"><span>Hyperlink</span><input value={selected.hyperlink_url || ''} onChange={(event) => patchElement(selected.id, { hyperlink_url: event.target.value })} /></label>
                  </>
                )}

                {(selected.element_type === 'image' || selected.element_type === 'button') && (
                  <>
                    <div className="certificate-field-grid">
                      {['x', 'y', 'width', 'height'].map((field) => (
                        <label className="certificate-field" key={field}><span>{field}</span><input type="number" value={Math.round(selected[field] * 10) / 10} onChange={(event) => patchElement(selected.id, { [field]: numberValue(event.target.value, selected[field]) })} /></label>
                      ))}
                    </div>
                    <div className="certificate-field is-wide"><span>Position on page</span>{positionButtons}</div>
                  </>
                )}

                {(isTextObject(selected) || selected.element_type === 'button') && (
                  <>
                    <label className="certificate-field is-wide"><span>Font family</span><select value={selected.font_family} onChange={(event) => patchText(selected.id, { font_family: event.target.value })}>{fonts.map((font) => <option key={font.family} value={font.family}>{font.family}</option>)}</select></label>
                    <button type="button" className="certificate-inline-action" onClick={() => fontInput.current?.click()}><Upload /> Upload font</button>
                    <input ref={fontInput} hidden type="file" accept=".ttf,.otf,.woff,.woff2" onChange={(event) => handleFontUpload(event.target.files?.[0])} />
                    <div className="certificate-field-grid">
                      <label className="certificate-field">
                        <span>Size</span>
                        <div className="cert-stepper">
                          <button type="button" title="Smaller" onClick={() => setFontSize(selected.font_size - 1)}><Minus /></button>
                          <input type="number" min={TEXT_MIN_FONT} max={TEXT_MAX_FONT} step="0.5" value={selected.font_size} onChange={(event) => setFontSize(numberValue(event.target.value, selected.font_size))} />
                          <button type="button" title="Bigger" onClick={() => setFontSize(selected.font_size + 1)}><Plus /></button>
                        </div>
                      </label>
                      <label className="certificate-field"><span>Color</span><input type="color" value={selected.text_color} onChange={(event) => patchElement(selected.id, { text_color: event.target.value })} /></label>
                    </div>
                    <div className="certificate-format-buttons">
                      <button type="button" className={selected.is_bold ? 'is-active' : ''} onClick={() => patchText(selected.id, { is_bold: !selected.is_bold })}><Bold /></button>
                      <button type="button" className={selected.is_italic ? 'is-active' : ''} onClick={() => patchText(selected.id, { is_italic: !selected.is_italic })}><Italic /></button>
                      <button type="button" className={selected.text_align === 'left' ? 'is-active' : ''} title="Anchor at the left edge" onClick={() => patchText(selected.id, { text_align: 'left' })}><AlignLeft /></button>
                      <button type="button" className={selected.text_align === 'center' ? 'is-active' : ''} title="Anchor at the centre" onClick={() => patchText(selected.id, { text_align: 'center' })}><AlignCenter /></button>
                      <button type="button" className={selected.text_align === 'right' ? 'is-active' : ''} title="Anchor at the right edge" onClick={() => patchText(selected.id, { text_align: 'right' })}><AlignRight /></button>
                    </div>
                    <div className="certificate-field-grid">
                      <label className="certificate-field"><span>Rotation</span><input type="number" value={selected.rotation} onChange={(event) => patchElement(selected.id, { rotation: numberValue(event.target.value) })} /></label>
                      <label className="certificate-field"><span>Line height</span><input type="number" step="0.1" min="0.8" value={selected.line_height} onChange={(event) => patchText(selected.id, { line_height: Math.max(0.8, numberValue(event.target.value, 1.2)) })} /></label>
                      <label className="certificate-field"><span>Letter spacing</span><input type="number" step="0.1" value={selected.letter_spacing} onChange={(event) => patchText(selected.id, { letter_spacing: numberValue(event.target.value) })} /></label>
                      {selected.element_type === 'button' && (
                        <label className="certificate-field"><span>Radius</span><input type="number" value={selected.border_radius} onChange={(event) => patchElement(selected.id, { border_radius: numberValue(event.target.value) })} /></label>
                      )}
                    </div>
                    {isTextObject(selected) && textObjects.length > 1 && (
                      <label className="certificate-field is-wide">
                        <span>Match the style of</span>
                        <select value="" onChange={(event) => { if (event.target.value) matchStyle(event.target.value); }}>
                          <option value="">Choose another text…</option>
                          {textObjects.filter((element) => element.id !== selected.id).map((element) => (
                            <option key={element.id} value={element.id}>{String(element.content || '').slice(0, 40) || '(empty)'} · {element.font_size} pt</option>
                          ))}
                        </select>
                      </label>
                    )}
                    <label className="certificate-field is-wide"><span>Background</span><div className="certificate-color-row"><input type="color" value={selected.background_color || '#ffffff'} onChange={(event) => patchElement(selected.id, { background_color: event.target.value, background_opacity: 1 })} /><button type="button" onClick={() => patchElement(selected.id, { background_color: null, background_opacity: 0 })}>Clear</button></div></label>
                  </>
                )}
              </div>
            ) : <div className="certificate-properties-empty"><Type /><strong>Select something</strong><span>Click text, the QR code, an image or a button on the certificate to change it. Double-click text to type.</span></div>
          ) : (
            <div className="certificate-variable-list">
              <header><div><strong>Template variables</strong><span>Detected from {'{{variable_name}}'} fields.</span></div><button type="button" onClick={() => {
                const variable = newCertificateVariable(`field_${effectiveVariables.length + 1}`);
                setVariables((current) => [...current, variable]);
              }}><Plus /></button></header>
              {effectiveVariables.map((variable) => (
                <article key={variable.name}>
                  <label className="certificate-field"><span>Name</span><input defaultValue={variable.name} onBlur={(event) => renameVariable(variable.name, event.target.value)} /></label>
                  <label className="certificate-field"><span>Label</span><input value={variable.label || ''} onChange={(event) => setVariables((current) => current.map((item) => item.name === variable.name ? { ...item, label: event.target.value } : item))} /></label>
                  <div className="certificate-field-grid">
                    <label className="certificate-field"><span>Type</span><select value={variable.type} onChange={(event) => setVariables((current) => current.map((item) => item.name === variable.name ? { ...item, type: event.target.value } : item))}>{['text', 'number', 'date', 'email', 'phone', 'multiline', 'currency'].map((type) => <option key={type}>{type}</option>)}</select></label>
                    <label className="certificate-field"><span>Sample</span><input value={variable.sample_value || ''} onChange={(event) => setVariables((current) => current.map((item) => item.name === variable.name ? { ...item, sample_value: event.target.value } : item))} /></label>
                  </div>
                  <label className="certificate-check"><input type="checkbox" checked={variable.required} onChange={(event) => setVariables((current) => current.map((item) => item.name === variable.name ? { ...item, required: event.target.checked } : item))} /> Required</label>
                  <label className="certificate-check"><input type="checkbox" checked={variable.generator_enabled || false} onChange={(event) => setVariables((current) => current.map((item) => item.name === variable.name ? { ...item, generator_enabled: event.target.checked } : item))} /> Auto-generate value</label>
                  {variable.generator_enabled && <label className="certificate-field"><span>Pattern</span><input value={variable.generator_pattern || ''} placeholder="CERT-{random:6}" onChange={(event) => setVariables((current) => current.map((item) => item.name === variable.name ? { ...item, generator_pattern: event.target.value } : item))} /></label>}
                </article>
              ))}
            </div>
          )}
        </aside>
      </div>
    </section>
  );
};

export default CertificateEditor;
