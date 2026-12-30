"""Messages of a society to its members: the inbox, alerts on phones, and what people turned off."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.access import DenyAll
from app.modules.notifications.domain.templates import (
    OPTIONAL,
    TEMPLATES,
    Category,
    phone_may_ring_at,
)
from app.modules.notifications.public import (
    NewMessage,
    Reach,
    SendFailed,
    reach_of,
    tell_members,
    who_was_reached,
    withdraw_messages,
)
from tests.conftest import context_for
from tests.town import ASHA, BIMAL, CHITRA, Resident, Town, ok, refused

ABOUT = "test.thing"


def tell(
    town: Town,
    society: uuid.UUID,
    *people: Resident,
    template: str = "announcements.notice",
    urgent: bool = False,
) -> uuid.UUID:
    source = uuid.uuid7()
    values = {"title": "Lift {repair}", "summary": "The lift stands still"}
    with town.app_db.society_transaction(context_for(society), DenyAll()) as uow:
        new = NewMessage(template, values, ABOUT, source, urgent=urgent)
        tell_members(uow, town.clock, new, [one.user_id for one in people])
    return source


def reach(town: Town, society: uuid.UUID, source: uuid.UUID) -> Reach:
    with town.app_db.society_transaction(context_for(society), DenyAll()) as uow:
        return reach_of(uow, ABOUT, [source]).get(source, Reach())


def test_a_message_is_in_the_app_at_once_and_then_rings(town: Town) -> None:
    society, other = town.society(), town.society("Lake View")
    asha, bimal = town.person(ASHA, society), town.person(BIMAL, society)
    source = tell(town, society, asha)
    mine = ok(asha.inside(society, "GET", "/my-notifications")).json()
    (item,) = mine["items"]
    assert (item["title"], item["category"]) == ("Lift {repair}", "community")
    assert (item["source_id"], item["read_at"], mine["unread"]) == (str(source), None, 1)
    nothing = {"items": [], "unread": 0, "next_cursor": None}
    assert bimal.inside(society, "GET", "/my-notifications").json() == nothing
    refused(asha.inside(other, "GET", "/my-notifications"), 404, "resource.not_found")

    assert reach(town, society, source) == Reach(told=1, alerts_waiting=1)
    assert town.run_workers() == 1
    (alert,) = town.phones.alerts
    assert (alert.user_account_id, alert.source_id) == (asha.user_id, source)
    # Nothing that somebody wrote goes through the push service.
    assert "Lift" not in alert.text

    read = f"/my-notifications/{item['id']}/read"
    refused(bimal.inside(society, "POST", read), 404, "resource.not_found")
    ok(asha.inside(society, "POST", read))
    assert reach(town, society, source) == Reach(told=1, read=1, alerts_sent=1)
    assert asha.inside(society, "GET", "/my-notifications").json()["unread"] == 0


def test_all_that_was_on_screen_is_marked_as_read(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society)
    for _ in range(3):
        tell(town, society, asha)
    first = asha.inside(society, "GET", "/my-notifications?limit=2").json()
    assert first["unread"] == 3
    (oldest,) = asha.inside(
        society, "GET", f"/my-notifications?limit=2&cursor={first['next_cursor']}"
    ).json()["items"]
    ok(asha.inside(society, "POST", "/my-notifications/read", {"up_to": first["items"][1]["id"]}))
    left = asha.inside(society, "GET", "/my-notifications").json()
    assert [row["read_at"] is None for row in left["items"]] == [True, False, False]
    assert oldest["id"] == left["items"][2]["id"]


def test_a_person_turns_off_what_may_be_turned_off(town: Town) -> None:
    society = town.society()
    asha, bimal = town.person(ASHA, society), town.person(BIMAL, society)
    choices = asha.inside(society, "GET", "/my-alert-choices").json()["items"]
    assert choices == [{"category": one, "push": True} for one in OPTIONAL]
    for push in (True, False):
        ok(
            asha.inside(
                society, "PUT", "/my-alert-choices", {"category": "community", "push": push}
            )
        )
    for category in ("emergency", "gate"):
        body = {"category": category, "push": False}
        refused(asha.inside(society, "PUT", "/my-alert-choices", body), 422, "request.invalid")

    quiet = tell(town, society, asha, bimal)
    loud = tell(town, society, asha, bimal, template="announcements.emergency_notice")
    town.run_workers()
    rang = [(one.source_id, one.user_account_id) for one in town.phones.alerts]
    assert sorted(rang) == sorted(
        [(quiet, bimal.user_id), (loud, asha.user_id), (loud, bimal.user_id)]
    )
    # The app has it all the same.
    assert asha.inside(society, "GET", "/my-notifications").json()["unread"] == 2
    with town.app_db.society_transaction(context_for(society), DenyAll()) as uow:
        found = who_was_reached(uow, ABOUT, quiet)
        assert (found[asha.user_id].alert, found[bimal.user_id].alert) == (None, "sent")


# 15 January 2027. India is 5 hours and 30 minutes ahead.
@pytest.mark.parametrize(
    ("now", "rings"),
    [
        (datetime(2027, 1, 15, 16, 29, tzinfo=UTC), datetime(2027, 1, 15, 16, 29, tzinfo=UTC)),
        (datetime(2027, 1, 15, 16, 30, tzinfo=UTC), datetime(2027, 1, 16, 1, 30, tzinfo=UTC)),
        (datetime(2027, 1, 15, 20, 0, tzinfo=UTC), datetime(2027, 1, 16, 1, 30, tzinfo=UTC)),
        (datetime(2027, 1, 15, 1, 30, tzinfo=UTC), datetime(2027, 1, 15, 1, 30, tzinfo=UTC)),
    ],
)
def test_phones_are_silent_at_night(now: datetime, rings: datetime) -> None:
    assert phone_may_ring_at(Category.COMMUNITY, now, urgent=False) == rings
    assert phone_may_ring_at(Category.SERVICE, now, urgent=True) == now
    assert phone_may_ring_at(Category.EMERGENCY, now, urgent=False) == now


def test_a_message_of_the_night_rings_in_the_morning(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society)
    town.clock.advance(timedelta(hours=10))
    source = tell(town, society, asha)
    assert town.run_workers() == 0
    assert reach(town, society, source) == Reach(told=1, alerts_waiting=1)
    town.clock.advance(timedelta(hours=6))
    town.run_workers()
    assert len(town.phones.alerts) == 1


def test_alerts_that_fail_are_tried_again_and_then_given_up(town: Town) -> None:
    society = town.society()
    people = [town.person(phone, society) for phone in (ASHA, BIMAL, CHITRA)]
    busy, unknown = SendFailed("busy", temporary=True), SendFailed("no phone", temporary=False)
    town.phones.failures = [busy, unknown]
    source = tell(town, society, *people)
    town.run_workers()
    assert reach(town, society, source) == Reach(
        told=3, alerts_sent=1, alerts_waiting=1, alerts_failed=1
    )
    town.clock.advance(timedelta(minutes=3))
    town.run_workers()
    assert reach(town, society, source) == Reach(told=3, alerts_sent=2, alerts_failed=1)
    # Nobody was rung twice.
    assert len(town.phones.alerts) == len({one.user_account_id for one in town.phones.alerts}) == 2

    town.phones.failures = [busy] * 100
    lost = tell(town, society, people[0])
    for _ in range(12):
        town.run_workers()
        town.clock.advance(timedelta(hours=1))
    assert reach(town, society, lost) == Reach(told=1, alerts_failed=1)


def test_a_withdrawn_message_leaves_the_app_and_does_not_ring(town: Town) -> None:
    society = town.society()
    asha = town.person(ASHA, society)
    source = tell(town, society, asha)
    with town.app_db.society_transaction(context_for(society), DenyAll()) as uow:
        withdraw_messages(uow, town.clock, ABOUT, source)
    town.run_workers()
    assert town.phones.alerts == []
    assert asha.inside(society, "GET", "/my-notifications").json()["items"] == []


def test_no_alert_can_carry_a_value() -> None:
    for template in TEMPLATES.values():
        assert "{" not in template.alert
