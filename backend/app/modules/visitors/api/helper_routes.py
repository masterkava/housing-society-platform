"""Daily help for the people who live somewhere, and for the office."""

import uuid
from typing import Annotated

from fastapi import Query

from app.core.database import SocietyUnitOfWork
from app.core.fields import Cursor, Limit, Search
from app.core.http import ClockDep, in_society, problem_responses, society_router
from app.modules.visitors.api.schemas import (
    FoundHelper,
    HelperChange,
    HelperDayView,
    HelperEnd,
    HelperFlatInput,
    HelperFlatView,
    HelperHomeView,
    HelperList,
    HelperMessages,
    HelperMonthView,
    HelperNumberInput,
    HelperStayView,
    HelperView,
    MyHelpersView,
    MyHelperView,
    NewHelper,
    OfficeStayList,
    OfficeStayView,
    ProposalAnswer,
)
from app.modules.visitors.application import helpers_at_home, helpers_in_office
from app.modules.visitors.application.common import AT_HOME, READ_LOG, READ_OWN
from app.modules.visitors.application.helpers_in_office import MANAGE_HELPERS, HelperShow
from app.modules.visitors.infrastructure.helper_tables import HelperStay
from app.shared.pagination import DEFAULT_PAGE_SIZE

router = society_router("daily-help")
CONFLICT = problem_responses(409)
AtHome = Annotated[SocietyUnitOfWork, in_society(AT_HOME)]
ReadsOwn = Annotated[SocietyUnitOfWork, in_society(READ_OWN)]
Manages = Annotated[SocietyUnitOfWork, in_society(MANAGE_HELPERS)]
Month = Annotated[str, Query(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$", description="As 2027-01")]


def _stay(row: HelperStay) -> HelperStayView:
    return HelperStayView(
        entered_at=row.entered_at, left_at=row.left_at, exit_missed=row.exit_missed
    )


def _mine(found: helpers_at_home.MyHelper) -> MyHelperView:
    link, helper = found.link, found.helper
    return MyHelperView(
        id=link.id,
        occupancy_id=link.occupancy_id,
        unit_label=found.unit_label,
        number=helper.number,
        name=helper.name,
        kind=helper.kind,
        status=link.status,
        tell=link.tell,
        since=link.started_at,
        until=link.ended_at,
        latest=_stay(found.latest) if found.latest else None,
    )


# At home


@router.get(
    "/my-helpers",
    operation_id="getMyHelpers",
    summary="Who works for the homes of this person, and whether they are here now",
)
def get_my_helpers(uow: ReadsOwn, clock: ClockDep) -> MyHelpersView:
    mine = helpers_at_home.read_my_helpers(uow, clock)
    return MyHelpersView(
        homes=[HelperHomeView.model_validate(home) for home in mine.homes],
        helpers=[_mine(one) for one in mine.helpers],
    )


@router.post(
    "/helper-checks",
    operation_id="checkHelperNumber",
    summary="Whom a number belongs to",
    responses=CONFLICT,
)
def post_check(uow: ReadsOwn, body: HelperNumberInput) -> FoundHelper:
    found = helpers_at_home.find_by_number(uow, body.number)
    return FoundHelper(name=found.name, kind=found.kind)


@router.post(
    "/occupancies/{occupancy_id}/helpers",
    status_code=201,
    operation_id="addMyHelper",
    summary="Somebody new in the society works for this home",
    responses=CONFLICT,
)
def post_helper(
    uow: AtHome, clock: ClockDep, occupancy_id: uuid.UUID, body: NewHelper
) -> MyHelperView:
    return _mine(helpers_at_home.add_my_helper(uow, clock, occupancy_id, body.name, body.kind))


@router.post(
    "/occupancies/{occupancy_id}/helper-links",
    status_code=201,
    operation_id="joinHelper",
    summary="Somebody who works for another flat works for this home too",
    responses=CONFLICT,
)
def post_link(
    uow: AtHome, clock: ClockDep, occupancy_id: uuid.UUID, body: HelperNumberInput
) -> MyHelperView:
    return _mine(helpers_at_home.join_helper(uow, clock, occupancy_id, body.number))


@router.post(
    "/helper-links/{link_id}/answer",
    status_code=204,
    operation_id="answerHelperProposal",
    summary="Whether somebody whom the office wrote down works for this home",
    responses=CONFLICT,
)
def post_answer(uow: AtHome, clock: ClockDep, link_id: uuid.UUID, body: ProposalAnswer) -> None:
    helpers_at_home.answer_proposal(uow, clock, link_id, works_here=body.works_here)


@router.put(
    "/helper-links/{link_id}/messages",
    status_code=204,
    operation_id="saveHelperMessages",
    summary="Whether the household gets a message each time they come",
    responses=CONFLICT,
)
def put_messages(uow: AtHome, clock: ClockDep, link_id: uuid.UUID, body: HelperMessages) -> None:
    helpers_at_home.choose_messages(uow, clock, link_id, tell=body.tell)


@router.post(
    "/helper-links/{link_id}/end",
    status_code=204,
    operation_id="stopHelper",
    summary="They no longer work for this home",
    responses=CONFLICT,
)
def post_stop(uow: AtHome, clock: ClockDep, link_id: uuid.UUID) -> None:
    helpers_at_home.stop_helper(uow, clock, link_id)


@router.get(
    "/helper-links/{link_id}/attendance",
    operation_id="getHelperMonth",
    summary="On which days of a month they came, and from when to when",
)
def get_month(uow: AtHome, link_id: uuid.UUID, month: Month) -> HelperMonthView:
    found = helpers_at_home.read_month(uow, link_id, month)
    return HelperMonthView(
        helper=_mine(found.mine),
        month=month,
        days=[
            HelperDayView(day=one.day, stays=[_stay(stay) for stay in one.stays])
            for one in found.days
        ],
    )


# The office


def _helper(found: helpers_in_office.OfficeHelper) -> HelperView:
    row = found.row
    return HelperView(
        id=row.id,
        version=row.version,
        number=row.number,
        name=row.name,
        kind=row.kind,
        flats=[
            HelperFlatView(
                id=link.id,
                unit_label=place.unit_label,
                building=place.building,
                status=link.status,
            )
            for link, place in found.flats
        ],
        inside_since=found.stay.entered_at if found.stay else None,
        added_by=found.added_by,
        added_at=row.created_at,
        ended_at=row.ended_at,
        ended_reason=row.ended_reason,
    )


@router.get("/helpers", operation_id="listHelpers", summary="The daily help of the society")
def get_helpers(
    uow: Manages,
    clock: ClockDep,
    show: HelperShow = HelperShow.CURRENT,
    q: Search = None,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> HelperList:
    page = helpers_in_office.list_helpers(uow, clock, show, q, limit=limit, cursor=cursor)
    return HelperList(items=[_helper(one) for one in page.items], next_cursor=page.next_cursor)


@router.post(
    "/helpers",
    status_code=201,
    operation_id="createHelper",
    summary="Write somebody down. They are let in once they work for a flat",
)
def post_new(uow: Manages, clock: ClockDep, body: NewHelper) -> HelperView:
    return _helper(helpers_in_office.add_helper(uow, clock, body.name, body.kind))


@router.put(
    "/helpers/{helper_id}",
    operation_id="updateHelper",
    summary="Correct the name or the kind of work",
    responses=CONFLICT,
)
def put_helper(
    uow: Manages, clock: ClockDep, helper_id: uuid.UUID, body: HelperChange
) -> HelperView:
    return _helper(
        helpers_in_office.change_helper(uow, clock, helper_id, body.version, body.name, body.kind)
    )


@router.post(
    "/helpers/{helper_id}/end",
    operation_id="endHelper",
    summary="Take somebody off the list, for every flat. The flats are told, without the reason",
    responses=CONFLICT,
)
def post_end(uow: Manages, clock: ClockDep, helper_id: uuid.UUID, body: HelperEnd) -> HelperView:
    return _helper(helpers_in_office.end_helper(uow, clock, helper_id, body.reason))


@router.post(
    "/helpers/{helper_id}/flats",
    status_code=201,
    operation_id="addHelperFlat",
    summary="They work for a flat. It is asked first, if somebody there has the app",
    responses=CONFLICT,
)
def post_flat(
    uow: Manages, clock: ClockDep, helper_id: uuid.UUID, body: HelperFlatInput
) -> HelperView:
    return _helper(
        helpers_in_office.add_flat(uow, clock, helper_id, body.unit_id, body.occupancy_id)
    )


@router.post(
    "/helper-flats/{link_id}/remove",
    operation_id="removeHelperFlat",
    summary="They do not work for this flat",
    responses=CONFLICT,
)
def post_remove(uow: Manages, clock: ClockDep, link_id: uuid.UUID) -> HelperView:
    return _helper(helpers_in_office.remove_flat(uow, clock, link_id))


@router.get(
    "/helpers/{helper_id}/stays",
    operation_id="listHelperStays",
    summary="When they came in the last 90 days, the latest first. Each look is recorded",
)
def get_stays(
    uow: Annotated[SocietyUnitOfWork, in_society(READ_LOG)],
    clock: ClockDep,
    helper_id: uuid.UUID,
    limit: Limit = DEFAULT_PAGE_SIZE,
    cursor: Cursor = None,
) -> OfficeStayList:
    page = helpers_in_office.list_stays(uow, clock, helper_id, limit=limit, cursor=cursor)
    return OfficeStayList(
        items=[
            OfficeStayView(
                id=one.row.id,
                entered_at=one.row.entered_at,
                left_at=one.row.left_at,
                exit_missed=one.row.exit_missed,
                gate=one.gate,
            )
            for one in page.items
        ],
        next_cursor=page.next_cursor,
    )
