// the model sometimes italicises the markers: "- *[1]*, *[3]*"
const citationItem = /^[ \t]*(?:[-+*]|\d{1,9}[.)])[ \t]+((?:[*_]{0,2}\[\d+\][*_]{0,2}[ \t]*,?[ \t]*)+)$/;
const markers = (item) => item[1].replace(/[*_]/g, '').trim().replace(/,$/, '');
const blockFence = /^ {0,3}(`{3,}|~{3,}|\${2,}(?=[ \t]*$))(.*)$/;

export function mergeCitationItems(markdown) {
  const lines = [];
  let previous = -1;
  let fence = '';

  for (const line of markdown.split(/\r?\n/)) {
    const delimiter = blockFence.exec(line);
    if (fence || delimiter) {
      if (!fence) {
        fence = delimiter[1];
        previous = -1;
      } else if (delimiter && delimiter[1][0] === fence[0] && delimiter[1].length >= fence.length && !delimiter[2].trim()) {
        fence = '';
      }
      lines.push(line);
      continue;
    }

    const item = citationItem.exec(line);
    if (item && previous !== -1) {
      lines[previous] = `${lines[previous].trimEnd()} ${markers(item)}`;
      continue;
    }
    if (line.trim()) previous = lines.length;
    lines.push(item ? markers(item) : line);
  }

  return lines.join('\n');
}
