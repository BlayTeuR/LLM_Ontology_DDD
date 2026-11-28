# Reasoner (HermiT) and SHACL

Checks that an artifact (`.ttl` produced by the CML converter) is structurally valid against the DDD metamodel (`metamodel/ddd-metamodel.ttl` and its Conflict module `metamodel/ddd-conflict.ttl`), alone or together with the artifacts already validated in the knowledge graph (KG). HermiT is the OWL reasoner embedded in [Owlready2](https://owlready2.readthedocs.io); SHACL is checked with pySHACL.

## Requirements

- Java (same as for `cm`), Python 3.x
- `pip install -r requirements.txt`

## Usage

Run from the repository root:

```
python reasoner/reason.py examples/insurance/insurance.ttl
python reasoner/mutate.py
python reasoner/validate_shacl.py examples/insurance/insurance.ttl
```

To check a new artifact together with the artifacts already validated in the KG (the `.ttl` files that were loaded), add `--existing` (files, glob patterns or folders). See [Checking against the KG](#checking-against-the-kg---existing).

```
python reasoner/reason.py new.ttl --existing accepted/
python reasoner/validate_shacl.py new.ttl --existing accepted/a.ttl accepted/b.ttl
```

`reason.py` exits with `0` (COHERENT) or `1` (INCOHERENT), and `2` if a file (artifact or metamodel) cannot be read. `--tbox <files>` overrides the metamodel files.
`validate_shacl.py` exits with 0 (CONFORMS), 1 (NON-CONFORMING) or 2 (unreadable file) and prints one line per violation. `--tbox <files>` and `--shapes <files>` override the metamodel and the SHACL shapes (by default: `ddd-metamodel.ttl` + `ddd-conflict.ttl`, `shapes.ttl` + `shapes-conflict.ttl`).

`mutate.py` is the negative test: it copies `insurance.ttl`, injects one faulty triple per case, runs `reason.py` and `validate_shacl.py` on each copy and compares both results with the expected ones.

| Case | Injected error | HermiT | SHACL |
|---|---|---|---|
| `00_baseline` | none (control) | COHERENT | CONFORMS |
| `01_entity_valueobject` | an Entity is also a ValueObject | INCOHERENT | CONFORMS |
| `02_bc_aggregate` | a BoundedContext is also an Aggregate | INCOHERENT | NON-CONFORMING |
| `03_two_roots` | an Aggregate contains two RootEntity | INCOHERENT | NON-CONFORMING |
| `04_no_root` | an Aggregate has no RootEntity | COHERENT | NON-CONFORMING |
| `05_bad_bctype` | a BoundedContext has an invalid bcType | COHERENT | NON-CONFORMING |
| `06_no_name` | an Aggregate has no name | COHERENT | NON-CONFORMING |
| `07_unknown_ref` | an Attribute refers to an unknown term | COHERENT | NON-CONFORMING |
| `08_team_aggregate` | a Team has an Aggregate | INCOHERENT | CONFORMS |
| `09_owner_not_team` | an Aggregate is owned by a BoundedContext | INCOHERENT | NON-CONFORMING |
| `10_aggregate_upstream` | an Aggregate is the upstream of a relationship | INCOHERENT | NON-CONFORMING |
| `11_no_upstream` | a relationship has no upstream context | COHERENT | NON-CONFORMING |

## Checking against the KG (`--existing`)

### Why

Checking each new artifact alone cannot see an error that comes from the combination. Example: an artifact B already in the KG exposes the aggregate `Customers` of an artifact A (`exposesAggregate`). A new version of A renames `Customers` to `Clients`. The new version of A is valid alone, but it breaks B. Checked alone, B is even rejected (its target is unknown): it can only be validated together with A.

| Checked | HermiT | SHACL |
|---|---|---|
| new A alone (renamed aggregate) | COHERENT | CONFORMS |
| B + A before the change | COHERENT | CONFORMS |
| **B + new A** | COHERENT | **NON-CONFORMING**: `exposesAggregate` must point to a known Aggregate |

This example uses a hand-written artifact B: such a cross-artifact `exposesAggregate` is not produced by the current CML converter (see [When it matters](#when-it-matters)).

### The rule: the intended state of the KG

The checked graph is the intended state of the KG after the load (`reasoner/kg_view.py`):

```
view = existing artifacts
       - every node whose ddd:sourceFile is replaced by the new artifact
       + the new artifact
```

It uses the same node replacement rule as the Neo4j loader (`neo4j_knowledge_graph/load_ttl_to_neo4j.py`), which deletes the nodes of the replaced source files, then imports the new artifact. A node is removed as a whole, whichever existing file describes it. Triples of other artifacts that point to a removed node are kept on purpose: they are the broken references the check must find. Neo4j itself does not keep these links today (see [Scope and limits](#scope-and-limits)).

### Replacement by source file, not by IRI

| | By `sourceFile` (used) | By IRI (rejected) |
|---|---|---|
| Rule | remove all nodes of the replaced source file, then add the new artifact | remove only the existing nodes whose IRI is in the new artifact |
| `Customers` renamed `Clients` | the old `Customers` disappears with the old version | the old `Customers` stays: its IRI is not in the new artifact |
| Reference of B to `Customers` | reported as broken | still satisfied by the stale element: **CONFORMS**, a false assurance |
| What it checks | the intended state of the KG after the load | a graph that keeps stale elements |

An IRI shared with **another** source file is not overwritten: it stays merged in the view, and is reported (a node must have a single `ddd:sourceFile`; an aggregate with two roots from two sources is INCOHERENT).

### What it detects

| Error | Alone | With `--existing` |
|---|---|---|
| A modification removes or renames an element that another artifact refers to, or changes it to a type the reference does not allow | not detected | detected (SHACL, typed references) |
| An artifact refers to an element defined in another artifact | rejected by mistake | accepted if the target exists |
| Two sources define the same aggregate with two different roots | not detected | detected (HermiT and SHACL) |
| An IRI is described by two source files | not detected | detected (SHACL) |

### Examples

The new artifact replaces its own previous version (same `sourceFile`): everything of the old version is dropped.

```
$ python reasoner/reason.py examples/insurance/insurance.ttl --existing examples/insurance/insurance.ttl
Merged triples: 1287 | individuals: 110
KG view: 648 triples of the replaced source(s) dropped (insurance.cml)
COHERENT (0.7s) | unsatisfiable classes: 0
```

Two different sources describe the same elements (`customer_frontend.cml` is an excerpt of `insurance.cml` with the same IRIs): the shared nodes have two source files.

```
$ python reasoner/validate_shacl.py examples/customer_frontend/customer_frontend.ttl --existing examples/insurance/insurance.ttl
NON-CONFORMING | 12 violation(s) | KG view: 0 triples of the replaced source(s) dropped (customer_frontend.cml)
  ...
  - CustomerManagementContext/Customers/Customer: Node without a single ddd:sourceFile: a node must belong to exactly one source (...)
  ...
```

### When it matters

When artifacts describe the same elements or refer to each other.

- **Same elements, different sources** (second example above): an artifact can be valid alone while the view is not.
- **References between artifacts**: the current CML converter does not produce them, because CML `import` is not supported (observed with cm 6.12.0 on Windows, as the converter runs it). In a project split into several files, a Context Map entry, an attribute reference (`- X x`) or an `implements` that points to another file makes the conversion **fail** (no artifact). A cross-file `owner` is dropped, with only the general import warning. The same constructs in a single file are converted. References between artifacts can therefore only come from hand-written artifacts, or from future routes (user stories, diagrams).

If the KG holds only one single-file source, replacing it as a whole leaves nothing else in the view: checking the new artifact alone is then enough.

### Cost

Indicative times, measured once on one machine, on copies of the Insurance artifact with independent IRIs:

| Individuals | HermiT | SHACL |
|---|---|---|
| 110 | 1.0 s | 0.5 s |
| 440 | 1.4 s | 0.6 s |
| 880 | 2.5 s | 0.8 s |
| 2,200 | 10.8 s | 1.3 s |
| 4,400 | out of memory after 45 s | 2.4 s |

HermiT time grows faster than linearly (probably the `AllDifferent` axiom over all individuals; to be confirmed). Keep the view to one project.

## How it works

1. With `--existing`, `kg_view.py` builds the view described above; without it, the view is the artifact itself.
2. The metamodel files (TBox: core metamodel and Conflict module, merged without following `owl:imports`) and the view (ABox) are merged with rdflib into a temporary N-Triples file (Owlready2 cannot read Turtle).
3. An `owl:AllDifferent` axiom over all individuals of the view is added to that file. OWL does not assume that distinct names are distinct things: without it, two roots in one Aggregate would be merged into one instead of being reported.
4. The file is loaded in Owlready2 and `sync_reasoner_hermit()` is run. `validate_shacl.py` validates the same view against the shapes, with the metamodel as ontology graph (so that class hierarchies are known).

## Scope and limits

- HermiT checks typing, disjointness and upper bounds. It does not check lower bounds ("at least one root"): OWL works under the open-world assumption, those rules belong to SHACL (`metamodel/shapes.ttl` and `shapes-conflict.ttl`, checked by `validate_shacl.py`).
- Without `--existing`, one file at a time: an inconsistency that only appears when artifacts are combined is not detected.
- The existing artifacts are given as `.ttl` files (the accepted artifacts). Reading them back from Neo4j is not implemented: n10s is configured with `handleVocabUris: "IGNORE"`, which does not keep the vocabulary IRIs.
- **Neo4j can differ from the checked view for links between artifacts.** The loader uses `DETACH DELETE`: the relationships from other artifacts to a replaced node are removed from Neo4j and not created again, even if the new version keeps the target (deduced from the loader and Cypher; not run against Neo4j). The view keeps them, so Neo4j differs from it until the dependent artifacts are loaded again, and loading them can in turn detach links pointing to them.
- An entity without an aggregate, or an aggregate without a bounded context (for example left behind by a removed parent), is not reported: no shape requires it yet.
- If HermiT crashes (for example out of memory), `reason.py` exits with `1`, like INCOHERENT. Not handled yet.
- The result does not gate the Neo4j loading: the commands are run separately.
