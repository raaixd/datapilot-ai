export type SqlTokenType =
  "keyword" | "function" | "string" | "identifier" | "number" | "comment" | "operator" | "text";

export interface SqlToken {
  type: SqlTokenType;
  value: string;
}

const KEYWORDS = new Set(
  (
    "select from where group by order having limit offset as and or not in is null like between case when then " +
    "else end join left right inner outer full cross on using with distinct union all asc desc cast over partition " +
    "rows range exists true false interval values"
  ).split(" "),
);

const FUNCTIONS = new Set(
  (
    "sum avg count min max round abs coalesce nullif strftime date datetime julianday substr substring lower " +
    "upper trim length ifnull printf date_trunc extract total group_concat lag lead row_number rank dense_rank"
  ).split(" "),
);

const PATTERN =
  /(--[^\n]*)|('(?:[^']|'')*')|("(?:[^"]|"")*"|`[^`]*`)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)|(<=|>=|<>|!=|\|\||[=<>*+\-/%(),;.])|(\s+)/g;

export function tokenizeSql(sql: string): SqlToken[] {
  const tokens: SqlToken[] = [];
  let lastIndex = 0;
  for (const match of sql.matchAll(PATTERN)) {
    if (match.index > lastIndex) tokens.push({ type: "text", value: sql.slice(lastIndex, match.index) });
    const [value, comment, string, quoted, number, word, operator] = match;
    if (comment) tokens.push({ type: "comment", value });
    else if (string) tokens.push({ type: "string", value });
    else if (quoted) tokens.push({ type: "identifier", value });
    else if (number) tokens.push({ type: "number", value });
    else if (word) {
      const lower = word.toLowerCase();
      const next = sql.slice(match.index + word.length).trimStart();
      if (FUNCTIONS.has(lower) && next.startsWith("(")) tokens.push({ type: "function", value });
      else if (KEYWORDS.has(lower)) tokens.push({ type: "keyword", value });
      else tokens.push({ type: "identifier", value });
    } else if (operator) tokens.push({ type: "operator", value });
    else tokens.push({ type: "text", value });
    lastIndex = match.index + value.length;
  }
  if (lastIndex < sql.length) tokens.push({ type: "text", value: sql.slice(lastIndex) });
  return tokens;
}

const CLAUSE_STARTS = [
  "select",
  "from",
  "where",
  "group by",
  "having",
  "order by",
  "limit",
  "union all",
  "union",
  "left join",
  "inner join",
  "join",
];

/**
 * Light-touch formatter for the SQL the engine emits: puts each top-level
 * clause on its own line. Never touches string literals or quoted identifiers.
 * The engine appends its row cap as a separate "\nLIMIT n" line, so each
 * unindented line is formatted on its own; indented lines (SQL that someone
 * already laid out) are left alone.
 */
export function formatSql(sql: string): string {
  const lines = sql.trim().split("\n");
  if (lines.some((line) => /^\s/.test(line) && line.trim())) return sql.trim();
  return lines.map(formatLine).join("\n");
}

function formatLine(line: string): string {
  const trimmed = line.trim();
  const tokens = tokenizeSql(trimmed);
  let depth = 0;
  let out = "";
  for (let i = 0; i < tokens.length; i++) {
    const token = tokens[i]!;
    if (token.type === "operator" && token.value === "(") depth++;
    if (token.type === "operator" && token.value === ")") depth = Math.max(0, depth - 1);

    if (token.type === "keyword" && out.length > 0) {
      const lower = token.value.toLowerCase();
      const pair = `${lower} ${(tokens[i + 2]?.value ?? "").toLowerCase()}`;
      const startsClause = CLAUSE_STARTS.includes(pair) || CLAUSE_STARTS.includes(lower);
      const isWithinSelectList = lower === "join" && /left|inner/i.test(tokens[i - 2]?.value ?? "");
      if (startsClause && !isWithinSelectList) {
        out = out.trimEnd() + "\n" + "  ".repeat(depth);
      }
    }
    out += token.value;
  }
  return out;
}
