<#-- ============================================================
  EXPORT JSON: Freemarker template for `cm generate -g generic`.
  No mapping logic: it copies what the CML says. All interpretation
  (UNDEFINED value, roles, types, reference resolution) is done by cml2ttl.py.
  The property names were CONFIRMED with CLI 6.12.0 by probe files.
  "not_converted" lists what the CML says but the converter does not take yet:
  cml2ttl.py turns each entry into a warning (see the known limits below).
  Aggregates declared inside a Module are exported with their context.
  A BC's "type" is "UNDEFINED" when it is not written in the CML.
  "root": null means the aggregateRoot property does not exist: the Python
  mapper must then stop, not assume "false".
  "loose_objects" (objects outside any aggregate, application commands and events) and the
  subdomain "entities" are not converted, but cml2ttl.py needs their names to resolve references.
  KNOWN LIMITS (NOT reported; the ones identified so far):
    - knowledgeLevel, likelihoodForChange and the other aggregate criteria;
    - downstreamRights written as INFLUENCER (same value as "not written");
    - Stakeholders and ValueRegister blocks;
    - collection types (List, Set, Bag) of attributes and references;
    - Resources and Consumers, Services of a Subdomain;
    - "--" associations, "with @Trait", belongsTo, abstract;
    - key marker on references, documentation comments of attributes and references.
  Example usage on insurance.cml:
    cm generate -i insurance.cml -g generic -t cm-probe/export-json.ftl -o output_cml/json -f insurance.json
============================================================ -->
<#assign lost = []>
<#-- Adds one entry to "not_converted". -->
<#macro report where what><#assign lost = lost + [{"where": where, "what": what}]></#macro>
<#function names list>
  <#local result = []>
  <#list list as x><#local result = result + [x.name]></#list>
  <#return result?join(", ")>
