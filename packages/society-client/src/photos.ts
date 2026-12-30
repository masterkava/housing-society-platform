import type { SocietyApi } from "@hsp/api-client";
import { useRef, useState } from "react";

import { S, useRead } from "./calls";
import { type Sendable, uploadFile } from "./files";

export const MOST_PHOTOS = 5;

/** The photos chosen for one form. Each is sent once, also when the form has to be sent again, so
 * that a repeat names the same files. */
export function usePhotos() {
  const [chosen, setChosen] = useState<Sendable[]>([]);
  const sent = useRef(new Map<Sendable, string>());
  return {
    chosen,
    room: MOST_PHOTOS - chosen.length,
    add: (more: Sendable[]) => setChosen((now) => [...now, ...more].slice(0, MOST_PHOTOS)),
    remove: (photo: Sendable) => setChosen((now) => now.filter((one) => one !== photo)),
    clear: () => setChosen([]),
    async upload(api: SocietyApi, path: { society_id: string }): Promise<string[]> {
      const ids: string[] = [];
      // One after the other, so that a slow connection finishes some of them.
      for (const photo of chosen) {
        const id = sent.current.get(photo) ?? (await uploadFile(api, path, photo));
        sent.current.set(photo, id);
        ids.push(id);
      }
      return ids;
    },
  };
}
export type Photos = ReturnType<typeof usePhotos>;

/** An address for every photo of a complaint, by its id. They end after five minutes. */
export function useComplaintPhotos(complaint_id: string, count: number) {
  const query = useRead(
    ["complaints", complaint_id, "photos", count],
    (api, path) =>
      api.POST(`${S}/complaints/{complaint_id}/photo-links`, { params: { path: { ...path, complaint_id } } }),
    count > 0,
    240_000,
  );
  return new Map(query.data?.items.map((one) => [one.id, one.url]));
}
