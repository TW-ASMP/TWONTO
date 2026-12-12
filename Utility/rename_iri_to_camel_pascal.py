"""Rename TWONTO IRIs to PascalCase (classes) / camelCase (properties, individuals).

- Numeric IRIs (e.g. #0100) are renamed from their rdfs:label (longest label wins)
  and the old number is kept in the :twPermaId annotation.
- Non-numeric IRIs (e.g. #is_TWONTO_core) are re-cased from the existing name.
- The file is edited as text so the Protege / OWL API layout is preserved.
- Writes an old -> new mapping CSV.

Usage: python rename_iri_to_camel_pascal.py IN.ttl OUT.ttl MAPPING.csv
"""
import csv, re, sys
from collections import defaultdict
from rdflib import Graph, RDF, RDFS, OWL, URIRef

NS = "http://www.toronto.ca/TWONTO#"
src, dst, map_csv = sys.argv[1:4]
text = open(src, encoding="utf-8").read()
g = Graph(); g.parse(data=text, format="turtle")

# ---------------------------------------------------------------- naming
def words_to_name(words, pascal):
    words = [re.sub(r"[^A-Za-z0-9,\-]", "", w) for w in words]
    words = [w for w in words if w]
    lead = []
    while words and words[0][0].isdigit():          # names may not start with a digit
        lead.append(words.pop(0))
    words += lead
    out = [w[0].upper() + w[1:] for w in words]
    if not pascal:
        first = words[0]
        is_acronym = any(c.isupper() for c in first[1:])
        out[0] = first if is_acronym else first[0].lower() + first[1:]
    return "".join(out)

TYPES = [(OWL.Class, "Class"), (OWL.ObjectProperty, "ObjectProperty"),
         (OWL.DatatypeProperty, "DatatypeProperty"),
         (OWL.AnnotationProperty, "AnnotationProperty"),
         (OWL.NamedIndividual, "NamedIndividual")]

entities = sorted({s for s in g.subjects(RDF.type, None)
                   if isinstance(s, URIRef) and s.startswith(NS)})
mapping, rows = {}, []
for e in entities:
    local = e[len(NS):]
    kinds = [n for t, n in TYPES if (e, RDF.type, t) in g]
    if not kinds:
        continue
    pascal = "Class" in kinds
    labels = sorted((str(l) for l in g.objects(e, RDFS.label)), key=lambda l: (-len(l), l))
    if local.isdigit():
        if not labels:
            sys.exit(f"numeric IRI without label: {local}")
        new = words_to_name(re.split(r"[\s/]+", labels[0]), pascal)
    else:
        new = words_to_name(local.split("_"), pascal)
    mapping[local] = new
    rows.append((local if local.isdigit() else "", local, new, "+".join(kinds),
                 labels[0] if labels else ""))

rev = defaultdict(list)
for o, n in mapping.items():
    rev[n].append(o)
dups = {n: o for n, o in rev.items() if len(o) > 1}
if dups:
    sys.exit(f"name collisions: {dups}")
if "twPermaId" in rev:
    sys.exit("twPermaId already used")

# ---------------------------------------------------------------- rewrite
def render(local):
    new = mapping.get(local, local)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_\-]*", new):
        return ":" + new
    return f"<{NS}{new}>"

TOKEN = re.compile(r'''
    (?P<str3>"""(?:[^"\\]|\\.|"(?!""))*""")
  | (?P<str1>"(?:[^"\\\n]|\\.)*")
  | (?P<comment>(?m:^)\#[^\n]*)
  | (?P<iri><http://www\.toronto\.ca/TWONTO\#(?P<l1>[^>]+)>)
  | (?P<otheriri><[^>\s]*>)
  | (?P<pname>(?<![\w:]):(?P<l2>[A-Za-z_0-9][\w\-]*))
  | (?P<end>[ ]\.(?=\n))
  | (?P<nl>\n[ ]*)
''', re.X)

out, pos = [], 0
delta = 0            # how much shorter the current statement's subject became
pending = None       # (permaId, indent) waiting for the statement end
stamped = set()
for m in TOKEN.finditer(text):
    out.append(text[pos:m.start()]); pos = m.end()
    k = m.lastgroup if m.lastgroup not in ("l1", "l2") else None
    k = next(n for n in ("str3", "str1", "comment", "iri", "otheriri", "pname", "end", "nl") if m.group(n) is not None)
    tok = m.group(0)
    at_col0 = m.start() == 0 or text[m.start() - 1] == "\n"
    if k == "comment":
        c = re.match(r"(###  " + re.escape(NS) + r")(\S+)$", tok)
        if c and c.group(2) in mapping:
            tok = c.group(1) + mapping[c.group(2)]
        delta = 0
    elif k in ("iri", "pname"):
        local = m.group("l1") or m.group("l2")
        new = render(local) if local in mapping else tok
        if at_col0:
            delta = len(tok) - len(new)
            if local.isdigit() and local in mapping and local not in stamped:
                stamped.add(local)
                pending = (local, len(new) + 1)
        tok = new
    elif k == "nl":
        spaces = len(tok) - 1
        if spaces:
            tok = "\n" + " " * max(spaces - delta, 1)
    elif k == "end" and pending:
        pid, indent = pending
        tok = f' ;\n{" " * indent}:twPermaId "{pid}" .'
        pending = None
    out.append(tok)
out.append(text[pos:])
new_text = "".join(out)

decl = ('###  http://www.toronto.ca/TWONTO#twPermaId\n'
        ':twPermaId rdf:type owl:AnnotationProperty ;\n'
        '           rdfs:comment "The permanent numeric identifier of a TWONTO entity. It was the local name of the entity\'s IRI before the IRIs were renamed to readable PascalCase / camelCase names, and it does not change when the entity is renamed." ;\n'
        '           rdfs:label "tw perma id" ;\n'
        '           rdfs:range xsd:string .\n\n\n')
anchor = "###  http://www.w3.org/2004/02/skos/core#altLabel\n"
assert anchor in new_text
new_text = new_text.replace(anchor, decl + anchor)
open(dst, "w", encoding="utf-8").write(new_text)

with open(map_csv, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["twPermaId", "old_local_name", "new_local_name", "entity_type", "label_used"])
    w.writerows(rows)
print(f"renamed {sum(o != n for o, n in mapping.items())} of {len(mapping)} entities; "
      f"{len(stamped)} twPermaId annotations")
