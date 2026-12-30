import type { Schemas } from "@hsp/api-client";
import { formatDay, today } from "@hsp/domain";

import { S, useRead } from "../../app/api";
import { Pick, Text } from "../../app/form";
import { m } from "../../i18n";

export type MeetingChoice = Schemas["MeetingInput"];
type Meeting = Schemas["MeetingView"];

const days = (count: number | null) => m.notices.clearDays(count ?? 0);

/** Whether a notice that goes out on this day leaves too few days. The server decides again. */
export const tooLateOn = (meeting: Meeting | null, day: string) =>
  Boolean(meeting?.send_by && day && day > meeting.send_by);

export function MeetingFields({ value, change }: { value: MeetingChoice; change: (value: MeetingChoice) => void }) {
  // While a year is being typed, the field holds days such as 0202-01-15.
  const known = value.on >= today();
  const check = useRead(
    ["notices", "meeting", value],
    (api, path) => api.POST(`${S}/meeting-notice-checks`, { params: { path }, body: value }),
    known,
  ).data;
  return (
    <>
      <div className="pair roomy">
        <Pick
          name="meeting_kind"
          label={m.notices.meeting}
          options={m.notices.meetingKind}
          value={value.kind}
          onChange={(event) => change({ ...value, kind: event.target.value as MeetingChoice["kind"] })}
        />
        <Text
          name="on"
          label={m.notices.meetingOn}
          type="date"
          required
          min={today()}
          value={value.on}
          onChange={(event) => change({ ...value, on: event.target.value })}
        />
      </div>
      <div role="status">
        {known && check?.send_by && (
          <p className={check.too_late ? "notice warn" : "notice good"}>
            {check.too_late
              ? m.notices.tooLateNow(days(check.days_needed), days(check.days_given))
              : m.notices.inTime(days(check.days_needed), formatDay(check.send_by))}
          </p>
        )}
      </div>
      {known && check?.send_by && <p className="quiet">{m.notices.clearHelp}</p>}
    </>
  );
}

/** On the page of one notice: whether it is, or was, in time. */
export function MeetingState({ notice }: { notice: Schemas["NoticeView"] }) {
  const { meeting, status } = notice;
  if (!meeting?.send_by || ["withdrawn", "discarded"].includes(status)) return null;
  const decided = status === "scheduled" || status === "sent";
  if (!meeting.too_late)
    return decided ? null : <p className="notice good">{m.notices.inTime(days(meeting.days_needed), formatDay(meeting.send_by))}</p>;
  const say = decided ? m.notices.wentLate : m.notices.tooLateNow;
  return <p className="notice warn">{say(days(meeting.days_needed), days(meeting.days_given))}</p>;
}
