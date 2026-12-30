# /// script
# dependencies = ["openpyxl==3.1.5"]
# ///
"""Writes public/society-list-example.xlsx, the example that the import page offers.

    uv run apps/admin-web/scripts/society_list_example.py

Everybody in it is invented."""

from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

TITLES = {
    "Wing": 8, "Flat no": 9, "Floor": 7, "Carpet area (sq ft)": 12, "Name of the owner": 24,
    "Joint owner": 22, "Mobile number": 14, "Email": 24, "Owner since": 13, "Occupied by": 13,
    "Tenant": 20, "Tenant mobile number": 14, "Tenant since": 13, "Member number": 10,
    "Share certificate no": 12, "Number of shares": 10, "Arrears": 12, "Interest on arrears": 12,
    "Arrears since": 13, "Paid in advance": 12,
}  # fmt: skip
NONE = None
ROWS = [
    ["A", 101, 1, 612, "Asha Example", "Bimal Example", "9000000001", "asha@example.com",
     date(2019, 3, 12), "Owner", NONE, NONE, NONE, "1", "C-1", 10, 12500, 850, date(2025, 10, 10)],
    ["A", 102, 1, 540.5, "Chitra Example", NONE, "9000000002", NONE, date(2021, 7, 1), "Tenant",
     "Devan Example", "9000000003", date(2026, 6, 1), "2", "C-2", 10],
    ["A", 201, 2, 612, "Esha Example", NONE, "9000000004", NONE, NONE, "Owner", NONE, NONE, NONE,
     "3", "C-3", 10, NONE, NONE, NONE, 3000],
    ["B", 101, 1, 455, "Farhan Example", NONE, "9000000005", NONE, NONE, "Vacant"],
]  # fmt: skip
HELP = [
    "Write one line for each flat, and delete the invented ones.",
    "Only the number of the flat and the name of the owner are needed. Leave the rest empty if you do not know it.",
    "Wing: leave the column out if there is only one building.",
    "Joint owner: more names can stand in one cell, with & between them.",
    "Occupied by: Owner, Tenant or Vacant.",
    "Arrears: what the flat owed in the old books, without interest. The accountant checks it before it counts.",
    "The titles may have other names. The page shows how it understood them.",
]

book = Workbook()
sheet = book.active
sheet.title = "Flats"
sheet.append(list(TITLES))
for row in ROWS:
    sheet.append(row)
for place, width in enumerate(TITLES.values(), 1):
    letter = get_column_letter(place)
    sheet.column_dimensions[letter].width = width
    title = sheet.cell(1, place)
    title.font = Font(bold=True, color="FFFFFF")
    title.fill = PatternFill("solid", fgColor="8A3B1E")
    title.alignment = Alignment(wrap_text=True, vertical="center")
    # Room for a whole society, so that typed days and numbers look the same as the examples.
    for number in range(2, 302):
        cell = sheet.cell(number, place)
        if list(TITLES)[place - 1].endswith("since"):
            cell.number_format = "DD/MM/YYYY"
        elif "obile" in list(TITLES)[place - 1]:
            cell.number_format = "@"
sheet.row_dimensions[1].height = 34
sheet.freeze_panes = "C2"
notes = book.create_sheet("How to fill it in")
notes.column_dimensions["A"].width = 100
for line in HELP:
    notes.append([line])
    notes.cell(notes.max_row, 1).alignment = Alignment(wrap_text=True)
book.properties.creator = "Society office"
book.save(Path(__file__).parent.parent / "public" / "society-list-example.xlsx")
