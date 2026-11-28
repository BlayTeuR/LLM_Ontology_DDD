"""Negative tests: inject errors into a valid .ttl and check what HermiT and SHACL answer.

HermiT (open world) detects contradictions; SHACL (closed world) detects missing or
malformed information. Each case states the expected answer of each validator.
"""
import os
import subprocess
import sys

from rdflib import Graph, Literal, Namespace, RDF, URIRef

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SOURCE = os.path.join(ROOT, "examples", "insurance", "insurance.ttl")
OUT_DIR = os.path.join(HERE, "mutations")
REASON = os.path.join(HERE, "reason.py")
SHACL = os.path.join(HERE, "validate_shacl.py")

D = Namespace("https://example.org/ddd-metamodel#")

def first(g, cls):
    """First subject of type cls (sorted for a reproducible result)."""
    return sorted(g.subjects(RDF.type, cls))[0]


def entity_is_also_value_object(g):
    g.add((first(g, D.Entity), RDF.type, D.ValueObject))


def bounded_context_is_also_aggregate(g):
    g.add((first(g, D.BoundedContext), RDF.type, D.Aggregate))


def aggregate_with_two_roots(g):
    roots = sorted(g.subjects(RDF.type, D.RootEntity))
    aggregate = next(g.subjects(D.containsEntity, roots[0]))
    other = next(r for r in roots if (aggregate, D.containsEntity, r) not in g)
    g.add((aggregate, D.containsEntity, other))


def aggregate_without_root(g):
    root = first(g, D.RootEntity)
    g.remove((root, RDF.type, D.RootEntity))
    g.add((root, RDF.type, D.Entity))


def bounded_context_with_invalid_type(g):
    bc = first(g, D.BoundedContext)
    g.remove((bc, D.bcType, None))
    g.add((bc, D.bcType, Literal("WHATEVER")))


def aggregate_without_name(g):
    g.remove((first(g, D.Aggregate), D.name, None))


def attribute_with_unknown_reference(g):
    attribute = sorted(g.subjects(D.refersTo, None))[0]
    g.remove((attribute, D.refersTo, None))
    g.add((attribute, D.refersTo, URIRef("https://example.org/kg/insurance/bc/Nowhere/Ghost")))


def team_with_aggregate(g):
    g.add((first(g, D.Team), D.hasAggregate, first(g, D.Aggregate)))


def aggregate_owned_by_context(g):
    aggregate = first(g, D.Aggregate)
    g.remove((aggregate, D.ownedBy, None))
    g.add((aggregate, D.ownedBy, first(g, D.BoundedContext)))


def aggregate_as_upstream(g):
    relationship = sorted(g.subjects(D.upstream, None))[0]
    g.add((relationship, D.upstream, first(g, D.Aggregate)))


def relationship_without_upstream(g):
    g.remove((sorted(g.subjects(D.upstream, None))[0], D.upstream, None))


def add_role(g, relationship, prop, cls, suffix):
    role = URIRef(f"{relationship}/mutation-{suffix}")       # never the IRI of an existing role
    g.add((role, RDF.type, cls))
    g.add((relationship, prop, role))


def downstream_acl_and_conformist(g):
    relationship = first(g, D.GenericUpstreamDownstreamRelationship)
    add_role(g, relationship, D.hasDownstreamRole, D.AnticorruptionLayer, "ACL")
    add_role(g, relationship, D.hasDownstreamRole, D.Conformist, "CF")


def customer_supplier_with_conformist(g):
    add_role(g, first(g, D.CustomerSupplierRelationship), D.hasDownstreamRole, D.Conformist, "CF")


def customer_supplier_with_open_host_service(g):
    add_role(g, first(g, D.CustomerSupplierRelationship), D.hasUpstreamRole, D.OpenHostService, "OHS")


def customer_supplier_with_acl(g):
    add_role(g, first(g, D.CustomerSupplierRelationship), D.hasDownstreamRole, D.AnticorruptionLayer, "ACL")


def partnership_with_roles(g):
    relationship = first(g, D.Partnership)
    add_role(g, relationship, D.hasUpstreamRole, D.OpenHostService, "OHS")
    add_role(g, relationship, D.hasDownstreamRole, D.Conformist, "CF")


