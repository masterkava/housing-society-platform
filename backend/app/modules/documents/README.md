# documents

The files of every module, and the papers of a society: bye-laws, minutes, circulars, reports, forms
and the papers of one flat.

- **Public**: `FilesDep`, `use_file`, `known_files`, `link_to`, `content_of` and `disposition` for
  modules that attach files. `FileStore` and `FileScanner` are the ports for the storage and the
  malware scan.
- **Surface**, inside a society: `files`, `documents` with their versions, and `my-documents`.

## Uploading

1. `POST files` with the name, type and size gives an address that takes exactly that, for 15 minutes.
2. The client sends the bytes there, without its access token.
3. `POST files/{id}/check` reads what arrived. The content decides what kind of file it is, not the
   name. A clean file is stored again under a key with its checksum. Only then can something use it.

PDF, JPEG, PNG, Word (docx) and Excel (xlsx) without macros are taken, up to 20 MB.

## Attaching files in another module

1. The client uploads as above, with the permission that every member has, and sends the `file_id`.
2. Call `use_file(uow, file_id, "complaints.photo")` in the transaction that adds the record, and
   keep the id. It accepts only a checked, unused file that the same person uploaded.
3. To show it, check the reader first. Then `link_to(files, clock, file)` with `files: FilesDep`
   gives an address for five minutes. For something that must never be passed on, send `content_of`
   from a route with `in_society_steps`, because reading must not happen inside a transaction.

## Who reads a document

| Readers | Who that is |
|---|---|
| `everyone` | Every member of the society |
| `owners` | Present owners, and the committee |
| `committee` | The committee and the administrator |
| `flat_owners` | The owners of the flat when the paper was added, while they own it |
| `flat_home` | Those owners, and the head of the household that lived there then |

The administrator and the secretary keep the documents and see the papers of all flats. The rest of the
committee does not, because sale deeds and agreements name people.

## Invariants

- A paper of a flat belongs to an ownership and a household, never to the flat alone. A buyer does not see the
  papers of the seller, nor a new tenant those of the last one.
- A document of the committee or of a flat has no link. Its content is sent only to whoever is signed
  in and may read it, and each opening is audited.
- Versions are never changed. Residents see the newest one, the office sees all.
- Withdrawing takes a document out of every list. Nothing is deleted.
- Without a storage and a scan, uploads are refused. An unscanned file is never taken.
- Storage keys never appear in the API, except inside a signed address.

## Not here yet

- The adapters for S3 and for the malware scan. Local work uses `devtools/local_files.py`, which keeps
  the files in a folder and signs addresses in the same way. An adapter must pass the same tests.
- Deleting files that were uploaded and never used, and those under `incoming/`. The first needs the
  retention jobs, the second a rule of the bucket.
- Letting a tenant see more papers by delegation, a power for representatives to read papers, papers
  that owners hand in themselves, search in the text of a file, and Google Docs or old Office files.
