export interface StatuteReference {
  lawCode: string;
  articleNumber: number;
  clauseNumber?: number | null;
  pointLetter?: string | null;
  label: string;
}

const LAW_ALIASES: ReadonlyArray<readonly [string, string]> = [
  ["bo luat to tung hinh su", "BLTTHS2015"],
  ["bltths2015", "BLTTHS2015"],
  ["bltths", "BLTTHS2015"],
  ["bo luat dan su", "BLDS2015"],
  ["blds2015", "BLDS2015"],
  ["blds", "BLDS2015"],
  ["bo luat hinh su", "BLHS2015"],
  ["blhs2015", "BLHS2015"],
  ["blhs", "BLHS2015"],
  ["bo luat lao dong", "BLLD2019"],
  ["blld2019", "BLLD2019"],
  ["blld", "BLLD2019"],
  ["hon nhan va gia dinh", "HNGD2014"],
  ["hngd2014", "HNGD2014"],
  ["hngd", "HNGD2014"],
  ["hien phap", "HP2013"],
  ["hp2013", "HP2013"],
  ["xu ly vi pham hanh chinh", "XLVPHC2012"],
  ["xlvphc2012", "XLVPHC2012"],
  ["xlvphc", "XLVPHC2012"],
  ["phong chong tham nhung", "PCTN2018"],
  ["phong, chong tham nhung", "PCTN2018"],
  ["pctn2018", "PCTN2018"],
  ["pctn", "PCTN2018"],
  ["64/2025/qh15", "VBQPPL2025"],
  ["vbqppl2025", "VBQPPL2025"],
  ["ban hanh van ban quy pham phap luat 2025", "VBQPPL2025"],
  ["80/2015/qh13", "VBQPPL2015"],
  ["vbqppl2015", "VBQPPL2015"],
  ["ban hanh van ban quy pham phap luat 2015", "VBQPPL2015"],
  ["282/2025/nd-cp", "ND2822025"],
  ["282/2025", "ND2822025"],
  ["nd2822025", "ND2822025"],
  ["144/2021/nd-cp", "ND1442021"],
  ["144/2021", "ND1442021"],
  ["nd1442021", "ND1442021"],
  ["168/2024/nd-cp", "ND1682024"],
  ["168/2024", "ND1682024"],
  ["nd1682024", "ND1682024"],
  ["36/2024/qh15", "TTATGTDB2024"],
  ["ttatgtdb2024", "TTATGTDB2024"],
  ["trat tu, an toan giao thong duong bo", "TTATGTDB2024"],
  ["34/2024/qh15", "TCTAND2024"],
  ["81/2025/qh15", "TCTAND2024"],
  ["tctand2024", "TCTAND2024"],
  ["31/2024/qh15", "LDD2024"],
  ["ldd2024", "LDD2024"],
  ["dat dai 2024", "LDD2024"],
  ["45/2013/qh13", "LDD2013"],
  ["ldd2013", "LDD2013"],
  ["dat dai 2013", "LDD2013"],
];

export function foldVietnamese(input: string): string {
  return input
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .toLowerCase();
}

export function buildStatuteLabel(ref: {
  lawCode: string;
  articleNumber: number;
  clauseNumber?: number | null;
  pointLetter?: string | null;
}): string {
  const parts: string[] = [];
  if (ref.pointLetter) {
    parts.push(`Điểm ${ref.pointLetter}`);
  }
  if (ref.clauseNumber) {
    parts.push(`Khoản ${ref.clauseNumber}`);
  }
  parts.push(`Điều ${ref.articleNumber}`);
  parts.push(ref.lawCode);
  return parts.join(" ");
}

