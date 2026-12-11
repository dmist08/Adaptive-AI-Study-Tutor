export function standardLabel(standard) {
  if (!standard) return '';
  const value = String(standard);
  return /^std\b/i.test(value) ? value : 'Std ' + value;
}

export function externalBookUrl(value, page) {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
    if (page) url.hash = 'page=' + page;
    return url.href;
  } catch {
    return null;
  }
}
