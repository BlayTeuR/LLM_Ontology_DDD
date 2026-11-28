"""LLM semantic check: a NEW artifact (.ttl) against the EXISTING knowledge graph.

    python neo4j_knowledge_graph/semantic_check/check_semantics.py examples/insurance/insurance.ttl
    python neo4j_knowledge_graph/semantic_check/check_semantics.py v2.ttl --existing v1.ttl   # existing graph read from a file (no Neo4j)
    python neo4j_knowledge_graph/semantic_check/check_semantics.py v2.ttl --dry-run           # print the prompt, no API call

Exit code: 0 CONSISTENT, 1 CONFLICTS_FOUND, 2 technical error, or UNVERIFIED (every proposed conflict failed the checks of make_report).
Needs OPENAI_API_KEY and OPENAI_MODEL in .env (and NEO4J_PASSWORD unless --existing is used).
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime

from dotenv import load_dotenv
from rdflib import Graph, Literal, RDF, URIRef

load_dotenv()

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(HERE, "runs")
NEO4J_URI = "bolt://localhost:7687"
BOOKKEEPING = {"sourceFile", "generatedBy", "uri"}

SYSTEM_PROMPT = """You review the ubiquitous language of a Domain-Driven Design project.

You receive two descriptions of a model. Each line is one element:
  id | type | name | properties | links
- NEW ARTIFACT: elements just produced from a modelling source, not yet accepted.
- EXISTING GRAPH: elements already accepted in the knowledge graph (may be empty).
The ids (e1, e2, ...) are the only way to designate an element: use nothing else.
The EXISTING GRAPH may be empty. Even then, compare the elements of the NEW ARTIFACT with each other: conflicts between two bounded contexts of the new artifact are in scope.

Find semantic conflicts, of exactly three kinds:
- homonym: the same term (or a very similar one) designates DIFFERENT concepts, in two bounded contexts or twice in one context. Compare attributes, types, aggregates and responsibilities, not only names.
- synonym: DIFFERENT terms designate the SAME concept (similar attributes, role and responsibilities).
- relation: a Context Map relationship contradicts the models, for example a downstream context refers to a term the upstream context does not expose, or the declared roles (OHS, PL, ACL, CF) do not match what the models do (a relationship lists in `exposesAggregate` the aggregates of the UPSTREAM context; check whether elements of the downstream context refer, through `refersTo`, to elements of an upstream aggregate that is not in that list).

