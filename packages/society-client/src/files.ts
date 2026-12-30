import type { SocietyApi } from "@hsp/api-client";
import { ApiError, result } from "@hsp/domain";

import { S } from "./calls";

type Path = { society_id: string };

const TYPES: Record<string, string> = {
  pdf: "application/pdf",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  png: "image/png",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
};

/** What a file picker should offer. The server looks at the content and decides. */
export const TAKEN_PHOTOS = ".jpg,.jpeg,.png";
export const TAKEN_FILES = Object.keys(TYPES).map((ending) => `.${ending}`).join(",");

/** Browsers differ in what they call a file, so its ending counts first. */
export const typeOf = (name: string, given = "") =>
  TYPES[/\.([^.]+)$/.exec(name)?.[1]?.toLowerCase() ?? ""] ?? (given || "application/octet-stream");

/** A `File`, or what a phone gives instead of one. */
export type Sendable = Blob & { name: string };

/** Sends a file and has it examined. It gives the id that a document or a complaint then names once.
 * What is wrong with the file is reported for the field `file`. */
export async function uploadFile(api: SocietyApi, path: Path, file: Sendable): Promise<string> {
  const { file_id, url, method, headers } = await result(
    api.POST(`${S}/files`, {
      params: { path },
      body: { file_name: file.name, content_type: typeOf(file.name, file.type), size: file.size },
    }),
  );
  // The address is signed. The access token stays here, because the storage is somebody else's.
  const sent = await fetch(url, { method, headers, body: file, credentials: "omit" }).catch(() => {
    throw new ApiError({ code: "offline" });
  });
  if (!sent.ok) throw new ApiError({ code: "file.not_uploaded" });
  await result(api.POST(`${S}/files/{file_id}/check`, { params: { path: { ...path, file_id } } }));
  return file_id;
}

export interface Paper {
  id: string;
  file_name: string;
  content_type: string;
  restricted: boolean;
}

/** An address that opens the file for some minutes. A restricted paper has none, and comes as bytes. */
export async function readPaper(
  api: SocietyApi,
  path: Path,
  paper: Paper,
  number?: number,
): Promise<{ url: string } | { content: ArrayBuffer }> {
  const params = { path: { ...path, document_id: paper.id } };
  if (!paper.restricted) {
    const body = number ? { number } : {};
    return { url: (await result(api.POST(`${S}/documents/{document_id}/link`, { params, body }))).url };
  }
  const content = await result(
    api.GET(`${S}/documents/{document_id}/content`, {
      params: { ...params, query: number ? { number } : {} },
      parseAs: "arrayBuffer",
    }),
  );
  return { content: content as ArrayBuffer };
}

/** A bill or a receipt that the society has given. */
export interface Given {
  kind: "bill" | "receipt";
  id: string;
  number: string;
}

/** The bill or receipt as PDF. `own` is for the member, who may see only their own, and in which language. */
export async function readPdf(
  api: SocietyApi,
  path: Path,
  { kind, id }: Given,
  own: false | { language: "en" | "mr" | "hi" },
): Promise<ArrayBuffer> {
  const query = own || {};
  const bill = { params: { path: { ...path, invoice_id: id }, query }, parseAs: "arrayBuffer" } as const;
  const receipt = { params: { path: { ...path, receipt_id: id }, query }, parseAs: "arrayBuffer" } as const;
  const answer =
    kind === "bill"
      ? api.GET(own ? `${S}/my-invoices/{invoice_id}/pdf` : `${S}/invoices/{invoice_id}/pdf`, bill)
      : api.GET(own ? `${S}/my-receipts/{receipt_id}/pdf` : `${S}/receipts/{receipt_id}/pdf`, receipt);
  return (await result(answer)) as ArrayBuffer;
}

/** "Receipt-RC-2026-27-00004.pdf" */
export const pdfName = (title: string, number: string) =>
  `${`${title} ${number}`.replace(/[^\p{L}\p{M}\p{N}]+/gu, "-")}.pdf`;

/** Puts a PDF among the downloads of a browser. */
export function savePdf(name: string, content: ArrayBuffer): void {
  saveFile(content, name, "application/pdf");
}

const SHOWN = ["application/pdf", "image/jpeg", "image/png"];

/** Opens a paper in a browser: in a new tab if browsers can show it, and otherwise as a download. */
export const showPaper = (api: SocietyApi, path: Path, paper: Paper, number?: number): Promise<void> =>
  showFile(paper, () => readPaper(api, path, paper, number));

/** The same for a file of another page, which asks for its address itself. */
export async function showFile(
  file: { file_name: string; content_type: string },
  find: () => Promise<{ url: string } | { content: ArrayBuffer }>,
): Promise<void> {
  // Browsers allow a new tab only during the click, so it opens before the answer is here.
  const tab = SHOWN.includes(file.content_type) ? window.open("", "_blank") : null;
  if (tab) tab.opener = null;
  try {
    const found = await find();
    if ("url" in found) {
      if (tab) tab.location.replace(found.url);
      else save(found.url, file.file_name);
      return;
    }
    if (!tab) return saveFile(found.content, file.file_name, file.content_type);
    const url = URL.createObjectURL(new Blob([found.content], { type: file.content_type }));
    tab.location.replace(url);
    // The tab has read it by then. Afterwards nothing on this page leads to it.
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (error) {
    tab?.close();
    throw error;
  }
}

/** Saves what the server sent as a file on this computer. */
export function saveFile(content: ArrayBuffer, name: string, type: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }));
  save(url, name);
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

function save(url: string, name: string) {
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.rel = "noopener noreferrer";
  link.click();
}
