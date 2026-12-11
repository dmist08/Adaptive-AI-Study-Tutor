const citationItem = /^ {0,3}(?:[-+*]|\d{1,9}[.)])[ \t]+(\[\d+\](?:[ \t]*,?[ \t]*\[\d+\])*)[ \t]*$/;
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
      lines[previous] = `${lines[previous].trimEnd()} ${item[1]}`;
      continue;
    }
    if (line.trim()) previous = lines.length;
    lines.push(item ? item[1] : line);
  }

  return lines.join('\n');
}
