/** The texts of the page about personal data. `en.ts` includes them. */
const days = (count: number) => `${count} days`;

export const privacy = {
  privacy: {
    title: "Personal data",
    lead: "How long old records stay, and who has read the notice about personal data.",
    off: "Automatic deletion is off. Nothing is deleted until somebody proposes a period and the chairman approves it.",
    lawyer:
      "Ask a lawyer to confirm each period first. What is deleted cannot be brought back. No period can be shorter than one year.",
    kept: "Registers, bills, receipts, the books and the record of who did what are never deleted here.",
    periods: "How long records stay",
    help: {
      visitors: "Who came to which flat, with the visitors a home was expecting. Counted from the last change.",
      helpers:
        "When maids, cooks and drivers came, and flats they no longer work for. The person goes last. Whoever you took off the list stays on record.",
      incidents: "Only those that are closed. Counted from the day they were closed.",
      applications: "Applications that were refused, withdrawn or never sent. Those of tenants who moved in stay.",
      messages: "Messages in the app and by email. Those that prove who received a notice stay.",
      technical: "Kept so that a double tap saves nothing twice. They can hold names.",
    },
    isOff: "Never deleted",
    days,
    after: (count: number) => `Deleted after ${days(count)}`,
    older: (count: number, period: number) =>
      count === 0
        ? `No record is older than ${days(period)}.`
        : count === 1
          ? `1 record is older than ${days(period)}.`
          : `${count.toLocaleString("en-IN")} records are older than ${days(period)}.`,
    confirmedBy: "Confirmed by",
    approvedBy: "Approved by",
    next: "Next round",
    last: "Last round",
    proposed: (count: number, who: string | null) => `${who ?? "Somebody"} proposes ${days(count)}`,
    proposedByMe: (count: number) => `You proposed ${days(count)}. The chairman has to decide.`,
    propose: "Propose a period",
    other: "Propose another period",
    proposeOne: (kind: string) => `Propose a period: ${kind}`,
    otherOne: (kind: string) => `Propose another period: ${kind}`,
    period: "Delete after how many days",
    periodHelp: (least: number, most: number) => `From ${least} to ${most}. A year has 365.`,
    advice: "Who confirmed this period, and when",
    adviceHelp: "For example the lawyer and the date of the letter.",
    approve: "Approve",
    approveOne: (kind: string) => `Approve: ${kind}`,
    approveAsk: (kind: string, count: number) => `Delete "${kind}" after ${days(count)}?`,
    approveHelp:
      "The first round runs next night, and then one every night. Until then you can still stop it. What is deleted cannot be brought back.",
    refuse: "Refuse",
    refuseOne: (kind: string) => `Refuse: ${kind}`,
    stop: "Stop deleting",
    stopOne: (kind: string) => `Stop deleting: ${kind}`,
    stopHelp: "It stops at once. Do this when the police, a court or a dispute needs old records.",
    runs: "What was deleted",
    noRuns: "Nothing has been deleted.",
    day: "Day",
    what: "What",
    olderThan: "Older than",
    removed: "Records deleted",
    consents: "What residents have read and agreed to",
    informed: (some: number, all: number) => `${some} of ${all} people who use the app have read the present notice.`,
    noConsents: "Nobody has read the notice or shared a number yet.",
    who: "Who",
    decision: "Decision",
    when: "When",
    unknownPerson: "Not in the register",
    decisions: {
      privacy_notice: { seen: "Read the notice", given: "Read the notice", withdrawn: "Read the notice" },
      contact_sharing: {
        given: "Shares a number or address with the committee",
        withdrawn: "Stopped sharing a number or address",
        seen: "Read about sharing",
      },
    },
  },
};
