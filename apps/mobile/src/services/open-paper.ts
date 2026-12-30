import type { SocietyApi } from "@hsp/api-client";
import { type Paper, readPaper } from "@hsp/society-client";
import { Directory, File, Paths } from "expo-file-system";
import { shareAsync } from "expo-sharing";
import { Linking } from "react-native";

/** Opens a paper with whatever the phone has for it. */
export async function openPaper(api: SocietyApi, path: { society_id: string }, paper: Paper): Promise<void> {
  const found = await readPaper(api, path, paper);
  if ("url" in found) return void (await Linking.openURL(found.url));
  // It lies in the app's own folder, one paper at a time, and the phone asks what should open it.
  const folder = new Directory(Paths.cache, "papers");
  if (folder.exists) folder.delete();
  folder.create();
  const file = new File(folder, paper.file_name);
  file.write(new Uint8Array(found.content));
  await shareAsync(file.uri, { mimeType: paper.content_type });
}
