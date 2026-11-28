"""CML -> OWL artifact (Turtle), from the JSON exported by the official parser.

Library only: build(j) turns the JSON into an rdflib graph. The command line entry
point is main_cml_to_ttl.py (CML -> JSON -> TTL). Only rdflib and iri.py are needed
here. Logical consistency is checked with reasoner/reason.py.

The JSON is the only input; IRIs come from iri.mint; nothing is guessed.
Anything that cannot be converted is REPORTED (warnings), never silently dropped;
whatever makes the artifact inconsistent is an ERROR.
No line number: the generator does not expose them (ddd:sourceLine absent).
"""
import os
from collections import Counter, defaultdict

from rdflib import Graph, Literal, RDF, URIRef

import iri

D = iri.D
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)       # project root (parent of src/)
SUBDOMAIN = {"CORE_DOMAIN": D.CoreDomain, "SUPPORTING_DOMAIN": D.SupportingSubdomain,
             "GENERIC_SUBDOMAIN": D.GenericSubdomain}
ROLE = {"OHS": D.OpenHostService, "PL": D.PublishedLanguage,
        "ACL": D.AnticorruptionLayer, "CF": D.Conformist}
UNSET = {"", "UNDEFINED"}      # cm's default value when nothing is written
# kind (JSON) -> (class, property linking the aggregate to the term)
TERM = {"value_object": (D.ValueObject, D.containsValueObject),
        "domain_event": (D.DomainEvent, D.containsDomainEvent)}

class BuildError(Exception):
    pass


def resolve(name, bc, agg, declared):
    """Scoping rule for a reference written by its simple name: the declaration of the same
    aggregate, else of the same context, else the only one of the file.
    Return (declaration or None, candidates of the first non-empty scope)."""
    found = declared.get(name, [])
    for scope in ([d for d in found if d[:2] == (bc, agg)],
                  [d for d in found if d[0] == bc],
                  found):
        if scope:
            return (scope[0] if len(scope) == 1 else None), scope
    return None, []


