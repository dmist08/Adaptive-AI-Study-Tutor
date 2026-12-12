// Typed quiz answers rarely match the textbook wording exactly, so a short answer counts as
// correct when every one of its key words appears in the expected answer
// (any extra word, such as "decreases" for "increases", makes it wrong).
// shortcut: word overlap, not meaning; an LLM check would catch paraphrases with other words.
const stop = new Set(['the', 'a', 'an', 'of', 'and', 'or', 'to', 'in', 'on', 'is', 'are', 'it', 'its', 'by', 'for', 'our', 'we', 'from', 'into', 'with', 'that', 'this', 'as', 'at', 'be']);

const words = (text) => String(text ?? '').normalize('NFKC').toLowerCase()
  .split(/[^\p{L}\p{M}\p{N}]+/u)
  .filter((word) => word && !stop.has(word))
  .map((word) => word.length > 4 ? word.replace(/(ing|ed|es|s)$/, '') : word);

export function shortAnswerMatches(response, expected) {
  const given = [...new Set(words(response))];
  if (!given.length) return false;
  const target = new Set(words(expected));
  const hits = given.filter((word) => target.has(word)).length;
  return hits >= Math.min(2, target.size) && hits === given.length;
}