def organizational_map_with_context(g):
    context_map = first(g, D.ContextMap)
    g.remove((context_map, D.contextMapType, None))
    g.add((context_map, D.contextMapType, Literal("ORGANIZATIONAL")))


# (file name, description, mutation function, expected HermiT code, expected SHACL code)
CASES = [
    ("00_baseline", "no mutation (control)", None, 0, 0),
    ("01_entity_valueobject", "an Entity is also a ValueObject", entity_is_also_value_object, 1, 0),
    ("02_bc_aggregate", "a BoundedContext is also an Aggregate", bounded_context_is_also_aggregate, 1, 1),
    ("03_two_roots", "an Aggregate contains two RootEntity", aggregate_with_two_roots, 1, 1),
    ("04_no_root", "an Aggregate has no RootEntity", aggregate_without_root, 0, 1),
    ("05_bad_bctype", "a BoundedContext has an invalid bcType", bounded_context_with_invalid_type, 0, 1),
    ("06_no_name", "an Aggregate has no name", aggregate_without_name, 0, 1),
    ("07_unknown_ref", "an Attribute refers to an unknown term", attribute_with_unknown_reference, 0, 1),
    ("08_team_aggregate", "a Team has an Aggregate", team_with_aggregate, 1, 0),
    ("09_owner_not_team", "an Aggregate is owned by a BoundedContext", aggregate_owned_by_context, 1, 1),
    ("10_aggregate_upstream", "an Aggregate is the upstream of a relationship", aggregate_as_upstream, 1, 1),
    ("11_no_upstream", "a relationship has no upstream context", relationship_without_upstream, 0, 1),
    ("12_acl_and_cf", "a downstream context is both ACL and CF", downstream_acl_and_conformist, 0, 1),
    ("13_cs_conformist", "a Customer/Supplier has a CF role", customer_supplier_with_conformist, 0, 1),
    ("14_cs_ohs", "a Customer/Supplier has an OHS role", customer_supplier_with_open_host_service, 0, 1),
    ("15_cs_acl", "a Customer/Supplier has an ACL role (warning only)", customer_supplier_with_acl, 0, 0),
    ("16_partnership_role", "a Partnership has an upstream and a downstream role", partnership_with_roles, 1, 1),
    ("17_organizational_map", "an ORGANIZATIONAL map shows contexts", organizational_map_with_context, 0, 1),
]

# Text the SHACL output must also contain: the exit code alone cannot tell which rule answered.
SHACL_MESSAGES = {
    "15_cs_acl": ["WARNING", "ACL in a Customer/Supplier relationship is unusual"],
    "16_partnership_role": ["has no OHS or PL role", "has no ACL or CF role"],
}

HERMIT_VERDICT = {0: "COHERENT", 1: "INCOHERENT"}
SHACL_VERDICT = {0: "CONFORMS", 1: "NON-CONFORMING"}


def run(script, path):
    return subprocess.run([sys.executable, script, path], capture_output=True, text=True)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    failures = 0
    for name, description, mutate, want_hermit, want_shacl in CASES:
        g = Graph()
        g.parse(SOURCE, format="turtle")
        if mutate:
            mutate(g)
        path = os.path.join(OUT_DIR, name + ".ttl")
        g.serialize(destination=path, format="turtle")

        hermit, shacl = run(REASON, path), run(SHACL, path)
        missing = [text for text in SHACL_MESSAGES.get(name, []) if text not in shacl.stdout]
        ok = (hermit.returncode, shacl.returncode) == (want_hermit, want_shacl) and not missing
        failures += not ok
        print(f"[{'OK' if ok else 'MISMATCH'}] {name:22} "
              f"HermiT={HERMIT_VERDICT.get(hermit.returncode, 'ERROR'):10} "
              f"SHACL={SHACL_VERDICT.get(shacl.returncode, 'ERROR'):15} {description}")
        for text in missing:
            print(f"    missing in the SHACL output: {text}")
        for result in (hermit, shacl):
            if result.returncode not in (0, 1):
                print(result.stderr)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
