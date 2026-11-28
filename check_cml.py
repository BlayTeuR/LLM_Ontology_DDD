"""Full structural chain: CML -> TTL, then (on request) HermiT, then SHACL rule by rule.

    python check_cml.py examples/insurance/insurance.cml        (from the repository root)

Exit code: 0 success (or verification declined), 1 the artifact fails a check, 2 technical error.
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CONVERTER = os.path.join(ROOT, "cml_to_ttl", "src", "main_cml_to_ttl.py")
REASONER = os.path.join(ROOT, "reasoner", "reason.py")
DEFAULT_OUT = os.path.join(ROOT, "cml_to_ttl", "output_cml")
sys.path.insert(0, os.path.join(ROOT, "reasoner"))

from pyshacl import validate                       # noqa: E402
from rdflib import RDF, RDFS, BNode, URIRef        # noqa: E402

from kg_view import read                           # noqa: E402
from validate_shacl import SH, SHAPES, TBOX, load, short    # noqa: E402

OK, FAILED, ERROR = 0, 1, 2
UTF8 = {**os.environ, "PYTHONIOENCODING": "utf-8"}          # for the child scripts
# constraints a node shape may carry itself (outside its property shapes)
NODE_CONSTRAINTS = ("and", "or", "not", "xone", "class", "node", "closed", "sparql")
# constraints shown in the label of a rule, and those whose value is shown too
PROPERTY_CONSTRAINTS = ("minCount", "maxCount", "qualifiedMinCount", "qualifiedMaxCount", "class",
                        "datatype", "minLength", "in", "pattern", "disjoint", "or")
WITH_VALUE = ("minCount", "maxCount", "qualifiedMinCount", "qualifiedMaxCount", "class", "disjoint")


def step(title):
    print(f"\n=== {title}", flush=True)


def ask_yes_no(question):
    while True:
        try:
            answer = input(f"\n{question} [Y/N] ").strip().upper()
        except (EOFError, KeyboardInterrupt):      # no answer possible: do not verify
            print()
            return False
        if answer in ("Y", "N"):
            return answer == "Y"
        print("Please answer Y or N.")


# --- Step 1: conversion ----------------------------------------------------------

def convert(cml, out):
    """Run the converter (its warnings go straight to the terminal). Return the .ttl path or None."""
    sys.stdout.flush()
    if subprocess.run([sys.executable, CONVERTER, cml, "--out", out], env=UTF8).returncode != 0:
        return None
    stem = os.path.splitext(os.path.basename(cml))[0]
    return os.path.join(out, "ttl", stem + ".ttl")


# --- Step 2: HermiT --------------------------------------------------------------

def run_hermit(ttl):
    r = subprocess.run([sys.executable, REASONER, ttl], env=UTF8,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode == 0:
        print("[OK] HermiT: the artifact is consistent with the metamodel.")
        return OK
    # a crash also exits with code 1: only the INCOHERENT verdict means "inconsistent"
    if r.returncode == 1 and "INCOHERENT" in r.stdout:
        print("[FAILED] HermiT: INCONSISTENT. The artifact contradicts the metamodel "
              "(e.g. an element with two incompatible types, or two roots in one aggregate).")
        print("   HermiT does not name the faulty element. SHACL may locate it (not every case):")
        print(f'   python reasoner/validate_shacl.py "{ttl}"')
        return FAILED
    print(f"[ERROR] HermiT could not complete the reasoning (exit code {r.returncode}). "
          f"Check that Java is installed. Last lines of the error:")
    for line in (r.stderr or r.stdout).strip().splitlines()[-8:]:
        print("   " + line)
    return ERROR


# --- Step 3: SHACL, rule by rule -------------------------------------------------

def local(term):
    return str(term).rsplit("#", 1)[-1]


def describe(shapes, rule):
    """Readable label of a property shape: path and constraints."""
    path = shapes.value(rule, SH.path)
    inverse = shapes.value(path, SH.inversePath) if isinstance(path, BNode) else None
    parts = []
    for name in PROPERTY_CONSTRAINTS:
        value = shapes.value(rule, SH[name])
        if value is not None:
            parts.append(f"{name} {local(value)}" if name in WITH_VALUE else name)
    qualified = shapes.value(rule, SH.qualifiedValueShape)
    if qualified is not None and shapes.value(qualified, SH["class"]) is not None:
        parts.append(f"of {local(shapes.value(qualified, SH['class']))}")
    return f"{'^' + local(inverse) if inverse else local(path)}: {', '.join(parts)}"


def split_rules(shapes):
    """List the rules as (identifier, node shape, label).

    A rule is a property shape of a named node shape, or the node shape itself when it carries
    a constraint of its own (sh:not, sh:or). Each anonymous property shape receives a name, so
    that every validation result can be attributed to exactly one rule.
    """
    rules = []
    for shape in sorted(s for s in set(shapes.subjects(RDF.type, SH.NodeShape)) if isinstance(s, URIRef)):
        title = local(shape).removesuffix("Shape")
        own = [name for name in NODE_CONSTRAINTS if (shape, SH[name], None) in shapes]
        if own:
            rules.append((shape, shape, f"{title}: {', '.join(own)}"))
        properties = sorted(shapes.objects(shape, SH.property), key=lambda p: describe(shapes, p))
        for number, anonymous in enumerate(properties, 1):
            rule = URIRef(f"{shape}/rule{number}")
            label = f"{title}.{describe(shapes, anonymous)}"
            for predicate, value in list(shapes.predicate_objects(anonymous)):
                shapes.remove((anonymous, predicate, value))
                shapes.add((rule, predicate, value))
            shapes.remove((shape, SH.property, anonymous))
            shapes.add((shape, SH.property, rule))
            rules.append((rule, shape, label))
    return rules


def count_targets(shapes, shape, data, tbox):
    """Number of elements of the artifact that a node shape applies to."""
    found = set()
    for cls in shapes.objects(shape, SH.targetClass):
        for subclass in tbox.transitive_subjects(RDFS.subClassOf, cls):       # includes cls
            found.update(data.subjects(RDF.type, subclass))
    for predicate in shapes.objects(shape, SH.targetSubjectsOf):
        found.update(data.subjects(predicate, None))
    return len(found)


def evaluate_rules(ttl):
    """Return a list of (label, number of targeted elements, [(severity, node, message)])."""
    data, shapes, tbox = read(ttl), load(SHAPES), load(TBOX)
    rules = split_rules(shapes)
    _, report, _ = validate(data, shacl_graph=shapes, ont_graph=tbox, inference="none",
                            allow_warnings=True)
    by_rule = {identifier: [] for identifier, _, _ in rules}
    for result in report.objects(None, SH.result):
        source = report.value(result, SH.sourceShape)
        if source not in by_rule:                       # never drop a result silently
            raise RuntimeError(f"a SHACL result matches no listed rule: {source}")
        by_rule[source].append((local(report.value(result, SH.resultSeverity)),
                                short(report.value(result, SH.focusNode)),
                                str(report.value(result, SH.resultMessage))))
    return [(label, count_targets(shapes, shape, data, tbox), sorted(by_rule[identifier]))
            for identifier, shape, label in rules]


def run_shacl(ttl):
    tally = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for label, targeted, results in evaluate_rules(ttl):
        if any(severity == "Violation" for severity, _, _ in results):
            status = "FAIL"
        else:
            status = "WARN" if results else "PASS"
        tally[status] += 1
        scope = f"{targeted} element(s) targeted" if targeted else "nothing to check"
        print(f"[{status}] {label}  ({scope})")
        for _, node, message in results:
            print(f"       - {node}: {message}")
    total = sum(tally.values())
    print(f"\nSHACL: {total} rules | {tally['PASS']} passed | {tally['WARN']} warning(s) | "
          f"{tally['FAIL']} failed")
    return FAILED if tally["FAIL"] else OK


def main():
    sys.stdout.reconfigure(errors="replace")       # a console must never crash on a character
    ap = argparse.ArgumentParser(description="Convert a .cml file to .ttl, then verify its structure.")
    ap.add_argument("cml", help=".cml file to convert")
    ap.add_argument("--out", default=DEFAULT_OUT, help=f"output folder (default: {DEFAULT_OUT})")
    args = ap.parse_args()
    if not args.cml.lower().endswith(".cml"):
        print(f"[ERROR] A .cml file is expected: {args.cml}")
        return ERROR

    step("Step 1/3: conversion CML -> TTL")
    ttl = convert(args.cml, args.out)
    if ttl is None:
        print("[ERROR] Conversion failed (see the message above): nothing is verified.")
        return ERROR
    print(f"[OK] File converted: {ttl}")

    if not ask_yes_no("Run the structural verification (HermiT, then SHACL)?"):
        print("Verification skipped: the .ttl file has NOT been verified.")
        return OK

    step("Step 2/3: HermiT reasoning")
    status = run_hermit(ttl)
    if status != OK:
        print("SHACL is not run, since HermiT did not succeed.")
        return status

    step("Step 3/3: SHACL rules")
    try:
        status = run_shacl(ttl)
    except Exception as e:                          # a crash must not look like a failed rule
        print(f"[ERROR] The SHACL validation could not run: {e}")
        return ERROR
    print("\nSTRUCTURAL VERIFICATION " + ("PASSED" if status == OK else "FAILED"))
    return status


if __name__ == "__main__":
    sys.exit(main())