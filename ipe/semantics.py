# -*- coding: utf-8 -*-
"""語意層：感測值 -> SOSA/RDF 觀測 -> 用 SPARQL ASK 判斷規則是否觸發。

有安裝 rdflib 時走真正的 SPARQL；沒有時退回直接比大小 (儀表板會顯示目前引擎)。
"""
import datetime
import operator

try:
    from rdflib import Graph, Literal, Namespace
    from rdflib.namespace import RDF, XSD
    HAS_RDFLIB = True
except ImportError:  # pragma: no cover
    HAS_RDFLIB = False

SOSA_NS = "http://www.w3.org/ns/sosa/"
EX_NS = "http://example.org/smart-classroom#"
OPS = {">=": operator.ge, ">": operator.gt, "<=": operator.le, "<": operator.lt, "==": operator.eq}

ENGINE = "SPARQL (rdflib)" if HAS_RDFLIB else "fallback (未安裝 rdflib)"


def _prop_name(prop):
    return "".join(part.capitalize() for part in prop.split("_"))


def rule_to_sparql(rule):
    """由規則條件產生 SPARQL ASK 查詢。"""
    c = rule["when"]
    op = "=" if c["op"] == "==" else c["op"]
    head = "PREFIX sosa: <%s>\nPREFIX ex: <%s>\n" % (SOSA_NS, EX_NS)
    body = ("  ?o a sosa:Observation ;\n     sosa:observedProperty ex:%s ;\n"
            "     sosa:hasSimpleResult ?v .\n" % _prop_name(c["property"]))
    if "value_property" in c:
        body += ("  ?l a sosa:Observation ;\n     sosa:observedProperty ex:%s ;\n"
                 "     sosa:hasSimpleResult ?limit .\n  FILTER(?v %s ?limit)\n" % (_prop_name(c["value_property"]), op))
    else:
        body += "  FILTER(?v %s %s)\n" % (op, c["value"])
    return head + "ASK {\n" + body + "}"


def build_graph(sensors):
    g = Graph()
    sosa, ex = Namespace(SOSA_NS), Namespace(EX_NS)
    g.bind("sosa", sosa)
    g.bind("ex", ex)
    now = datetime.datetime.now().replace(microsecond=0).isoformat()
    for prop, value in sorted(sensors.items()):
        obs = ex["obs_%s" % prop]
        g.add((obs, RDF.type, sosa.Observation))
        g.add((obs, sosa.madeBySensor, ex["sensor_%s" % prop]))
        g.add((obs, sosa.hasFeatureOfInterest, ex["Room65301"]))
        g.add((obs, sosa.observedProperty, ex[_prop_name(prop)]))
        g.add((obs, sosa.hasSimpleResult, Literal(float(value), datatype=XSD.double)))
        g.add((obs, sosa.resultTime, Literal(now, datatype=XSD.dateTime)))
    return g


def to_turtle(graph):
    data = graph.serialize(format="turtle")
    return data.decode("utf-8") if isinstance(data, bytes) else data


def fired_rules(rules, sensors):
    """回傳 (觸發的規則清單, RDF graph 或 None)。缺資料的規則不觸發。"""
    graph = build_graph(sensors) if HAS_RDFLIB else None
    fired = []
    for rule in rules:
        c = rule["when"]
        needed = [c["property"]] + ([c["value_property"]] if "value_property" in c else [])
        if any(p not in sensors for p in needed):
            continue
        if HAS_RDFLIB:
            hit = bool(graph.query(rule_to_sparql(rule)).askAnswer)
        else:
            right = sensors[c["value_property"]] if "value_property" in c else c["value"]
            hit = OPS[c["op"]](float(sensors[c["property"]]), float(right))
        if hit:
            # 極端狀況 (例如高溫 >= critical_at) 時，該規則升級為硬性安全限制
            if "critical_at" in rule and float(sensors[c["property"]]) >= rule["critical_at"]:
                rule = dict(rule, safety=True)
            fired.append(rule)
    return fired, graph
