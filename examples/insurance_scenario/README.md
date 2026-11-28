# Insurance scenario: version 1 and version 2

A small scenario to try the semantic check of the LLM (`neo4j_knowledge_graph/semantic_check/`). It reuses two bounded contexts of the Insurance example, so the vocabulary is already familiar.

| Folder | Content |
|---|---|
| `v1/` | `insurance_demo.cml` and its `.ttl`: `CustomerManagementContext` and `PolicyManagementContext`, one declared relationship. **No conflict.** |
| `v2/` | Same file name, with three bounded contexts added. Each one introduces **one** conflict. |
| `expected_conflicts.json` | The conflicts the LLM is expected to find (ground truth), and what is *not* a conflict. |

Both versions have the same file name on purpose: they carry the same `ddd:sourceFile` (`insurance_demo.cml`), so loading version 2 in Neo4j **replaces** version 1.

## The three conflicts of version 2

| Kind | Where | Why it is a conflict |
|---|---|---|
| homonym | `Contract` in `HumanResourcesContext` and in `PolicyManagementContext` | Same term, different concepts: an employment contract (employee, salary, start date) and an insurance contract (customer, products). No relationship documents the difference. |
| synonym | `PolicyHolder` in `ClaimsContext` and `Customer` in `CustomerManagementContext` | Different terms, same concept: both describe the insured person (first name, last name, street, city). Nothing links the two contexts. |
| relation | `Invoice` in `BillingContext` | `BillingContext` is downstream of `PolicyManagementContext`, which exposes only the aggregate `Products`. But `Invoice` refers to `Policy`, which belongs to the aggregate `Contracts`: a term the upstream context does not expose. |

Not a conflict: `PolicyManagementContext` uses `Customer`, because a Context Map relationship declares it (aggregate `Customers` exposed).

## Warning

The bounded contexts keep the names of the Insurance example, so their IRIs are the same as in `examples/insurance/insurance.ttl`. Do not load both in the same Neo4j graph: the shared nodes would be merged, and reloading one source would delete the nodes of the other.

## Regenerate the `.ttl`

```
python cml_to_ttl/src/main_cml_to_ttl.py examples/insurance_scenario/v1/insurance_demo.cml --out <folder>
```

then copy `<folder>/ttl/insurance_demo.ttl` next to its `.cml`.
