import type { ReactNode } from "react";

function renderInlineFormatting(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const tokenRx = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)/g;
  let lastIndex = 0;
  let match = tokenRx.exec(text);
  let keyCounter = 0;

  while (match !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const raw = match[0];
    if (raw.startsWith("**") && raw.endsWith("**")) {
      nodes.push(
        <strong key={`b-${keyCounter++}`} className="font-semibold text-primary">
          {raw.slice(2, -2)}
        </strong>
      );
    } else if (raw.startsWith("`") && raw.endsWith("`")) {
      nodes.push(
        <code
          key={`c-${keyCounter++}`}
          className="tabular-mono rounded-sm border border-hairline bg-rail px-1.5 py-0.5 text-xs text-accent"
        >
          {raw.slice(1, -1)}
        </code>
      );
    } else if (raw.startsWith("*") && raw.endsWith("*")) {
      nodes.push(
        <em key={`i-${keyCounter++}`} className="italic">
          {raw.slice(1, -1)}
        </em>
      );
    }
    lastIndex = match.index + raw.length;
    match = tokenRx.exec(text);
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function splitTableCells(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((c) => c.trim());
}

function isTableSeparatorLine(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) {
    return false;
  }
  const cells = splitTableCells(trimmed);
  return cells.length > 0 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

function isMonospaceCell(cellText: string, colHeader: string): boolean {
  const h = colHeader.toLowerCase();
  if (
    h.includes("tỷ lệ") ||
    h.includes("phân số") ||
    h.includes("số tiền") ||
    h.includes("vnđ") ||
    h.includes("vnd") ||
    h.includes("điểm")
  ) {
    return true;
  }
  return /^[\d.,/\s+-]+(\s*(đ|đồng|vnđ|vnd|%))?$/i.test(cellText.trim());
}

export function LegalMarkdown({
  content,
  className = "",
  testId,
}: {
  content: string;
  className?: string;
  testId?: string;
}) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let blockKey = 0;

  while (i < lines.length) {
    const rawLine = lines[i];
    const trimmed = rawLine.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    if (/^-{3,}$/.test(trimmed)) {
      blocks.push(
        <hr key={`hr-${blockKey++}`} className="my-3 border-t border-hairline" />
      );
      i += 1;
      continue;
    }

    const headingMatch = /^(#{2,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const headingText = headingMatch[2].trim();
      const sizeClass =
        level === 2
          ? "text-lg font-semibold text-primary mt-3 mb-1.5"
          : "text-base font-semibold text-primary mt-2.5 mb-1";
      blocks.push(
        <h3 key={`h-${blockKey++}`} className={`font-sans ${sizeClass}`}>
          {renderInlineFormatting(headingText)}
        </h3>
      );
      i += 1;
      continue;
    }

    // Markdown pipe table (e.g. inheritance allocation summary table)
    if (
      trimmed.startsWith("|") &&
      i + 1 < lines.length &&
      isTableSeparatorLine(lines[i + 1])
    ) {
      const headers = splitTableCells(trimmed);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        if (!isTableSeparatorLine(lines[i])) {
          rows.push(splitTableCells(lines[i]));
        }
        i += 1;
      }
      blocks.push(
        <div
          key={`tbl-${blockKey++}`}
          data-testid="markdown-mono-table"
          className="my-3 overflow-x-auto rounded-md border border-hairline bg-canvas font-sans"
        >
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-rail text-muted">
              <tr>
                {headers.map((hdr, hIdx) => (
                  <th
                    key={`th-${hIdx}`}
                    className="border-b border-hairline px-3 py-2 font-semibold"
                  >
                    {hdr}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr
                  key={`tr-${rIdx}`}
                  className="border-b border-hairline last:border-b-0 bg-surface"
                >
                  {headers.map((hdr, cIdx) => {
                    const cell = row[cIdx] ?? "";
                    const mono = isMonospaceCell(cell, hdr);
                    return (
                      <td
                        key={`td-${rIdx}-${cIdx}`}
                        className={`px-3 py-2 ${
                          mono
                            ? "tabular-mono font-semibold text-primary"
                            : "text-secondary"
                        }`}
                      >
                        {renderInlineFormatting(cell)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Unordered or ordered list block
    if (/^(\s*[-*]\s+|\s*\d+\.\s+)/.test(rawLine)) {
      const items: Array<{ indent: boolean; text: string }> = [];
      while (i < lines.length && /^(\s*[-*]\s+|\s*\d+\.\s+)/.test(lines[i])) {
        const lineVal = lines[i];
        const indent = /^\s{2,}/.test(lineVal);
        const cleanItem = lineVal.replace(/^\s*(?:[-*]|\d+\.)\s+/, "");
        items.push({ indent, text: cleanItem });
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${blockKey++}`} className="my-2 space-y-1.5 pl-4 list-disc">
          {items.map((it, idx) => (
            <li
              key={`li-${idx}`}
              className={`leading-relaxed text-primary ${it.indent ? "ml-4" : ""}`}
            >
              {renderInlineFormatting(it.text)}
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Standard prose paragraph
    const paraLines: string[] = [trimmed];
    i += 1;
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !/^(#{2,4}\s+|-{3,}$|\||(\s*[-*]\s+|\s*\d+\.\s+))/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    blocks.push(
      <p key={`p-${blockKey++}`} className="my-1.5 whitespace-pre-line leading-relaxed">
        {renderInlineFormatting(paraLines.join("\n"))}
      </p>
    );
  }

  return (
    <div data-testid={testId} className={`legal-prose text-primary ${className}`}>
      {blocks}
    </div>
  );
}
