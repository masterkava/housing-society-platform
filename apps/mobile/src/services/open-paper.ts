import type { SocietyApi } from "@hsp/api-client";
import { type Paper, readPaper } from "@hsp/society-client";
import { Directory, File, Paths } from "expo-file-system";
import { shareAsync } from "expo-sharing";
import { Linking } from "react-native";

/** Opens a paper with whatever the phone has for it. */
export async function openPaper(api: SocietyApi, path: { society_id: string }, paper: Paper): Promise<void> {
  const found = await readPaper(api, path, paper);
  if ("url" in found) return void (await Linking.openURL(found.url));
  await hand(paper.file_name, paper.content_type, found.content);
}

/** The phone asks where it should go: into the files, to a printer, or to somebody. */
export const savePdf = (name: string, content: ArrayBuffer): Promise<void> => hand(name, "application/pdf", content);

/** It lies in the app's own folder, one paper at a time, and the phone asks what should open it. */
async function hand(name: string, mimeType: string, content: ArrayBuffer): Promise<void> {
  const folder = new Directory(Paths.cache, "papers");
  if (folder.exists) folder.delete();
  folder.create();
  const file = new File(folder, name);
  file.write(new Uint8Array(content));
  await shareAsync(file.uri, { mimeType });
}
