import { COLUMNS } from "./columns";

const TITLES = [
  "flat", "building", "floor", "kind", "part", "name", "phone", "email", "since", "share", "lives_here",
  "relationship", "member_class", "register_number", "holder_order", "certificate_number", "certificate_shares",
] as const; // prettier-ignore

/** One line for each person, with invented people, so that nobody has to read a manual first. */
export const PEOPLE_TEMPLATE = [
  TITLES.map((key) => COLUMNS[key]).join(","),
  "A-101,Tower A,1,Flat,Owner,Asha Example,9000000001,asha@example.com,12/03/2019,1/2,Yes,,Member,1,1,C-1,10",
  "A-101,Tower A,1,Flat,Owner,Bimal Example,,,12/03/2019,1/2,Yes,Spouse,Joint,2,2,C-1,10",
  "A-102,Tower A,1,Flat,Owner,Chitra Example,9000000002,,01/07/2021,,No,,Member,3,1,C-2,10",
  "A-102,Tower A,1,Flat,Tenant,Devan Example,9000000003,,01/06/2026,,,,,,,,",
  "A-102,Tower A,1,Flat,Family,Esha Example,,,01/06/2026,,,Spouse,,,,,",
].join("\r\n");