def build(j):
    g = Graph()
    g.bind("ddd", D)
    src, seen = os.path.basename(j["file"].replace("\\", "/")), {}
    rep = {"counts": Counter(), "warnings": []}
    aggs = {}                     # (bc, agg) -> IRI
    declared = defaultdict(list)  # object name -> [(bc, agg, term IRI or None if not converted)]
    refs = []                     # references to resolve once all terms are created
    team_names = {b["name"] for b in j["bounded_contexts"] if b["type"] == "TEAM"}

    def node(uri, cls, name):
        if uri in seen:
            raise BuildError(f"'{name}' and '{seen[uri]}' produce the same IRI: {uri}")
        seen[uri] = name
        u = URIRef(uri)
        g.add((u, RDF.type, cls))
        if name:
            g.add((u, D.name, Literal(name)))
        g.add((u, D.sourceFile, Literal(src)))
        g.add((u, D.generatedBy, Literal("cml-converter")))
        rep["counts"][str(cls).split("#")[-1]] += 1
        return u

    if j["imports"]:
        rep["warnings"].append(f"{len(j['imports'])} import(s) NOT followed (export each file "
                               f"separately): {', '.join(j['imports'])}")
    for item in j["not_converted"]:
        rep["warnings"].append(f"{item['where']}: {item['what']} -> not converted")

    for d in j["domains"]:
        du = node(iri.mint("domain", d["name"]), D.Domain, d["name"])
        for s in d["subdomains"]:
            if s["type"] not in SUBDOMAIN:
                rep["warnings"].append(f"subdomain {s['name']}: unknown type '{s['type']}' -> Subdomain")
            g.add((du, D.hasSubdomain,
                   node(iri.mint("subdomain", s["name"]), SUBDOMAIN.get(s["type"], D.Subdomain), s["name"])))
            for name in s["entities"]:    # not converted, but it counts for the scoping rule
                declared[name].append((None, s["name"], None))

    for bc in j["bounded_contexts"]:
        for name in bc["loose_objects"]:  # outside any aggregate: not converted, but it counts too
            declared[name].append((bc["name"], None, None))
        if bc["type"] == "TEAM":      # a team is an organizational unit, not a model context
            node(iri.mint("team", bc["name"]), D.Team, bc["name"])
            for a in bc["aggregates"]:    # ignored below, but its objects count for the scoping rule
                for o in a["objects"]:
                    declared[o["name"]].append((bc["name"], a["name"], None))
            lost = [label for label, value in (("aggregates", bc["aggregates"]), ("implements", bc["implements"]),
                                               ("responsibilities", bc["responsibilities"]),
                                               ("domainVisionStatement", bc["domain_vision_statement"]),
                                               ("implementationTechnology", bc["implementation_technology"]))
                    if value]
            if lost:
                rep["warnings"].append(f"team {bc['name']}: {', '.join(lost)} ignored (a Team has none of these)")
            continue
        b, bn = node(iri.mint("bc", bc["name"]), D.BoundedContext, bc["name"]), bc["name"]
        if bc["domain_vision_statement"]:
            g.add((b, D.domainVisionStatement, Literal(bc["domain_vision_statement"])))
        if bc["type"] not in UNSET:
            g.add((b, D.bcType, Literal(bc["type"])))
        if bc["implementation_technology"]:
            g.add((b, D.implementationTechnology, Literal(bc["implementation_technology"])))
        for x in bc["responsibilities"]:
            g.add((b, D.responsibility, Literal(x)))
        for s in bc["implements"]:
            g.add((b, D.implementsPartOf, URIRef(iri.mint("subdomain", s))))
        for a in bc["aggregates"]:
            au = aggs[(bn, a["name"])] = node(iri.mint("bc", bn, a["name"]), D.Aggregate, a["name"])
            g.add((b, D.hasAggregate, au))
            if a["owner"]:
                if a["owner"] in team_names:
                    g.add((au, D.ownedBy, URIRef(iri.mint("team", a["owner"]))))
                else:
                    rep["warnings"].append(f"{bn}/{a['name']}: owner '{a['owner']}' is not a Team of this file "
                                           f"-> no ddd:ownedBy")
            for x in a["responsibilities"]:
                g.add((au, D.responsibility, Literal(x)))
            for o in a["objects"]:
                if o["kind"] == "other":
                    declared[o["name"]].append((bn, a["name"], None))
                    rep["warnings"].append(f"{bn}/{a['name']}/{o['name']}: Enum, Trait, DTO or other "
                                           f"object with no V0 equivalent -> ignored")
                    continue
                if o["kind"] == "entity":
                    if o["root"] is None:
                        raise BuildError(f"{bn}/{a['name']}/{o['name']}: aggregateRoot property missing")
                    cls, link = (D.RootEntity if o["root"] else D.Entity), D.containsEntity
                else:
                    cls, link = TERM[o["kind"]]
                ou = node(iri.mint("bc", bn, a["name"], o["name"]), cls, o["name"])
                declared[o["name"]].append((bn, a["name"], ou))
                g.add((au, link, ou))
                for m in o["attributes"] + o["references"]:
                    mu = node(iri.mint("bc", bn, a["name"], o["name"], m["name"]), D.Attribute, m["name"])
                    g.add((ou, D.hasAttribute, mu))
                    g.add((mu, D.attributeType, Literal(m.get("type") or m["target"])))
                    if "target" in m:
                        refs.append((mu, m["target"], bn, a["name"],
                                     f"{bn}/{a['name']}/{o['name']}.{m['name']}"))

    # The target chosen by `cm` is ignored: it links a simple name to the first declaration
    # of the file, even when the referencing context declares its own term with that name.
    for mu, target, bn, an, where in refs:
        found, candidates = resolve(target, bn, an, declared)
        if found and found[2]:
            g.add((mu, D.refersTo, found[2]))
            continue
        if found:
            place = "/".join(x for x in found[:2] if x)
            reason = f"is {place}/{target}, which is not converted"
        elif candidates:
            places = ", ".join(sorted("/".join(x for x in c[:2] if x) for c in candidates))
            reason = f"is ambiguous (declared in {places})"
        else:
            reason = "is not declared in this file"
        rep["warnings"].append(f"{where}: target '{target}' {reason} -> no ddd:refersTo")

    def relationship(r):
        teams = team_names.intersection(r.get("participants") or (r["upstream"], r["downstream"]))
        if teams:
            raise BuildError(f"relationship involving the team(s) {', '.join(sorted(teams))}: "
                             f"relationships between teams (ORGANIZATIONAL map) are not supported")
        u = relationship_node(r)
        if r["implementation_technology"]:
            g.add((u, D.implementationTechnology, Literal(r["implementation_technology"])))
        return u

    def relationship_node(r):
        if r["kind"] == "symmetric":
            u = node(iri.mint("rel", iri.rel_key(r["name"], participants=r["participants"])),
                     D.Partnership if r["subtype"] == "Partnership" else D.SharedKernel, r["name"])
            for p in r["participants"]:
                g.add((u, D.hasParticipant, URIRef(iri.mint("bc", p))))
            return u
        up, down = r["upstream"], r["downstream"]
        u = node(iri.mint("rel", iri.rel_key(r["name"], upstream=up, downstream=down)),
                 D.CustomerSupplierRelationship if r["customer_supplier"] else D.GenericUpstreamDownstreamRelationship,
                 r["name"])
        g.add((u, D.upstream, URIRef(iri.mint("bc", up))))
        g.add((u, D.downstream, URIRef(iri.mint("bc", down))))
        for key, prop in (("upstream_roles", D.hasUpstreamRole), ("downstream_roles", D.hasDownstreamRole)):
            for abbr in sorted(r[key]):
                if abbr not in ROLE:
                    raise BuildError(f"relationship {up} -> {down}: unknown role '{abbr}' (expected: {sorted(ROLE)})")
                g.add((u, prop, node(str(u) + "/" + abbr, ROLE[abbr], None)))
        for ag in r["exposes_aggregates"]:
            if (up, ag) in aggs:
                g.add((u, D.exposesAggregate, aggs[(up, ag)]))
            else:
                rep["warnings"].append(f"relationship {up} -> {down}: exposedAggregates '{ag}' "
                                       f"is not an aggregate of {up}")
        return u

    for cm in j["context_maps"]:
        mu = node(iri.mint("map", cm["name"]), D.ContextMap, cm["name"])
        if cm["type"] not in UNSET:
            g.add((mu, D.contextMapType, Literal(cm["type"])))
        if cm["state"] not in UNSET:
            g.add((mu, D.contextMapState, Literal(cm["state"])))
        for c in cm["contexts"]:
            g.add((mu, D.showsRelevantContext, URIRef(iri.mint("bc", c))))
        for r in cm["relationships"]:
            g.add((mu, D.showsRelationship, relationship(r)))
    return g, rep


def print_report(g, rep, path):
    """Summary printed after writing: size, nodes per class, warnings."""
    print(f"{path}: {len(g)} triples  (base IRI: {iri.BASE})")
    print("  nodes:", ", ".join(f"{k}={v}" for k, v in sorted(rep["counts"].items())))
    for w in rep["warnings"]:
        print("  WARNING:", w)

