import enum


class DocumentCategory(enum.StrEnum):
    BYE_LAWS = "bye_laws"
    MINUTES = "minutes"
    CIRCULAR = "circular"
    REPORT = "report"
    LEGAL = "legal"
    FORM = "form"
    FLAT_PAPER = "flat_paper"
    OTHER = "other"


class DocumentAudience(enum.StrEnum):
    EVERYONE = "everyone"
    OWNERS = "owners"
    COMMITTEE = "committee"
    # The owners of one flat, as they were when the paper was added. A buyer does not see it.
    FLAT_OWNERS = "flat_owners"
    # Those owners, and the household that lived there then.
    FLAT_HOME = "flat_home"


ABOUT_A_FLAT = frozenset({DocumentAudience.FLAT_OWNERS, DocumentAudience.FLAT_HOME})
# Never opened by an address alone, because an address can be copied.
RESTRICTED = ABOUT_A_FLAT | {DocumentAudience.COMMITTEE}
