/** Reads what Excel and Google Sheets save as CSV: quotes, line breaks inside them, and a semicolon
 * or tab where the computer uses one. */
export function parseCsv(text: string): string[][] {
  const source = text.replace(/^\uFEFF/, "");
  // A bank writes its own name and address above the table, so the first line may have no sign.
  const top = source.split("\n", 60);
  const most = (sign: string) => Math.max(...top.map((line) => line.split(sign).length));
  const comma = ["\t", ";", ","].reduce((best, sign) => (most(sign) > most(best) ? sign : best));
  const rows: string[][] = [[]];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < source.length; i++) {
    const sign = source[i]!;
    if (quoted) {
      if (sign !== '"') cell += sign;
      else if (source[i + 1] === '"') cell += source[++i];
      else quoted = false;
    } else if (sign === '"') quoted = true;
    else if (sign === comma || sign === "\n") {
      rows.at(-1)!.push(cell.trim());
      cell = "";
      if (sign === "\n") rows.push([]);
    } else cell += sign;
  }
  rows.at(-1)!.push(cell.trim());
  return rows;
}
