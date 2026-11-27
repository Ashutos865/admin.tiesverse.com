import { useEffect, useState } from 'react';

/* Is this a phone-width screen?
 *
 * These pages are styled with inline objects, not CSS classes, so a media
 * query has nothing to hook onto — the layout has to be chosen in JS. This
 * reads the same breakpoint a stylesheet would.
 *
 * 860px, not 768: the form builder needs a palette, a canvas AND a settings
 * panel side by side. Below 860 the three columns stop being usable long
 * before a phone's 390.
 */
export default function useIsMobile(maxWidth = 860) {
  const query = `(max-width: ${maxWidth}px)`;

  // Read synchronously on first render so the page does not paint the desktop
  // layout and then jump to the mobile one.
  const [isMobile, setIsMobile] = useState(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false;
    return window.matchMedia(query).matches;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined;
    const mql = window.matchMedia(query);
    const onChange = (e) => setIsMobile(e.matches);
    setIsMobile(mql.matches);            // resize between render and effect
    // addListener is the Safari < 14 spelling; still shipping on older iPads.
    if (mql.addEventListener) mql.addEventListener('change', onChange);
    else mql.addListener(onChange);
    return () => {
      if (mql.removeEventListener) mql.removeEventListener('change', onChange);
      else mql.removeListener(onChange);
    };
  }, [query]);

  return isMobile;
}