</#function>
<#if useCases?has_content><@report "file", "use cases / user stories: ${names(useCases)}"/></#if>
{
  "file": "${fileName?json_string}",
  "imports": [<#list imports as i>"${i.importURI?json_string}"<#sep>, </#sep></#list>],
  "context_maps": [
<#if contextMap??>
<#list filterTeams(contextMap.boundedContexts) as team>
  <#assign forbidden = "">
  <#if ((contextMap.type)!"")?string == "SYSTEM_LANDSCAPE"><#assign forbidden = " (CML forbids it in a SYSTEM_LANDSCAPE)"></#if>
  <@report "context map ${contextMap.name!}", "team ${team.name} listed in the map: the membership is not kept${forbidden}"/>
</#list>
    {
      "name": "${contextMap.name?json_string}",
      "type": "${(contextMap.type)!""}",
      "state": "${(contextMap.state)!""}",
      "contexts": [<#list filterStructuralBoundedContexts(contextMap.boundedContexts) as bc>"${bc.name?json_string}"<#sep>, </#sep></#list>],
      "relationships": [
<#list contextMap.relationships as r>
        {
          "name": <#if (r.name)?has_content>"${r.name?json_string}"<#else>null</#if>,
          "implementation_technology": <#if (r.implementationTechnology)?has_content>"${r.implementationTechnology?json_string}"<#else>null</#if>,
<#if instanceOf(r, SymmetricRelationship)>
          "kind": "symmetric",
          "subtype": "<#if instanceOf(r, Partnership)>Partnership<#else>SharedKernel</#if>",
          "participants": ["${r.participant1.name?json_string}", "${r.participant2.name?json_string}"]
<#else>
  <#if (r.downstreamGovernanceRights)?? && r.downstreamGovernanceRights?string != "INFLUENCER">
    <@report "relationship ${r.upstream.name} -> ${r.downstream.name}", "downstreamRights = ${r.downstreamGovernanceRights?string}"/>
  </#if>
          "kind": "upstream_downstream",
          "customer_supplier": ${instanceOf(r, CustomerSupplierRelationship)?c},
          "upstream": "${r.upstream.name?json_string}",
          "downstream": "${r.downstream.name?json_string}",
          "upstream_roles": [<#list r.upstreamRoles as x>"${x?string?json_string}"<#sep>, </#sep></#list>],
          "downstream_roles": [<#list r.downstreamRoles as x>"${x?string?json_string}"<#sep>, </#sep></#list>],
          "exposes_aggregates": [<#if r.upstreamExposedAggregates??><#list r.upstreamExposedAggregates as x>"${x.name?json_string}"<#sep>, </#sep></#list></#if>]
</#if>
        }<#sep>,</#sep>
</#list>
      ]
    }
</#if>
  ],
  "bounded_contexts": [
<#list boundedContexts as bc>
  <#assign aggregates = []>
  <#assign looseObjects = []>
  <#list bc.aggregates as a><#assign aggregates = aggregates + [a]></#list>
  <#list bc.modules as m>
    <@report bc.name, "module ${m.name}: the grouping is not kept (its aggregates are converted)"/>
    <#list m.aggregates as a><#assign aggregates = aggregates + [a]></#list>
    <#if m.domainObjects?has_content>
      <@report "${bc.name}/${m.name}", "objects outside any aggregate: ${names(m.domainObjects)}"/>
      <#list m.domainObjects as x><#assign looseObjects = looseObjects + [x.name]></#list>
    </#if>
    <#if m.services?has_content><@report "${bc.name}/${m.name}", "services: ${names(m.services)}"/></#if>
  </#list>
  <#if (bc.domainServices)?has_content><@report bc.name, "services: ${names(bc.domainServices)}"/></#if>
  <#if bc.application??>
    <@report bc.name, "Application layer (services, commands, events, flows)"/>
    <#list bc.application.commands as x><#assign looseObjects = looseObjects + [x.name]></#list>
    <#list bc.application.events as x><#assign looseObjects = looseObjects + [x.name]></#list>
  </#if>
  <#if (bc.refinedBoundedContext)??><@report bc.name, "refines ${bc.refinedBoundedContext.name}"/></#if>
  <#if bc.realizedBoundedContexts?has_content><@report bc.name, "realizes ${names(bc.realizedBoundedContexts)}"/></#if>
  <#if (bc.businessModel)?has_content><@report bc.name, "businessModel"/></#if>
  <#if (bc.evolution)?? && bc.evolution?string != "UNDEFINED"><@report bc.name, "evolution = ${bc.evolution?string}"/></#if>
  <#if (bc.doc)?has_content><@report bc.name, "documentation comment"/></#if>
    {
      "name": "${bc.name?json_string}",
      "type": "${(bc.type)!""}",
      "implementation_technology": <#if (bc.implementationTechnology)?has_content>"${bc.implementationTechnology?json_string}"<#else>null</#if>,
      "domain_vision_statement": <#if (bc.domainVisionStatement)?has_content>"${bc.domainVisionStatement?json_string}"<#else>null</#if>,
      "responsibilities": [<#if bc.responsibilities??><#list bc.responsibilities as x>"${x?json_string}"<#sep>, </#sep></#list></#if>],
      "implements": [<#list bc.implementedDomainParts as p>"${p.name?json_string}"<#sep>, </#sep></#list>],
      "loose_objects": [<#list looseObjects as x>"${x?json_string}"<#sep>, </#sep></#list>],
      "aggregates": [
<#list aggregates as a>
  <#assign aggregatePath = "${bc.name}/${a.name}">
  <#if (a.services)?has_content><@report aggregatePath, "services: ${names(a.services)}"/></#if>
  <#if (a.userRequirements)?has_content><@report aggregatePath, "links to use cases / user stories: ${names(a.userRequirements)}"/></#if>
  <#if (a.doc)?has_content><@report aggregatePath, "documentation comment"/></#if>
        {
          "name": "${a.name?json_string}",
          "responsibilities": [<#if a.responsibilities??><#list a.responsibilities as x>"${x?json_string}"<#sep>, </#sep></#list></#if>],
          "owner": <#if (a.owner.name)??>"${a.owner.name?json_string}"<#else>null</#if>,
          "objects": [
<#list a.domainObjects as o>
  <#assign objectPath = "${aggregatePath}/${o.name}">
  <#if (o.doc)?has_content><@report objectPath, "documentation comment"/></#if>
  <#if instanceOf(o, Entity) || instanceOf(o, ValueObject) || instanceOf(o, DomainEvent)>
    <#if (o.operations)?has_content><@report objectPath, "operations: ${names(o.operations)}"/></#if>
    <#if (o.repository)??><@report objectPath, "repository ${o.repository.name!}"/></#if>
    <#if (o.extends)??><@report objectPath, "extends ${o.extends.name}"/></#if>
    <#if (o.extendsName)?has_content><@report objectPath, "extends ${o.extendsName}"/></#if>
    <#assign keys = []>
    <#if o.attributes??><#list o.attributes as at><#if (at.key)!false><#assign keys = keys + [at.name]></#if></#list></#if>
    <#if keys?has_content><@report objectPath, "key marker on: ${keys?join(', ')}"/></#if>
  </#if>
            {
              "name": "${o.name?json_string}",
              "kind": "<#if instanceOf(o, Entity)>entity<#elseif instanceOf(o, ValueObject)>value_object<#elseif instanceOf(o, DomainEvent)>domain_event<#else>other</#if>",
              "root": <#if o.aggregateRoot??>${o.aggregateRoot?c}<#else>null</#if>,
              "attributes": [<#if o.attributes??><#list o.attributes as at>{ "name": "${at.name?json_string}", "type": "${((at.type)!"")?json_string}", "collection": "${(at.collectionType)!"None"}" }<#sep>, </#sep></#list></#if>],
              "references": [<#if o.references??><#list o.references as rf>{ "name": "${rf.name?json_string}", "target": "${rf.domainObjectType.name?json_string}", "collection": "${(rf.collectionType)!"None"}" }<#sep>, </#sep></#list></#if>]
            }<#sep>,</#sep>
</#list>
          ]
        }<#sep>,</#sep>
</#list>
      ]
    }<#sep>,</#sep>
</#list>
  ],
  "domains": [
<#list domains as d>
<#if instanceOf(d, Domain)>
  <#if (d.domainVisionStatement)?has_content><@report "domain ${d.name}", "domainVisionStatement"/></#if>
    {
      "name": "${d.name?json_string}",
      "subdomains": [
<#list d.subdomains as s>
  <#if (s.domainVisionStatement)?has_content><@report "subdomain ${s.name}", "domainVisionStatement"/></#if>
  <#if (s.entities)?has_content><@report "subdomain ${s.name}", "entities: ${names(s.entities)}"/></#if>
  <#if (s.supportedFeatures)?has_content><@report "subdomain ${s.name}", "supports: ${names(s.supportedFeatures)}"/></#if>
        { "name": "${s.name?json_string}", "type": "${(s.type)!""}", "entities": [<#list s.entities as e>"${e.name?json_string}"<#sep>, </#sep></#list>] }<#sep>,</#sep>
</#list>
      ]
    }<#sep>,</#sep>
</#if>
</#list>
  ],
<#-- Written last: the entries are collected while the blocks above are rendered. -->
  "not_converted": [<#list lost as x>
    { "where": "${x.where?json_string}", "what": "${x.what?json_string}" }<#sep>,</#sep></#list>
  ]
}