export function parseClausePathOrMention(raw: string): StatuteReference | null {
  const trimmed = raw.trim().normalize("NFC");
  if (!trimmed) {
    return null;
  }

  const colonRx = new RegExp(
    "^([A-Z0-9]+)[:_]D(\\d{1,4})(?::K(\\d{1,2}))?(?::P([a-zA-ZđĐ]))?$",
    "i"
  );
  const colonMatch = colonRx.exec(trimmed);
  if (colonMatch) {
    const lawCode = colonMatch[1].toUpperCase();
    const articleNumber = Number.parseInt(colonMatch[2], 10);
    const clauseNumber = colonMatch[3] ? Number.parseInt(colonMatch[3], 10) : null;
    const pointLetter = colonMatch[4] ? colonMatch[4].toLowerCase() : null;
    return {
      lawCode,
      articleNumber,
      clauseNumber,
      pointLetter,
      label: buildStatuteLabel({ lawCode, articleNumber, clauseNumber, pointLetter }),
    };
  }

  const folded = foldVietnamese(trimmed);
  let detectedLaw: string | null = null;
  for (const [alias, code] of LAW_ALIASES) {
    if (folded.includes(alias)) {
      detectedLaw = code;
      break;
    }
  }
  if (!detectedLaw) {
    return null;
  }

  const rawPointMatch = /(?:điểm|diem)\s+([a-zđ])\b/i.exec(trimmed);
  const artRx = new RegExp(
    "(?:diem\\s+([a-z])\\s+)?(?:khoan\\s+(\\d{1,2})\\s+)?dieu\\s+(\\d{1,4})",
    "i"
  );
  const artMatch = artRx.exec(folded);
  if (!artMatch) {
    return null;
  }
  const pointLetter = rawPointMatch
    ? rawPointMatch[1].toLowerCase()
    : artMatch[1] || null;
  const clauseNumber = artMatch[2] ? Number.parseInt(artMatch[2], 10) : null;
  const articleNumber = Number.parseInt(artMatch[3], 10);
  if (!Number.isFinite(articleNumber) || articleNumber < 1) {
    return null;
  }
  return {
    lawCode: detectedLaw,
    articleNumber,
    clauseNumber,
    pointLetter,
    label: buildStatuteLabel({
      lawCode: detectedLaw,
      articleNumber,
      clauseNumber,
      pointLetter,
    }),
  };
}

interface LawSpan {
  start: number;
  end: number;
  code: string;
}

function findLawSpansInFolded(folded: string): LawSpan[] {
  const spans: LawSpan[] = [];
  for (const [alias, code] of LAW_ALIASES) {
    let idx = folded.indexOf(alias);
    while (idx !== -1) {
      const end = idx + alias.length;
      const overlaps = spans.some((s) => idx < s.end && end > s.start);
      if (!overlaps) {
        spans.push({ start: idx, end, code });
      }
      idx = folded.indexOf(alias, end);
    }
  }
  spans.sort((a, b) => a.start - b.start);
  return spans;
}

export function extractStatuteReferencesFromText(
  text: string,
  allowedArticlesByLaw?: ReadonlyMap<string, ReadonlySet<number>>
): StatuteReference[] {
  if (!text) {
    return [];
  }
  const results: StatuteReference[] = [];
  const seen = new Set<string>();
  const sentences = text.split(new RegExp("[\\n.;!?]+"));

  for (const sentence of sentences) {
    const folded = foldVietnamese(sentence);
    const lawSpans = findLawSpansInFolded(folded);
    if (lawSpans.length === 0) {
      continue;
    }

    const multiRx = new RegExp(
      "(?:khoan\\s+(\\d{1,2})\\s+)?dieu\\s+(\\d{1,4})",
      "gi"
    );
    let m = multiRx.exec(folded);
    while (m !== null) {
      const matchPos = m.index;
      // Prefer the nearest law mention following "Điều X" (Vietnamese statutory citation order),
      // falling back to the nearest preceding law mention in the same sentence.
      const following = lawSpans.find((s) => s.start >= matchPos);
      const resolvedLaw = following
        ? following.code
        : lawSpans[lawSpans.length - 1].code;

      const clauseNumber = m[1] ? Number.parseInt(m[1], 10) : null;
      const articleNumber = Number.parseInt(m[2], 10);
      const isAllowed =
        !allowedArticlesByLaw ||
        Boolean(allowedArticlesByLaw.get(resolvedLaw)?.has(articleNumber));
      const key = `${resolvedLaw}:${articleNumber}:${clauseNumber ?? 0}`;
      if (isAllowed && articleNumber >= 1 && !seen.has(key)) {
        seen.add(key);
        results.push({
          lawCode: resolvedLaw,
          articleNumber,
          clauseNumber,
          label: buildStatuteLabel({
            lawCode: resolvedLaw,
            articleNumber,
            clauseNumber,
          }),
        });
      }
      m = multiRx.exec(folded);
    }
  }

  return results;
}
