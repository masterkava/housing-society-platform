import type { Schemas } from "@hsp/api-client";
import { today } from "@hsp/domain";
import { Loading } from "@hsp/ui-web";

import { type Call, S, usePhotos, useRead } from "../../app/api";
import { Area, entry, FormDialog, Pick, ReasonDialog, required, Text } from "../../app/form";
import { m } from "../../i18n";
import { PhotoPicker } from "./photos";

type Detail = Schemas["ComplaintView"];
export type Act = Detail["may"][number];
type StepProps = { row: Detail; close: () => void };

const at = (path: { society_id: string }, row: Detail) => ({ path: { ...path, complaint_id: row.id } });

/** The form of one step. The server decides which steps are possible, see `may`. */
export function StepDialog({ step, ...props }: StepProps & { step: Act }) {
  const { row, close } = props;
  const reason = (what: "close" | "reopen"): ((reason: string) => Call<Detail>) =>
    what === "close"
      ? (reason) => (api, path) => api.POST(`${S}/complaints/{complaint_id}/close`, { params: at(path, row), body: { reason } })
      : (reason) => (api, path) => api.POST(`${S}/complaints/{complaint_id}/reopen`, { params: at(path, row), body: { reason, photos: [] } });
  switch (step) {
    case "assign":
      return <Assign {...props} />;
    case "start":
      return (
        <FormDialog<Detail>
          title={m.complaints.steps.start}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/complaints/{complaint_id}/start`, {
              params: at(path, row),
              body: { note: entry(values, "note") },
            })
          }
        >
          <Message />
        </FormDialog>
      );
    case "hold":
      return (
        <FormDialog<Detail>
          title={m.complaints.steps.hold}
          close={close}
          send={(values) => (api, path) =>
            api.POST(`${S}/complaints/{complaint_id}/hold`, {
              params: at(path, row),
              body: { reason: required(values, "reason"), until: required(values, "until") },
            })
          }
        >
          <p>{m.complaints.waitHelp}</p>
          <Text name="reason" label={m.complaints.whyWait} required minLength={3} maxLength={500} autoFocus />
          <Text name="until" type="date" label={m.complaints.until} required min={today()} />
        </FormDialog>
      );
    case "resolve":
      return <Resolve {...props} />;
    case "change":
      return (
        <FormDialog<Detail>
          title={m.complaints.steps.change}
          close={close}
          send={(values) => (api, path) =>
            api.PUT(`${S}/complaints/{complaint_id}`, {
              params: at(path, row),
              body: {
                version: row.version,
                category: required(values, "category") as Detail["category"],
                priority: required(values, "priority") as Detail["priority"],
              },
            })
          }
        >
          <Pick name="category" label={m.complaints.kind} options={m.complaintCategory} defaultValue={row.category} />
          <Pick name="priority" label={m.complaints.urgency} options={m.complaintPriority} defaultValue={row.priority} />
        </FormDialog>
      );
    case "close":
      return (
        <ReasonDialog<Detail>
          title={m.complaints.closeTitle}
          help={m.complaints.closeHelp}
          submit={m.complaints.steps.close}
          look="danger"
          close={close}
          send={reason("close")}
        />
      );
    case "reopen":
      return (
        <ReasonDialog<Detail>
          title={m.complaints.steps.reopen}
          help={m.complaints.reopenHelp}
          submit={m.complaints.steps.reopen}
          close={close}
          send={reason("reopen")}
        />
      );
    default:
      // Residents do the rest in their app.
      return null;
  }
}

const Message = () => (
  <Area name="note" label={m.complaints.noteToAll} help={`${m.common.optional}. ${m.complaints.noteToAllHelp}`} />
);

function Assign({ row, close }: StepProps) {
  const people = useRead(["complaints", "assignees", row.node_id], (api, path) =>
    api.GET(`${S}/complaint-assignees`, {
      params: { path, query: row.node_id ? { node_id: row.node_id } : {} },
    }),
  );
  const names = Object.fromEntries(people.data?.items.map((one) => [one.user_id, one.name]) ?? []);
  return (
    <FormDialog<Detail>
      title={row.assignee_id ? m.complaints.steps.assignAgain : m.complaints.steps.assign}
      close={close}
      send={(values) => (api, path) =>
        api.POST(`${S}/complaints/{complaint_id}/assign`, {
          params: at(path, row),
          body: {
            assignee_id: required(values, "assignee_id"),
            helper: entry(values, "helper"),
            note: entry(values, "note"),
          },
        })
      }
    >
      {people.isPending ? (
        <Loading />
      ) : people.data?.items.length ? (
        <Pick
          name="assignee_id"
          label={m.complaints.who}
          help={m.complaints.whoHelp}
          options={names}
          defaultValue={row.assignee_id && names[row.assignee_id] ? row.assignee_id : Object.keys(names)[0]}
        />
      ) : (
        <p>{m.complaints.noCandidates}</p>
      )}
      <Text
        name="helper"
        label={m.complaints.helper}
        help={`${m.common.optional}. ${m.complaints.helperHelp}`}
        maxLength={120}
        defaultValue={row.helper ?? ""}
      />
      <Message />
    </FormDialog>
  );
}

function Resolve({ row, close }: StepProps) {
  const photos = usePhotos();
  return (
    <FormDialog<Detail>
      title={m.complaints.steps.resolve}
      close={close}
      send={(values) => async (api, path) =>
        api.POST(`${S}/complaints/{complaint_id}/resolve`, {
          params: at(path, row),
          body: { note: required(values, "note"), photos: await photos.upload(api, path) },
        })
      }
    >
      <Area name="note" label={m.complaints.done} help={m.complaints.doneHelp} required autoFocus />
      <PhotoPicker photos={photos} />
    </FormDialog>
  );
}
