/** What a column of a society's list can mean. The titles are those of our own examples. */
export const COLUMNS = {
  flat: "Flat",
  building: "Building",
  floor: "Floor",
  kind: "Kind",
  area: "Area",
  part: "Owner tenant or family",
  name: "Name",
  co_owner: "Joint owner",
  phone: "Mobile number",
  email: "Email",
  since: "Since",
  share: "Share",
  lives_here: "Lives here",
  relationship: "Relationship",
  tenant_name: "Tenant",
  tenant_phone: "Tenant mobile number",
  tenant_email: "Tenant email",
  tenant_since: "Tenant since",
  member_class: "Kind of member",
  register_number: "Member number",
  holder_order: "Holder order",
  certificate_number: "Certificate number",
  certificate_shares: "Shares",
  arrears: "Arrears",
  arrears_interest: "Interest on arrears",
  arrears_since: "Arrears since",
  advance: "Advance",
} as const;

export type Column = keyof typeof COLUMNS;
export type AreaKind = "carpet" | "built_up" | "super_built_up";

const plain = (title: string) =>
  title
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\d]+/gu, " ")
    .trim();
const EXACT = new Map(Object.entries(COLUMNS).map(([key, title]) => [plain(title), key as Column]));

const OWNER = /\b(owners?|members?|allottee|purchaser)\b/;
const TENANT = /\b(tenants?|renter|lessee|licensee)\b/;
const PHONE = /\b(mobile|mob|phone|contact|cell|whatsapp|tel|telephone)\b/;
const EMAIL = /\be ?mail\b/;

// The first rule that fits decides, so the narrow ones stand first.
const RULES: [RegExp, Column | null][] = [
  [/^(sr|s|sl|serial)\b( (no|number))?$/, null],
  [/\b(remarks?|notes?|signature|sign|pan|aadhaar|aadhar|vehicle|parking|emergency|alternate|gst(in)?)\b/, null],
  [/\b(co|joint|second|2nd|other) (owners?|holders?|members?|names?)\b/, "co_owner"],
  [EMAIL, "email"],
  [PHONE, "phone"],
  [/\b(arrears?|dues?|outstanding|unpaid|overdue) (since|from|date|on)\b/, "arrears_since"],
  [/\binterest\b/, "arrears_interest"],
  [/\b(advance|excess|credit balance)\b/, "advance"],
  [/\b(arrears?|outstanding|os|dues?|unpaid|overdue|balance|pending)\b/, "arrears"],
  [/\b(area|carpet|sq ?ft|sqft|sq feet|square feet|sq ?mt?r?s?)\b|\bbuilt ?up\b/, "area"],
  [/\b(no|number|nos) of shares\b|^(total )?shares$/, "certificate_shares"],
  [/\bcert(ificate)?\b(?!.*\bdate\b)/, "certificate_number"],
  [/\b(member|membership|folio|register)( register)? (no|number|id|code)\b/, "register_number"],
  [/\b(kind|type|class) of member|\bmember(ship)? (type|class)\b/, "member_class"],
  [/\bshare( percent)?$|\bholding\b/, "share"],
  [/\b(since|purchased?|possession)\b/, "since"],
  [/\b(occupied|occupancy|status|self|lives|living|residing)\b/, "lives_here"],
  [/\brelation(ship)?\b/, "relationship"],
  [/\b(floor|level)\b/, "floor"],
  [/\b(flat|unit|property)? ?(kind|type|usage)\b/, "kind"],
  [/\b(name|names)\b/, "name"],
  [/\b(wing|building|bldg|block|tower)\b.*\bflat\b|\bflat\b.*\b(wing|building|bldg|block|tower)\b/, "flat"],
  [/\b(wing|building|bldg|block|tower)\b/, "building"],
  [/\b(flat|unit|apartment|apt|shop|premises|door|room|house|tenement)\b(?!.*\bowners?\b)/, "flat"],
  [OWNER, "name"],
];

/** What a title probably means. A person sees the guess and can change it. */
export function meaningOf(title: string): Column | null {
  const text = plain(title);
  if (!text) return null;
  const exact = EXACT.get(text);
  if (exact) return exact;
  if (TENANT.test(text)) {
    // "Owner/Tenant name" is whoever the line is about, and "Owner/Tenant" says which of the two.
    const both = OWNER.test(text);
    if (EMAIL.test(text)) return both ? "email" : "tenant_email";
    if (PHONE.test(text)) return both ? "phone" : "tenant_phone";
    if (both) return /\bnames?\b/.test(text) ? "name" : "part";
    return /\b(since|from|date|start)\b/.test(text) ? "tenant_since" : "tenant_name";
  }
  return RULES.find(([rule]) => rule.test(text))?.[1] ?? null;
}

/** Every column of the file, with its meaning. No two have the same. */
export function meaningsOf(titles: string[]): (Column | null)[] {
  const taken = new Set<Column>();
  return titles.map((title) => {
    const found = meaningOf(title);
    if (!found || taken.has(found)) return null;
    taken.add(found);
    return found;
  });
}

export function areaKindOf(title: string): AreaKind | null {
  const text = plain(title);
  if (/\bsuper\b|\bsaleable\b/.test(text)) return "super_built_up";
  if (/\bbuilt ?up\b|\bbua\b/.test(text)) return "built_up";
  return /\bcarpet\b/.test(text) ? "carpet" : null;
}

export const inMetres = (title: string) => /\bsq ?(m|mt|mtr|mtrs|metres?|meters?)\b|\bsquare met(re|er)s?\b/.test(plain(title));