Rules:
- A difference between two bounded contexts is NOT a conflict by itself: contexts may legitimately model a concept differently. It becomes a conflict only when it is implicit, that is, when no Context Map relationship between the two contexts documents it (anticorruption layer, published language...). Inside ONE bounded context, a homonym or a synonym is always worth reporting.
- Attributes are scoped by their entity: the same attribute name (id, identifier, name...) in different entities is not a homonym.
- Report only conflicts that involve at least one element of the NEW ARTIFACT (a conflict between two elements of the new artifact counts).
- Ground every conflict in the data: in `evidence`, cite the elements and the observed difference. Never invent an element, an id or a property.
- A conflict involves at least two ids. Cite the 2 to 4 core elements in conflict (for example the two entities, or the entity and the relationship); do not list their attributes or their containers.
- If you find nothing, return an empty list. Do not pad the answer.
- confidence: high = explicit in the data; medium = plausible, a human must decide; low = weak signal.
- suggestion: one concrete action (rename, add a relationship or an anticorruption layer, merge...).
- summary: two sentences at most, for a human reader."""

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "conflicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["homonym", "synonym", "relation"]},
                    "involves": {"type": "array", "items": {"type": "string"}},
                    "evidence": {"type": "string"},
                    "suggestion": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                },
                "required": ["type", "involves", "evidence", "suggestion", "confidence"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "conflicts"],
    "additionalProperties": False,
}

def local(term):
    """Last segment of an IRI: 'https://x/ddd#hasAggregate' -> 'hasAggregate'."""
    return str(term).rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def elements_from_ttl(path):
    """Return (elements, source files) read from a .ttl artifact."""
    g = Graph().parse(path, format="turtle")
    els, sources = {}, set()
    for s in set(g.subjects(RDF.type, None)):
        if isinstance(s, URIRef):
            els[str(s)] = {"type": local(sorted(g.objects(s, RDF.type))[0]), "props": {}, "links": []}
    for s, p, o in g:
        if str(s) not in els or p == RDF.type:
            continue
        name = local(p)
        if name == "sourceFile":
            sources.add(str(o))
            els[str(s)]["source"] = str(o)      # lets --existing drop the elements being replaced
        if name in BOOKKEEPING:
            continue
        if isinstance(o, Literal):
            els[str(s)]["props"].setdefault(name, []).append(str(o))
        else:
            els[str(s)]["links"].append((name, str(o)))
    return els, sources


def elements_from_neo4j(exclude_sources):
    """Read the accepted graph from Neo4j, without the nodes of the sources being replaced."""
    from neo4j import GraphDatabase
    els = {}
    with GraphDatabase.driver(NEO4J_URI, auth=("neo4j", os.getenv("NEO4J_PASSWORD", ""))) as driver:
        driver.verify_connectivity()
        with driver.session() as session:
            nodes = session.run(
                "MATCH (n:Resource) "
                "WHERE NOT n:Conflict AND NOT any(f IN $src WHERE f IN coalesce(n.sourceFile, [])) "
                "RETURN n.uri AS uri, labels(n) AS labels, properties(n) AS props",
                src=sorted(exclude_sources))
            for r in nodes:
                labels = [l for l in r["labels"] if l != "Resource"]
                props = {k: [str(x) for x in (v if isinstance(v, list) else [v])]
                         for k, v in r["props"].items() if k not in BOOKKEEPING}
                els[r["uri"]] = {"type": "/".join(labels) or "?", "props": props, "links": []}
            rels = session.run(
                "MATCH (a:Resource)-[r]->(b:Resource) WHERE a.uri IN $uris "
                "RETURN a.uri AS s, type(r) AS p, b.uri AS o", uris=list(els))
            for r in rels:
                if r["o"] in els:                      # keep edges between accepted elements only
                    els[r["s"]]["links"].append((r["p"], r["o"]))
    return els

def element_id(ids, iri):
    """Short stable id (e1, e2...) for an IRI; the same IRI always gets the same id."""
    if iri not in ids:
        ids[iri] = f"e{len(ids) + 1}"
    return ids[iri]


def render(els, ids):
    """One line per element: id | type | name | properties | links."""
    if not els:
        return "(empty)"
    lines = []
    for iri, e in sorted(els.items(), key=lambda kv: (kv[1]["type"], kv[0])):
        props = dict(e["props"])
        name = " / ".join(props.pop("name", ["?"]))
        text = "; ".join(f"{k}={' / '.join(v)}" for k, v in sorted(props.items()))
        links = "; ".join(f"{p}->{element_id(ids, t)}" for p, t in sorted(e["links"]))
        lines.append(f"{element_id(ids, iri)} | {e['type']} | {name} | {text} | {links}")
    return "\n".join(lines)


def build_user_prompt(new, old, ids):
    new_text = render(new, ids)          # rendered first so that ids are assigned in a stable order
    old_text = render(old, ids)
    return f"## NEW ARTIFACT\n{new_text}\n\n## EXISTING GRAPH\n{old_text}\n"

def call_llm(system, user, model):
    """Return the raw JSON text answered by the model (structured output)."""
    from openai import OpenAI              # imported here so that --dry-run needs neither the package nor the key
    resp = OpenAI().chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_schema",
                         "json_schema": {"name": "semantic_check", "strict": True, "schema": SCHEMA}},
    )
    msg = resp.choices[0].message
    if msg.refusal:
        raise RuntimeError(f"the model refused to answer: {msg.refusal}")
    return msg.content

def describe(iri, new, old, ids_by_iri):
    e, origin = (new.get(iri), "new") if iri in new else (old.get(iri), "existing")
    return {"id": ids_by_iri[iri], "iri": iri, "origin": origin,
            "type": e["type"] if e else "?", "name": " / ".join(e["props"].get("name", ["?"])) if e else "?"}


def make_report(data, ids, new, old, model, source):
    """Check the LLM answer against the data it was given, then build the human-readable report."""
    iri_of = {v: k for k, v in ids.items()}
    conflicts, ignored = [], []
    for c in data["conflicts"]:
        unknown = [i for i in c["involves"] if i not in iri_of]
        distinct = sorted(set(c["involves"]))
        if unknown:
            ignored.append({"reason": f"unknown ids: {unknown}", "proposal": c})
        elif len(distinct) < 2:
            ignored.append({"reason": "fewer than two distinct elements", "proposal": c})
        elif not any(iri_of[i] in new for i in distinct):
            ignored.append({"reason": "no element of the new artifact", "proposal": c})
        else:
            iris = sorted(iri_of[i] for i in distinct)
            key = c["type"] + "|" + "|".join(iris)
            conflicts.append({
                "id": "conflict-" + hashlib.sha1(key.encode()).hexdigest()[:10],
                "type": c["type"], "confidence": c["confidence"],
                "involves": [describe(i, new, old, ids) for i in iris],
                "evidence": c["evidence"], "suggestion": c["suggestion"],
                "status": "proposed", "detectedBy": "llm",
            })
    return {
        "verdict": "CONFLICTS_FOUND" if conflicts else ("UNVERIFIED" if ignored else "CONSISTENT"),
        "summary": data["summary"],
        "source": source, "model": model,
        "elements": {"new": len(new), "existing": len(old)},
        "conflicts": conflicts,
        "ignored": ignored,
    }


def print_report(report, path):
    print(f"{report['verdict']} | {len(report['conflicts'])} conflict(s) | {report['summary']}")
    for c in report["conflicts"]:
        names = "  <->  ".join(f"{x['name']} ({x['type']}, {x['origin']})" for x in c["involves"])
        print(f"  [{c['confidence']}] {c['type']}: {names}")
        print(f"      {c['evidence']}")
        print(f"      -> {c['suggestion']}")
    if report["ignored"]:
        print(f"  {len(report['ignored'])} proposal(s) ignored (see the report): the answer did not match the data")
    print(f"Report: {path}")


def save(run, name, text):
    with open(os.path.join(run, name), "w", encoding="utf-8") as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser(description="Semantic check of a new .ttl against the existing graph.")
    ap.add_argument("ttl", help="NEW artifact (.ttl produced by the converter)")
    ap.add_argument("--existing", nargs="+", metavar="TTL",
                    help="read the existing graph from these .ttl files instead of Neo4j")
    ap.add_argument("--dry-run", action="store_true", help="print the prompt and stop (no API call)")
    args = ap.parse_args()

    try:
        new, sources = elements_from_ttl(args.ttl)
    except Exception as e:
        print(f"Error: cannot read the new artifact {args.ttl}: {e}", file=sys.stderr)
        return 2
    if not sources:
        print("Error: no ddd:sourceFile in the .ttl", file=sys.stderr)
        return 2
    try:
        if args.existing:
            old = {}
            for path in args.existing:
                els, _ = elements_from_ttl(path)
                # same rule as the Neo4j mode: the new artifact replaces what comes from the same source file
                old.update({iri: e for iri, e in els.items() if e.get("source") not in sources})
        else:
            old = elements_from_neo4j(sources)
    except Exception as e:
        print(f"Error: cannot read the existing graph (Docker running? NEO4J_PASSWORD?): {e}", file=sys.stderr)
        return 2

    shared = [iri for iri in old if iri in new]
    if shared:      # the structural check (reasoner/, --existing) reports it; here the new definition is kept so the prompt stays readable
        print(f"Warning: {len(shared)} existing element(s) from another source file share their IRI with the new artifact; "
              f"the new definition is used.", file=sys.stderr)
    old = {iri: e for iri, e in old.items() if iri not in new}   # same IRI in both: the new definition wins
    for e in old.values():                                       # same as the Neo4j mode: no edge towards a removed element
        e["links"] = [(p, t) for p, t in e["links"] if t in old]
    ids = {}
    user_prompt = build_user_prompt(new, old, ids)
    if args.dry_run:
        print(SYSTEM_PROMPT, "\n\n", user_prompt, sep="")
        print(f"[{len(new)} new / {len(old)} existing elements, about {(len(SYSTEM_PROMPT) + len(user_prompt)) // 4} tokens]")
        return 0

    model = os.getenv("OPENAI_MODEL")
    if not model:
        print("Error: OPENAI_MODEL is not set (.env)", file=sys.stderr)
        return 2
    run = os.path.join(RUNS, datetime.now().strftime("%Y%m%d-%H%M%S") + "_" + os.path.splitext(os.path.basename(args.ttl))[0])
    os.makedirs(run, exist_ok=True)
    save(run, "prompt.txt", SYSTEM_PROMPT + "\n\n" + user_prompt)
    try:
        raw = call_llm(SYSTEM_PROMPT, user_prompt, model)
        save(run, "response.json", raw)          # the paid answer is on disk before anything else can fail
        report = make_report(json.loads(raw), ids, new, old, model, ", ".join(sorted(sources)))
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    save(run, "report.json", json.dumps(report, indent=2, ensure_ascii=False))
    print_report(report, os.path.join(run, "report.json"))
    if report["verdict"] == "UNVERIFIED":
        return 2
    return 1 if report["conflicts"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:          # an unhandled error must not exit 1 (= CONFLICTS_FOUND)
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)