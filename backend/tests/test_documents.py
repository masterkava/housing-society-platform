"""Uploading files, and who may read the society's papers."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.modules.documents.application import files as use_cases
from app.modules.documents.domain.files import MAX_SIZE, looks_like, safe_name
from app.modules.documents.infrastructure.tables import StoredFile
from devtools.local_documents import small_pdf
from devtools.local_files import EICAR, LocalFiles
from tests.conftest import FakeAccess, FakeClock, context_for
from tests.files import JPEG, PDF, PNG, TYPES, office, send_file
from tests.test_property import Office
from tests.town import BIMAL, DEVAN, WHY, Resident, Town, ok, refused

EVA = "9000000006"
FINN = "9000000007"


class Archive(Office):
    """An office with papers."""

    def file(
        self, content: bytes = PDF, name: str = "paper.pdf", who: Resident | None = None
    ) -> Any:
        who = who or self.admin
        return send_file(
            who.client,
            f"/api/v1/societies/{self.society}",
            content,
            name,
            headers={"Authorization": f"Bearer {who.token}"},
        )

    def add(self, title: str, audience: str, **extra: Any) -> Any:
        flat = {"category": "flat_paper"} if "unit_id" in extra else {}
        body = {"title": title, "category": "circular", "audience": audience, **flat, **extra}
        return self.post("/documents", {"file_id": self.file(), **body})

    def titles(self, who: Resident) -> set[str]:
        return {one["title"] for one in self.get("/my-documents", who)["items"]}

    def link(self, document: Any, who: Resident, **body: Any) -> Any:
        return self.post(f"/documents/{document['id']}/link", body, who)

    def content(self, document: Any, who: Resident, query: str = "") -> Any:
        return who.inside(self.society, "GET", f"/documents/{document['id']}/content{query}")


@pytest.fixture
def archive(town: Town) -> Archive:
    return Archive(town)


# Files


@pytest.mark.parametrize(
    ("content", "kind"),
    [
        (PDF, "pdf"),
        (small_pdf("Bye-laws (new)", ["One"]), "pdf"),
        (PNG, "png"),
        (JPEG, "jpg"),
        (office("word/document.xml"), "docx"),
        (office("xl/workbook.xml"), "xlsx"),
        (office("word/document.xml", "word/vbaProject.bin"), None),
        (office("word/document.xml", "xl/workbook.xml"), None),
        (office("other.xml"), None),
        (b"PK\x03\x04 not really an archive", None),
        (b"<svg onload='alert(1)'/>", None),
        (b"<html></html>", None),
        (b"MZ\x90\x00", None),
        (b"", None),
    ],
)
def test_the_content_says_what_a_file_is(content: bytes, kind: str | None) -> None:
    assert looks_like(content) == (TYPES[kind] if kind else None)


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("Minutes 2026.pdf", "Minutes 2026.pdf"),
        ("SCAN.PDF", "SCAN.pdf"),
        ("../../etc/passwd", "passwd.pdf"),
        ("C:\\Users\\asha\\deed.pdf", "deed.pdf"),
        ("bill.exe", "bill.exe.pdf"),
        ("invoice\u202efdp.exe", "invoicefdp.exe.pdf"),
        ('a"b\r\nc.pdf', "abc.pdf"),
        ("उपविधि.pdf", "उपविधि.pdf"),
        (".pdf", "pdf.pdf"),
        ("x" * 300 + ".pdf", "x" * 100 + ".pdf"),
    ],
)
def test_a_file_name_is_made_harmless(given: str, kept: str) -> None:
    assert safe_name(given, TYPES["pdf"]) == kept


def start(archive: Archive, content: bytes = PDF, kind: str = TYPES["pdf"], **extra: Any) -> Any:
    body = {"file_name": "a.pdf", "content_type": kind, "size": len(content), **extra}
    return archive.post("/files", body)


def put(archive: Archive, upload: Any, content: bytes, **headers: str) -> int:
    client: TestClient = archive.admin.client
    sent = client.put(upload["url"], content=content, headers={**upload["headers"], **headers})
    return int(sent.status_code)


def code_of(response: Any) -> str:
    return str(refused(response, 422, "request.invalid")["errors"][0]["code"])


def test_only_known_kinds_and_sizes_may_be_announced(archive: Archive) -> None:
    assert code_of(start(archive, kind="image/svg+xml")) == "file_type"
    assert code_of(start(archive, size=0)) == "file_size"
    assert code_of(start(archive, size=MAX_SIZE + 1)) == "file_size"
    ok(start(archive, size=MAX_SIZE))


def test_what_arrives_must_be_what_was_announced(archive: Archive) -> None:
    upload = ok(start(archive)).json()
    check = f"/files/{upload['file_id']}/check"
    refused(archive.post(check), 409, "file.not_uploaded")
    assert put(archive, upload, PDF + b"more") == 400
    assert put(archive, upload, PDF, **{"Content-Type": "text/html"}) == 403
    assert put(archive, {**upload, "url": upload["url"].replace("pdf", "png")}, PDF) == 403
    # It is not a PDF, whatever it was called.
    wrong = b"<html>" + b" " * (len(PDF) - 6)
    assert put(archive, upload, wrong) == 200
    assert code_of(archive.post(check)) == "file_type"
    # That is final, also when something better arrives.
    assert put(archive, upload, PDF) == 200
    assert code_of(archive.post(check)) == "file_type"
    body = {"title": "Rules", "category": "other", "audience": "everyone"}
    used = archive.post("/documents", {**body, "file_id": upload["file_id"]})
    assert code_of(used) == "file_type"


def test_an_infected_file_is_refused(archive: Archive) -> None:
    content = PDF + EICAR
    upload = ok(start(archive, content)).json()
    assert put(archive, upload, content) == 200
    assert code_of(archive.post(f"/files/{upload['file_id']}/check")) == "file_infected"


def test_an_upload_address_ends(archive: Archive) -> None:
    upload = ok(start(archive)).json()
    archive.town.clock.advance(timedelta(minutes=15))
    assert put(archive, upload, PDF) == 403


def test_a_checked_file_cannot_be_replaced(archive: Archive) -> None:
    upload = ok(start(archive)).json()
    assert put(archive, upload, PDF) == 200
    check = f"/files/{upload['file_id']}/check"
    ok(archive.post(check))
    body = {"title": "Rules", "category": "other", "audience": "everyone"}
    added = ok(archive.post("/documents", {**body, "file_id": upload["file_id"]})).json()
    # The address still takes bytes for some minutes, and nobody ever sees them.
    assert put(archive, upload, PDF[:-1] + b"X") == 200
    ok(archive.post(check))
    url = ok(archive.link(added, archive.admin)).json()["url"]
    assert archive.admin.client.get(url).content == PDF


def test_a_file_belongs_to_whoever_sent_it_and_has_one_use(archive: Archive) -> None:
    body = {"title": "Rules", "category": "other", "audience": "everyone"}
    file = archive.file()
    refused(archive.post(f"/files/{file}/check", who=archive.secretary), 404, "resource.not_found")
    foreign = archive.post("/documents", {**body, "file_id": file}, archive.secretary)
    refused(foreign, 404, "resource.not_found")
    ok(archive.post("/documents", {**body, "file_id": file}))
    refused(archive.post("/documents", {**body, "file_id": file}), 409, "file.in_use")


def test_a_resident_may_not_fill_the_storage(
    archive: Archive, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(use_cases, "UPLOADS", 2)
    resident = archive.town.person(BIMAL, archive.society)
    body = {"file_name": "a.png", "content_type": TYPES["png"], "size": 5}
    for _ in range(2):
        ok(archive.post("/files", body, resident))
    refused(archive.post("/files", body, resident), 429, "request.too_many")
    for _ in range(3):
        ok(archive.post("/files", body))
    archive.town.clock.advance(timedelta(days=1))
    ok(archive.post("/files", body, archive.town.person(BIMAL)))


def test_without_a_storage_uploads_are_refused(archive: Archive) -> None:
    state = archive.admin.client.app.state  # type: ignore[attr-defined]
    state.files = None
    refused(start(archive), 503, "file.storage_unavailable")


def test_a_damaged_file_is_not_handed_out(archive: Archive) -> None:
    added = ok(archive.add("Contract", "committee")).json()
    with archive.town.app_db.society_transaction(context_for(archive.society), FakeAccess()) as uow:
        uow.session.execute(update(StoredFile).values(checksum="0" * 64))
    refused(archive.content(added, archive.admin), 503, "file.storage_unavailable")


def test_the_local_storage_stays_in_its_folder(files: LocalFiles, clock: FakeClock) -> None:
    files.write("a/b", b"x", "text/plain")
    assert files.read("a/b") == b"x"
    files.delete("a/b")
    files.delete("a/b")
    assert files.read("a/b") is None
    with pytest.raises(ValueError, match="inside"):
        files.read("../outside")


# Who reads what


def test_everybody_reads_exactly_what_is_meant_for_them(archive: Archive) -> None:
    flat, other = archive.flat("A-101"), archive.flat("A-102")
    owner_party, owner = archive.with_login("Owner", BIMAL)
    neighbour_party, neighbour = archive.with_login("Neighbour", DEVAN)
    tenant_party, tenant = archive.with_login("Tenant", EVA)
    child_party, child = archive.with_login("Daughter", FINN)
    guard = archive.town.person("9000000008", archive.society, "security_guard")
    accountant = archive.town.person("9000000009", archive.society, "accountant")
    ok(archive.own(flat, owner_party))
    ok(archive.own(other, neighbour_party))
    home = archive.move_in(flat, tenant_party)
    joining = {"party_id": child_party["id"], "relationship": "adult_child"}
    ok(archive.post(f"/occupancies/{home}/occupants", joining))
    added = {
        title: ok(archive.add(title, audience, **extra)).json()
        for title, audience, extra in (
            ("rules", "everyone", {}),
            ("accounts", "owners", {}),
            ("contract", "committee", {}),
            ("deed", "flat_owners", {"unit_id": flat}),
            ("agreement", "flat_home", {"unit_id": flat}),
        )
    }
    seen = {
        "secretary": archive.titles(archive.secretary),
        "owner": archive.titles(owner),
        "neighbour": archive.titles(neighbour),
        "tenant": archive.titles(tenant),
        "daughter": archive.titles(child),
        "guard": archive.titles(guard),
        "accountant": archive.titles(accountant),
    }
    assert seen == {
        # The papers of a flat are on the flat's page, not among their own.
        "secretary": {"rules", "accounts", "contract"},
        "owner": {"rules", "accounts", "deed", "agreement"},
        "neighbour": {"rules", "accounts"},
        "tenant": {"rules", "agreement"},
        "daughter": {"rules"},
        "guard": {"rules"},
        "accountant": {"rules"},
    }
    people = {
        "owner": owner,
        "neighbour": neighbour,
        "tenant": tenant,
        "daughter": child,
        "guard": guard,
        "accountant": accountant,
    }
    for name, person in people.items():
        for title, document in added.items():
            response = archive.content(document, person)
            if title in seen[name]:
                assert response.content == PDF
            else:
                refused(response, 404, "resource.not_found")
                refused(archive.link(document, person), 404, "resource.not_found")
        refused(person.inside(archive.society, "GET", "/documents"), 403, "access.denied")


def test_the_committee_does_not_see_the_papers_of_flats(archive: Archive) -> None:
    flat = archive.flat()
    ok(archive.own(flat, archive.party("Owner")))
    ok(archive.add("rules", "everyone"))
    deed = ok(archive.add("deed", "flat_owners", unit_id=flat)).json()
    chair = archive.town.person(DEVAN, archive.society, "chairman")
    assert [one["title"] for one in archive.get("/documents", chair)["items"]] == ["rules"]
    refused(
        chair.inside(archive.society, "GET", f"/documents/{deed['id']}"), 404, "resource.not_found"
    )
    refused(archive.content(deed, chair), 404, "resource.not_found")
    refused(archive.post("/documents", {}, chair), 422, "request.invalid")
    change = {"title": "x1", "category": "other", "audience": "everyone", "version": 1}
    refused(
        chair.inside(archive.society, "PUT", f"/documents/{deed['id']}", change),
        403,
        "access.denied",
    )
    assert len(archive.get(f"/documents?unit_id={flat}")["items"]) == 1


def test_a_buyer_does_not_see_the_papers_of_the_seller(archive: Archive) -> None:
    flat = archive.flat()
    seller_party, seller = archive.with_login("Seller", BIMAL)
    buyer_party, buyer = archive.with_login("Buyer", DEVAN)
    ok(archive.own(flat, seller_party))
    deed = ok(archive.add("deed", "flat_owners", unit_id=flat)).json()
    assert archive.titles(seller) == {"deed"}
    ok(archive.own(flat, buyer_party, since="2027-01-10"))
    assert archive.titles(buyer) == archive.titles(seller) == set()
    for person in (seller, buyer):
        refused(archive.content(deed, person), 404, "resource.not_found")
    assert archive.content(deed, archive.secretary).content == PDF


def test_a_paper_of_a_flat_needs_somebody_to_read_it(archive: Archive) -> None:
    flat = archive.flat()
    assert code_of(archive.add("deed", "flat_owners", unit_id=flat)) == "no_owner"
    assert code_of(archive.add("agreement", "flat_home", unit_id=flat)) == "nobody_lives_there"
    assert code_of(archive.add("deed", "everyone", unit_id=flat)) == "audience_unfit"
    assert code_of(archive.add("deed", "flat_owners")) == "audience_unfit"
    assert code_of(archive.add("deed", "everyone", category="flat_paper")) == "flat_needed"


def test_a_link_ends_and_a_restricted_document_has_none(archive: Archive) -> None:
    rules = ok(archive.add("rules", "everyone")).json()
    contract = ok(archive.add("contract", "committee")).json()
    resident = archive.town.person(BIMAL, archive.society)
    client = resident.client
    url = ok(archive.link(rules, resident)).json()["url"]
    opened = client.get(url)
    assert (opened.content, opened.headers["content-type"]) == (PDF, "application/pdf")
    assert opened.headers["content-disposition"].startswith('inline; filename="paper.pdf"')
    assert client.get(url.replace(rules["id"][:8], "0" * 8) + "0").status_code == 403
    archive.town.clock.advance(timedelta(minutes=5))
    assert client.get(url).status_code == 403

    assert (rules["restricted"], contract["restricted"]) == (False, True)
    refused(archive.link(contract, archive.admin), 409, "document.no_link")
    # Its address is worth nothing to somebody who copied it.
    path = f"/api/v1/societies/{archive.society}/documents/{contract['id']}/content"
    assert client.get(path).status_code == 401
    refused(archive.content(contract, resident), 404, "resource.not_found")
    assert archive.content(contract, archive.admin).content == PDF
    opened_by = archive.town.audited(archive.society)
    assert opened_by.count("documents.document.opened") == 1


# Keeping them


def test_a_new_version_replaces_the_last_one_which_is_kept(archive: Archive) -> None:
    resident = archive.town.person(BIMAL, archive.society)
    rules = ok(archive.add("rules", "everyone")).json()
    newer = small_pdf("Rules", ["Second"])
    body = {"version": 1, "file_id": archive.file(newer, "rules 2.pdf"), "change": "Rule 4"}
    path = f"/documents/{rules['id']}/versions"
    changed = ok(archive.post(path, body)).json()
    assert [(one["number"], one["change"], one["added_by"]) for one in changed["versions"]] == [
        (2, "Rule 4", "Somebody"),
        (1, None, "Somebody"),
    ]
    refused(archive.post(path, {**body, "file_id": archive.file()}), 409, "resource.changed")
    assert archive.content(rules, resident).content == newer
    refused(archive.content(rules, resident, "?number=1"), 404, "resource.not_found")
    assert archive.content(rules, archive.admin, "?number=1").content == PDF
    refused(archive.content(rules, archive.admin, "?number=3"), 404, "resource.not_found")


def test_a_withdrawn_document_stays_with_the_office(archive: Archive) -> None:
    resident = archive.town.person(BIMAL, archive.society)
    rules = ok(archive.add("rules", "everyone")).json()
    gone = ok(archive.post(f"/documents/{rules['id']}/withdraw", WHY)).json()
    assert gone["withdrawn_reason"] == WHY["reason"]
    assert archive.titles(resident) == set()
    refused(archive.link(rules, resident), 404, "resource.not_found")
    assert archive.get("/documents")["items"] == []
    assert len(archive.get("/documents?include_withdrawn=true")["items"]) == 1
    ok(archive.link(rules, archive.secretary))
    refused(archive.post(f"/documents/{rules['id']}/withdraw", WHY), 409, "document.withdrawn")


def test_readers_can_be_changed_but_not_for_a_paper_of_a_flat(archive: Archive) -> None:
    resident = archive.town.person(BIMAL, archive.society)
    contract = ok(archive.add("contract", "committee")).json()
    body = {"title": "Lift contract", "category": "legal", "version": 1}
    path = f"/documents/{contract['id']}"

    def change(where: str, **extra: Any) -> Any:
        return archive.admin.inside(archive.society, "PUT", where, {**body, **extra})

    assert archive.titles(resident) == set()
    ok(change(path, audience="everyone"))
    assert archive.titles(resident) == {"Lift contract"}
    refused(change(path, audience="committee"), 409, "resource.changed")

    flat = archive.flat()
    party = archive.party("Owner")
    ok(archive.own(flat, party))
    archive.move_in(flat, party, "owner")
    deed = ok(archive.add("deed", "flat_owners", unit_id=flat)).json()
    path = f"/documents/{deed['id']}"
    assert code_of(change(path, category="flat_paper", audience="flat_home")) == "audience_fixed"
    ok(change(path, category="flat_paper", audience="flat_owners", title="Sale deed"))


def test_lists_are_paged_searched_and_filtered(archive: Archive) -> None:
    for number in range(3):
        ok(archive.add(f"Circular {number}", "everyone"))
    ok(archive.add("50% rule", "everyone", category="bye_laws"))
    first = archive.get("/my-documents?limit=3")
    assert [one["title"] for one in first["items"]] == ["50% rule", "Circular 2", "Circular 1"]
    rest = archive.get(f"/my-documents?limit=3&cursor={first['next_cursor']}")
    assert ([one["title"] for one in rest["items"]], rest["next_cursor"]) == (["Circular 0"], None)
    assert len(archive.get("/documents?q=0%25")["items"]) == 1
    assert len(archive.get("/documents?category=circular")["items"]) == 3
    assert archive.get(f"/documents?unit_id={uuid.uuid7()}")["items"] == []


def test_a_suspended_society_reads_and_adds_nothing(archive: Archive) -> None:
    rules = ok(archive.add("rules", "everyone")).json()
    archive.town.set_status(archive.society, "suspended")
    ok(archive.link(rules, archive.admin))
    refused(start(archive), 409, "society.suspended")
    refused(archive.post(f"/documents/{rules['id']}/withdraw", WHY), 409, "society.suspended")
