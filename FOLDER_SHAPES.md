# Folder shapes — audit and node cards

Every agent workspace recurs in one of five shapes. Name the shape
before restructuring; the shape decides what "organized" means.

| Shape | Unit | Reach for it when |
|---|---|---|
| Pipeline | one run | same steps repeat, a deliverable leaves each run (`01_research > 02_script > 03_production`) |
| Record library | one record | records accumulate (sources, documents, clients, sessions); a stable second brain |
| Knowledge bundle | the knowledge | the product is what is known (brand, decks, linked notes); shifts over time, projects inside |
| Context map | one node | an organization as a graph; where to find everything (meta, teams, governance, jobs, processes, data, patterns) |
| System map | one module | a body of work as an edit graph; how a codebase flows together |

Classify any tree, read-only:

```
python -m kevoroom.folder_shapes <path> [--html report.html] [--json]
```

It scores all five shapes from on-disk signals and names gaps: no
catalog, a catalog carrying content, root markdown sprawl, pipeline
stages without an `output/` handoff, maps without node cards, record
shelves without a template. Node evidence comes from the generated card
structure in Markdown, regardless of filename. A record template is a
nonblank file named for a template (or inside a template folder) within
a record shelf. Empty folders alone do not count. File-content checks
inspect only regular, non-symlink file prefixes up to 64 KiB; the catalog
warning means the scan observed more than 80 lines, not an exact total.

## Node card template (context map / system map)

One card per node, edges name other nodes — never prose about them.

```markdown
# Node: <name>
Shape: context_map

## In
- <what enters, from which node>

## Movement
- <what happens here, in order>

## Out
- <what leaves, to which node>

## Edges
- <node name>
```

`kevoroom.folder_shapes.node_card(...)` generates the same card.
