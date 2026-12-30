import { Button, Field } from "@hsp/ui-web";

import { type Photos, TAKEN_PHOTOS } from "../../app/api";
import { useFormErrors } from "../../app/form";
import { m } from "../../i18n";

/** Photos for a form. They are sent when the form is. */
export function PhotoPicker({ photos }: { photos: Photos }) {
  const errors = useFormErrors();
  return (
    <>
      {photos.room > 0 && (
        <Field label={m.complaints.photos} help={m.complaints.photosHelp} error={errors.photos ?? errors.file}>
          {(field) => (
            <span className="file">
              <span>{m.complaints.addPhotos}</span>
              <input
                {...field}
                type="file"
                multiple
                accept={TAKEN_PHOTOS}
                onChange={(event) => {
                  photos.add([...(event.target.files ?? [])]);
                  // The same photo can be chosen again after it was removed.
                  event.target.value = "";
                }}
              />
            </span>
          )}
        </Field>
      )}
      {photos.chosen.length > 0 && (
        <ul className="photo-names">
          {photos.chosen.map((photo, place) => (
            <li key={`${photo.name}${place}`}>
              {photo.name}
              <Button aria-label={m.complaints.removePhoto(photo.name)} onClick={() => photos.remove(photo)}>
                {m.common.remove}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function PhotoRow({ photos, urls }: { photos: { id: string }[]; urls: Map<string, string> }) {
  if (photos.length === 0) return null;
  return (
    <ul className="photos">
      {photos.map((photo, place) => {
        const url = urls.get(photo.id);
        return (
          url && (
            <li key={photo.id}>
              <a href={url} target="_blank" rel="noopener noreferrer">
                <img src={url} alt={m.complaints.photo(place + 1, photos.length)} referrerPolicy="no-referrer" />
              </a>
            </li>
          )
        );
      })}
    </ul>
  );
}
