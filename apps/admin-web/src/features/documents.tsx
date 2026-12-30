import type { Schemas } from "@hsp/api-client";
import { fileFacts, formatDay, formatInstant } from "@hsp/domain";
import { Badge, Button, Failure, Field, Loading } from "@hsp/ui-web";
import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useDeferredValue, useState } from "react";

import { type Paper, S, showPaper, TAKEN_FILES, uploadFile, useApi, useMay, usePages, useRead, useSocietyId } from "../app/api";
import { entry, FormDialog, Pick, ReasonDialog, required, Text, useFormErrors } from "../app/form";
import { m } from "../i18n";
import type { Flat } from "./unit-picker";

type Summary = Schemas["DocumentSummary"];
type Detail = Schemas["SocietyDocumentView"];
type Kind = Summary["category"];
type Readers = Summary["audience"];

const { flat_paper: _paper, ...GENERAL_KINDS } = m.documentCategory;
const { flat_owners, flat_home, ...GENERAL_READERS } = m.documentReaders;
const FLAT_READERS = { flat_owners, flat_home };

export function DocumentsPage() {
  const societyId = useSocietyId();
  const mayManage = useMay("documents.document.manage");
  const seesFlats = useMay("documents.flat.read");
  const [text, setText] = useState("");
  const [kind, setKind] = useState<Kind | "">("");
  const [withdrawn, setWithdrawn] = useState(false);
  const [open, setOpen] = useState(false);
  const q = useDeferredValue(text.trim());
  const list = usePages(["documents", { q, kind, withdrawn }], (cursor) => (api, path) =>
    api.GET(`${S}/documents`, {
      params: {
        path,
        query: {
          include_withdrawn: withdrawn,
          ...(q ? { q } : {}),
          ...(kind ? { category: kind } : {}),
          ...(cursor ? { cursor } : {}),
        },
      },
    }),
  );
  return (
    <>
      <div className="page-head">
        <h1>{m.documents.title}</h1>
        {mayManage && (
          <Button look="main" onClick={() => setOpen(true)}>
            {m.documents.add}
          </Button>
        )}
      </div>
      <div className="document-filter">
        <input
          type="search"
          aria-label={m.documents.search}
          placeholder={m.documents.search}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <select
          aria-label={m.documents.kind}
          value={kind}
          onChange={(event) => setKind(event.target.value as Kind | "")}
        >
          <option value="">{m.documents.everyKind}</option>
          {Object.entries(seesFlats ? m.documentCategory : GENERAL_KINDS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <label className="tick">
        <input type="checkbox" checked={withdrawn} onChange={(event) => setWithdrawn(event.target.checked)} />
        {m.documents.withdrawnToo}
      </label>
      {list.isPending && <Loading />}
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      {list.rows?.length === 0 && (
        <div className="empty">
          <h2>{q || kind ? m.documents.nothing : m.documents.empty}</h2>
          <p>{q || kind ? m.documents.nothingHelp : m.documents.emptyHelp}</p>
        </div>
      )}
      <ul className="choices">
        {list.rows?.map((row) => (
          <li key={row.id}>
            <Link to="/s/$societyId/documents/$documentId" params={{ societyId, documentId: row.id }}>
              <span>
                <strong>{row.title}</strong>
                <br />
                <span className="quiet">
                  {[m.documentCategory[row.category], row.dated_on && formatDay(row.dated_on), fileFacts(row)]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
              </span>
              <ReadersBadge row={row} />
            </Link>
          </li>
        ))}
      </ul>
      {list.hasNextPage && (
        <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
      {open && <AddDialog close={() => setOpen(false)} />}
    </>
  );
}

const ReadersBadge = ({ row }: { row: Summary }) =>
  row.withdrawn_at ? (
    <Badge tone="plain">{m.documents.withdrawn}</Badge>
  ) : (
    <Badge tone={row.restricted ? "warn" : "blue"}>{m.documentReaders[row.audience]}</Badge>
  );

function useShow() {
  const api = useApi();
  const society_id = useSocietyId();
  return useMutation({
    mutationFn: ({ paper, number }: { paper: Paper; number?: number }) =>
      showPaper(api, { society_id }, paper, number),
  });
}

/** Chooses one file. It is sent when the form is saved. */
function FilePicker({ file, choose }: { file: File | null; choose: (file: File) => void }) {
  const error = useFormErrors().file;
  return (
    <Field label={m.documents.file} help={m.documents.taken} error={error}>
      {(field) => (
        <span className="file">
          <span>{file ? `${file.name} (${fileFacts({ content_type: "", size: file.size })})` : m.documents.choose}</span>
          {file && <span className="quiet">{m.documents.chooseOther}</span>}
          <input
            {...field}
            type="file"
            accept={TAKEN_FILES}
            required={!file}
            onChange={(event) => {
              const chosen = event.target.files?.[0];
              if (chosen) choose(chosen);
            }}
          />
        </span>
      )}
    </Field>
  );
}

/** A document of the society, or a paper of one flat. */
function AddDialog({ flat, close }: { flat?: Flat; close: () => void }) {
  const navigate = useNavigate();
  const societyId = useSocietyId();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  return (
    <FormDialog<Detail>
      title={flat ? m.documents.addPaper : m.documents.add}
      submit={m.common.add}
      wide
      close={close}
      send={(values) => async (api, path) => {
        const file_id = await uploadFile(api, path, file!);
        return api.POST(`${S}/documents`, {
          params: { path },
          body: { ...detailsOf(values, flat ? "flat_paper" : null), file_id, unit_id: flat?.id ?? null },
        });
      }}
      done={(saved) =>
        void navigate({ to: "/s/$societyId/documents/$documentId", params: { societyId, documentId: saved.id } })
      }
    >
      <FilePicker
        file={file}
        choose={(chosen) => {
          setFile(chosen);
          // Most files have a usable name already.
          setTitle((typed) => typed || chosen.name.replace(/\.[^.]+$/, "").replace(/_+/g, " ").slice(0, 150));
        }}
      />
      <Details aboutFlat={Boolean(flat)} title={title} setTitle={setTitle} />
      <p className="quiet">{m.documents.noIdentity}</p>
    </FormDialog>
  );
}

const detailsOf = (values: FormData, kind: Kind | null) => ({
  title: required(values, "title"),
  category: kind ?? (required(values, "category") as Kind),
  audience: required(values, "audience") as Readers,
  dated_on: entry(values, "dated_on"),
  note: entry(values, "note"),
});

function Details(props: { aboutFlat: boolean; title: string; setTitle: (title: string) => void; known?: Detail }) {
  const { aboutFlat, known } = props;
  const errors = useFormErrors();
  return (
    <>
      <Text
        name="title"
        label={m.documents.name}
        required
        minLength={2}
        maxLength={150}
        value={props.title}
        onChange={(event) => props.setTitle(event.target.value)}
      />
      <div className="pair roomy">
        {!aboutFlat && (
          <Pick
            name="category"
            label={m.documents.kind}
            options={GENERAL_KINDS}
            defaultValue={known?.category ?? "circular"}
          />
        )}
        {known && aboutFlat ? (
          <input type="hidden" name="audience" value={known.audience} />
        ) : (
          <Pick
            name="audience"
            label={m.documents.readers}
            help={aboutFlat ? m.documents.paperReadersHelp : m.documents.readersHelp}
            options={aboutFlat ? FLAT_READERS : GENERAL_READERS}
            defaultValue={known?.audience ?? (aboutFlat ? "flat_owners" : "everyone")}
          />
        )}
        <Text
          name="dated_on"
          type="date"
          label={m.documents.dated}
          help={m.common.optional}
          defaultValue={known?.dated_on ?? ""}
        />
      </div>
      {errors.unit_id && (
        <p className="field-error" role="alert">
          {m.fields[errors.unit_id] ?? m.fields.other}
        </p>
      )}
      <Text name="note" label={m.documents.note} help={m.common.optional} maxLength={500} defaultValue={known?.note ?? ""} />
    </>
  );
}

function ChangeDialog({ row, close }: { row: Detail; close: () => void }) {
  const [title, setTitle] = useState(row.title);
  return (
    <FormDialog<Detail>
      title={m.documents.change}
      wide
      close={close}
      send={(values) => (api, path) =>
        api.PUT(`${S}/documents/{document_id}`, {
          params: { path: { ...path, document_id: row.id } },
          body: { ...detailsOf(values, row.unit_id ? "flat_paper" : null), version: row.version },
        })
      }
    >
      <Details aboutFlat={Boolean(row.unit_id)} title={title} setTitle={setTitle} known={row} />
    </FormDialog>
  );
}

function VersionDialog({ row, close }: { row: Detail; close: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  return (
    <FormDialog<Detail>
      title={m.documents.replace}
      submit={m.common.add}
      close={close}
      send={(values) => async (api, path) => {
        const file_id = await uploadFile(api, path, file!);
        return api.POST(`${S}/documents/{document_id}/versions`, {
          params: { path: { ...path, document_id: row.id } },
          body: { version: row.version, file_id, change: entry(values, "change") },
        });
      }}
    >
      <p>{m.documents.replaceHelp}</p>
      <FilePicker file={file} choose={setFile} />
      <Text name="change" label={m.documents.whatChanged} help={m.common.optional} maxLength={500} />
    </FormDialog>
  );
}

export function DocumentPage({ documentId }: { documentId: string }) {
  const societyId = useSocietyId();
  const mayManage = useMay("documents.document.manage");
  const [step, setStep] = useState<"change" | "replace" | "withdraw" | null>(null);
  const show = useShow();
  const query = useRead<Detail>(["documents", documentId], (api, path) =>
    api.GET(`${S}/documents/{document_id}`, { params: { path: { ...path, document_id: documentId } } }),
  );
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const row = query.data;
  const close = () => setStep(null);
  return (
    <>
      <Link to="/s/$societyId/documents" params={{ societyId }} className="back">
        {m.documents.title}
      </Link>
      <div className="page-head">
        <h1>{row.title}</h1>
        <Button look="main" busy={show.isPending} onClick={() => show.mutate({ paper: row })}>
          {m.documents.openIt}
        </Button>
      </div>
      {show.isError && <Failure error={show.error} />}
      {row.withdrawn_at && (
        <div className="notice warn">
          <p>
            <strong>{m.documents.withdrawnOn(formatDay(row.withdrawn_at))}</strong>
          </p>
          <p>{row.withdrawn_reason}</p>
        </div>
      )}
      <div className="columns">
        <section className="panel">
          <h2>{m.documents.versions}</h2>
          <ul className="rows">
            {row.versions.map((one) => (
              <li key={one.number}>
                <strong>
                  {m.documents.version(one.number)}{" "}
                  {one.number === row.number && row.versions.length > 1 && (
                    <Badge tone="good">{m.documents.newest}</Badge>
                  )}
                </strong>
                <Button
                  aria-label={m.documents.open(m.documents.version(one.number))}
                  onClick={() => show.mutate({ paper: { ...row, ...one, id: row.id }, number: one.number })}
                >
                  {m.documents.openIt}
                </Button>
                {one.change && <span className="whole">{one.change}</span>}
                <span className="quiet">
                  {one.file_name}, {fileFacts(one)}
                  <br />
                  {m.documents.addedBy(one.added_by, formatInstant(one.added_at))}
                </span>
              </li>
            ))}
          </ul>
        </section>
        <section className="panel">
          <h2>{m.documents.about}</h2>
          <dl className="facts">
            <dt>{m.documents.kind}</dt>
            <dd>{m.documentCategory[row.category]}</dd>
            {row.unit_id && (
              <>
                <dt>{m.documents.ofFlat}</dt>
                <dd>
                  <Link to="/s/$societyId/flats/$unitId" params={{ societyId, unitId: row.unit_id }}>
                    {row.unit_label}
                  </Link>
                </dd>
              </>
            )}
            <dt>{m.documents.readers}</dt>
            <dd>{m.documentReaders[row.audience]}</dd>
            <dt>{m.documents.dated}</dt>
            <dd>{row.dated_on ? formatDay(row.dated_on) : m.common.notSet}</dd>
            {row.note && (
              <>
                <dt>{m.documents.note}</dt>
                <dd>{row.note}</dd>
              </>
            )}
          </dl>
          {row.restricted && <p className="quiet">{m.documents.onlyInside}</p>}
          {mayManage && !row.withdrawn_at && (
            <div className="actions">
              <Button onClick={() => setStep("replace")}>{m.documents.replace}</Button>
              <Button onClick={() => setStep("change")}>{m.documents.change}</Button>
              <Button look="danger" onClick={() => setStep("withdraw")}>
                {m.documents.withdraw}
              </Button>
            </div>
          )}
        </section>
      </div>
      {step === "change" && <ChangeDialog row={row} close={close} />}
      {step === "replace" && <VersionDialog row={row} close={close} />}
      {step === "withdraw" && (
        <ReasonDialog<Detail>
          title={m.documents.withdrawTitle}
          help={m.documents.withdrawHelp}
          submit={m.documents.withdraw}
          look="danger"
          close={close}
          send={(reason) => (api, path) =>
            api.POST(`${S}/documents/{document_id}/withdraw`, {
              params: { path: { ...path, document_id: row.id } },
              body: { reason },
            })
          }
        />
      )}
    </>
  );
}

/** Share certificate, letters and the like, on the page of the flat. */
export function FlatPapers({ unit }: { unit: Flat & { ended_on?: string | null } }) {
  const societyId = useSocietyId();
  const mayManage = useMay("documents.document.manage");
  const [open, setOpen] = useState(false);
  const list = usePages(["documents", "flat", unit.id], (cursor) => (api, path) =>
    api.GET(`${S}/documents`, { params: { path, query: { unit_id: unit.id, ...(cursor ? { cursor } : {}) } } }),
  );
  return (
    <section className="panel">
      <h2>{m.documents.papers}</h2>
      {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
      {list.rows?.length === 0 && <p>{m.documents.noPapers}</p>}
      <ul className="rows">
        {list.rows?.map((row) => (
          <li key={row.id}>
            <Link to="/s/$societyId/documents/$documentId" params={{ societyId, documentId: row.id }}>
              {row.title}
            </Link>
            <span className="quiet">
              {m.documentReaders[row.audience]}
              {row.dated_on && `, ${formatDay(row.dated_on)}`}
            </span>
          </li>
        ))}
      </ul>
      <div className="actions">
        {list.hasNextPage && (
          <Button busy={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
            {m.common.more}
          </Button>
        )}
        {mayManage && !unit.ended_on && <Button onClick={() => setOpen(true)}>{m.documents.addPaper}</Button>}
      </div>
      {open && <AddDialog flat={unit} close={() => setOpen(false)} />}
    </section>
  );
}
