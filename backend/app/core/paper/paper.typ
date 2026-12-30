// How a bill, a receipt or a similar paper of a society looks. What it says comes from `Paper` in
// `__init__.py`. Every text arrives as a value, so nothing that a person typed is ever markup.
#let paper = json(bytes(sys.inputs.paper))

#let ink = rgb("#1d1a18")
#let quiet = rgb("#635b55")
#let line-colour = rgb("#ddd6cf")
#let brick = rgb("#a8321a")
#let bad = rgb("#9c1c1c")

#set document(title: paper.title + " " + paper.number, author: paper.society.name)
#set text(font: "Noto Sans", size: 9.5pt, fill: ink, lang: paper.language)
#set page(
  paper: "a4",
  margin: (x: 18mm, top: 16mm, bottom: 20mm),
  footer: context {
    set text(size: 8pt, fill: quiet)
    grid(
      columns: (1fr, auto),
      column-gutter: 8mm,
      paper.footer,
      if counter(page).final().first() > 1 [#paper.number · #counter(page).display("1/1", both: true)],
    )
  },
)
#set par(leading: 0.55em, spacing: 0.8em)
#set table(stroke: none, inset: (x: 0pt, y: 5pt))
#show heading: set text(size: 10.5pt)
#show heading: set block(above: 6mm, below: 2.5mm)
#show heading.where(level: 1): set text(size: 17pt)
#show heading.where(level: 1): set block(above: 0pt, below: 0pt)

// The society
#block(width: 100%, stroke: (bottom: 1.5pt + brick), inset: (bottom: 4mm), below: 6mm)[
  #text(size: 14pt, weight: "bold", paper.society.name)
  #if paper.society.lines.len() > 0 {
    set text(size: 8.5pt, fill: quiet)
    v(-1mm)
    paper.society.lines.map(one => [#one]).join(linebreak())
  }
]

// Which paper it is
#grid(
  columns: (1fr, auto),
  align: (left + bottom, right + bottom),
  heading(level: 1, paper.title),
  text(weight: "bold", paper.number),
)
#v(3mm)

#if paper.warning != none {
  block(
    width: 100%, stroke: 1pt + bad, radius: 3pt, inset: 3mm, below: 5mm,
    text(fill: bad, weight: "bold", paper.warning),
  )
}

// Who, when and how much
#grid(
  columns: (1fr, auto),
  column-gutter: 8mm,
  table(
    columns: (auto, 1fr),
    column-gutter: 5mm,
    inset: (x: 0pt, y: 2.5pt),
    ..paper.facts.map(((name, value)) => (text(fill: quiet, name), [#value])).flatten(),
  ),
  if paper.amount != none {
    block(stroke: 1pt + brick, radius: 3pt, inset: 4mm, align(right)[
      #text(size: 8.5pt, fill: quiet, paper.amount.name) \
      #text(size: 18pt, weight: "bold", paper.amount.value)
      #if paper.amount.below != none [\ #text(size: 8.5pt, paper.amount.below)]
    ])
  },
)

#let figures(one) = {
  let right-from = one.columns.len() - one.figures
  if one.title != none { heading(level: 2, one.title) } else { v(3mm) }
  table(
    // The first column says what it is, and takes the room that is left.
    columns: range(one.columns.len()).map(at => if at < calc.max(right-from, 1) { 1fr } else { auto }),
    column-gutter: 4mm,
    align: (at, _) => if at < right-from { left } else { right },
    table.hline(stroke: 1pt + ink),
    table.header(..one.columns.map(name => text(size: 8.5pt, fill: quiet, name))),
    table.hline(stroke: 0.5pt + line-colour),
    ..one
      .rows
      .map(row => (..row.enumerate().map(((at, cell)) => if at == 0 { [#cell] } else if at < right-from {
        text(size: 8.5pt, fill: quiet, cell)
      } else { [#cell] }), table.hline(stroke: 0.5pt + line-colour)))
      .flatten(),
    ..one
      .sums
      .map(sum => (
        table.cell(colspan: one.columns.len() - 1, align: left, text(
          weight: if sum.strong { "bold" } else { "regular" }, sum.name,
        )),
        text(weight: if sum.strong { "bold" } else { "regular" }, sum.value),
      ))
      .flatten(),
  )
}

#for one in paper.tables { figures(one) }

#for note in paper.notes {
  block(breakable: false, above: 7mm)[
    #if note.title != none { heading(level: 2, note.title) } else { v(2mm) }
    // The lines stay as they were typed.
    #note.text.split("\n").map(one => [#one]).join(linebreak())
  ]
}
