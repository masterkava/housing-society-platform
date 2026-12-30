# society

The society's own details, its buildings and its flats.

- **Public**: `containing_nodes`, `current_jurisdiction`, `letterhead` for the top of a paper.
- **Surface**: `profile`, `structure-nodes` and `units` inside a society.

## Invariants

- A node stands only inside one of a higher kind: phase, then tower or building, then wing.
- Two current flats never have the same label. `a-101` and `A-101` are the same.
- A measurement holds from its date on. A new one ends or replaces the old one, which is kept.
- Each kind of measurement has one unit of measure. Areas are in square feet of the given kind.
- The first save of the profile fixes the version of the legal defaults (ADR-019).

A floor is a text on the flat, because nothing is managed for a floor.
