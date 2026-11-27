export const CAREER_HEADERS = Object.freeze([
  '/career-branding/career-header-white-v1.png',
  '/career-branding/career-header-orange-v1.png',
]);

export function chooseCareerHeader(random = Math.random) {
  return CAREER_HEADERS[random() < 0.5 ? 0 : 1];
}
