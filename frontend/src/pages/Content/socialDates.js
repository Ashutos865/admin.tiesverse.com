export const localDateTime = (value) => {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

export const utcDateTime = (value) => value ? new Date(value).toISOString() : null;
export const localTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
