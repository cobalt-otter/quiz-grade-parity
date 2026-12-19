"""Read a deliberately small, explicit subset of the two export formats."""
import re
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from fractions import Fraction
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional

MAX_BYTES = 8 * 1024 * 1024
QTI = "http://www.imsglobal.org/xsd/ims_qtiasiv1p2"


class Unsupported(ValueError):
    pass


def require(check, reason):
    if not check:
        raise Unsupported(reason)


def load(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    require(not data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")),
            "ZIP archive: unzip the export first and select the assessment XML or Moodle XML file")
    require(len(data) <= MAX_BYTES, "file exceeds 8 MiB")
    xml = data.decode("utf-8-sig")
    require("\0" not in xml and not re.search(r"<!\s*(DOCTYPE|ENTITY)", xml, re.I),
            "DTD, entity declarations and non-UTF-8 input are forbidden")
    declaration = re.match(r"<\?xml\s+[^?]*encoding\s*=\s*['\"]([^'\"]+)", xml, re.I)
    require(not declaration or declaration[1].lower() in {"utf-8", "utf8"}, "expected UTF-8 XML")
    root = ET.fromstring(xml)
    namespace = "{" + QTI + "}"
    if root.tag == namespace + "questestinterop":
        for node in root.iter():
            require(node.tag.startswith(namespace), "mixed QTI namespaces")
            node.tag = node.tag[len(namespace):]
    return root


class Plain(HTMLParser):
    """Only accept unambiguous runs of text and simple formatting."""
    def __init__(self):
        super().__init__()
        self.parts = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        require(tag in {"div", "p", "br", "span", "b", "i", "em", "strong", "u"}
                and not attrs, "unsupported HTML tag or attribute")
        if tag in {"div", "p", "br"}:
            self.parts.append(" ")
        if tag != "br":
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag != "br":
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        require(self.stack and self.stack.pop() == tag, "unbalanced HTML")
        if tag in {"div", "p"}:
            self.parts.append(" ")

    def handle_data(self, data):
        self.parts.append(data)

    def handle_comment(self, data):
        raise Unsupported("HTML comment or declaration")

    handle_decl = handle_pi = unknown_decl = handle_comment


def plain(node, fmt):
    require(not len(node), "nested markup or media")
    value = node.text or ""
    if fmt == "html":
        parser = Plain()
        try:
            # HTMLParser silently drops some damaged references or replaces them with U+FFFD.
            for ref in re.finditer(r"&#(?:[0-9]+|[xX][0-9a-fA-F]+)", value):
                require(unescape(ref[0]) not in {"", "\ufffd"}, "invalid HTML character reference")
            parser.feed(value)
            parser.close()
        except (AssertionError, OverflowError, ValueError) as error:
            if isinstance(error, Unsupported):
                raise
            raise Unsupported("invalid HTML") from None
        require(not parser.stack, "unbalanced HTML")
        value = "".join(parser.parts)
    else:
        require(fmt == "plain_text", "unsupported text format")
    value = " ".join(value.split())
    require(value, "empty text")
    return unicodedata.normalize("NFC", value)


def one(node, tag):
    matches = node.findall(tag)
    require(len(matches) == 1, f"expected exactly one {tag}")
    return matches[0]


def children(node, *allowed):
    require(not (node.text or "").strip() and
            all(n.tag in allowed and not (n.tail or "").strip() for n in node),
            f"unexpected content in {node.tag}")


def attrs(node, **expected):
    require(node.attrib == expected, f"unsupported {node.tag} attributes")


def allowed_attrs(node, *names):
    require(node.attrib.keys() <= set(names), f"unsupported {node.tag} attributes")


def material(node):
    mat = one(node, "material")
    attrs(mat)
    children(mat, "mattext")
    text = one(mat, "mattext")
    allowed_attrs(text, "texttype")
    return plain(text, {"text/html": "html", "text/plain": "plain_text"}.get(text.get("texttype")))


@dataclass
class Item:
    stem: Optional[str]
    label: str
    mode: Optional[str] = None
    weights: Optional[Dict[str, Fraction]] = None
    issue: Optional[str] = None


def canvas_key(item, response, ids, single):
    rules = one(item, "resprocessing")
    attrs(rules)
    children(rules, "outcomes", "respcondition")
    outcomes = one(rules, "outcomes")
    attrs(outcomes)
    children(outcomes, "decvar")
    dec = one(outcomes, "decvar")
    attrs(dec, maxvalue="100", minvalue="0", varname="SCORE", vartype="Decimal")
    children(dec)
    tests = []
    for rule in rules.findall("respcondition"):
        children(rule, "conditionvar", "setvar", "displayfeedback")
        condition = one(rule, "conditionvar")
        attrs(condition)
        for feedback in rule.findall("displayfeedback"):
            attrs(feedback, feedbacktype="Response", linkrefid=feedback.get("linkrefid") or "")
            children(feedback)
        if rule.get("continue") == "Yes" and rule.findall("displayfeedback") and not rule.findall("setvar"):
            attrs(rule, **{"continue": "Yes"})
            children(condition, "other", "varequal")
            require(len(condition) == 1, "unexpected feedback condition")
            term = condition[0]
            if term.tag == "other":
                attrs(term)
                children(term)
            else:
                attrs(term, respident=response)
                require(not len(term) and term.text in ids, "invalid feedback ID")
            continue
        attrs(rule, **{"continue": "No"})
        score = one(rule, "setvar")
        attrs(score, action="Set", varname="SCORE")
        require(not len(score) and (score.text or "").strip() == "100", "expected Set 100")
        tests.append(condition)
    require(len(tests) == 1, "expected exactly one scoring condition")
    test = tests[0]
    if single:
        children(test, "varequal")
        one(test, "varequal")
    else:
        children(test, "and")
        test = one(test, "and")
        attrs(test)
        children(test, "varequal", "not")
    seen, key = set(), set()
    for term in test:
        positive = term.tag == "varequal"
        if not positive:
            attrs(term)
            children(term, "varequal")
            term = one(term, "varequal")
        attrs(term, respident=response)
        ident = term.text
        require(not len(term) and ident in ids and ident not in seen,
                "unknown, repeated or malformed answer ID")
        seen.add(ident)
        if positive:
            key.add(ident)
    require(key and (single or seen == ids), "empty or incomplete answer key")
    return key


def read_metadata(metadata, allowed):
    attrs(metadata)
    children(metadata, "qtimetadatafield")
    fields = {}
    for field in metadata.findall("qtimetadatafield"):
        attrs(field)
        children(field, "fieldlabel", "fieldentry")
        label = one(field, "fieldlabel")
        attrs(label)
        require(not len(label), "nested metadata label")
        label = label.text
        value = one(field, "fieldentry")
        attrs(value)
        require(label in allowed, f"unknown metadata: {label}")
        require(label not in fields and not len(value), "ambiguous metadata")
        fields[label] = value.text
    return fields


def canvas(item, result):
    allowed_attrs(item, "ident", "title")
    children(item, "itemmetadata", "presentation", "resprocessing", "itemfeedback")
    presentation = one(item, "presentation")
    attrs(presentation)
    children(presentation, "material", "response_lid")
    wrapper = one(item, "itemmetadata")
    attrs(wrapper)
    children(wrapper, "qtimetadata")
    metadata = one(wrapper, "qtimetadata")
    fields = read_metadata(metadata, {"question_type", "points_possible", "original_answer_ids",
                                      "assessment_question_identifierref"})
    kind = fields.get("question_type")
    require(kind in {"multiple_choice_question", "multiple_answers_question"},
            "missing or unsupported Classic question_type")
    single = kind == "multiple_choice_question"
    result.mode = "single" if single else "multiple"
    response = one(presentation, "response_lid")
    rid = response.get("ident")
    require(rid and rid.strip() == rid, "missing or invalid response ID")
    attrs(response, ident=rid, rcardinality="Single" if single else "Multiple")
    children(response, "render_choice")
    render = one(response, "render_choice")
    attrs(render)
    children(render, "response_label")
    options = {}
    for option in render:
        ident = option.get("ident")
        require(ident and ident.strip() == ident and ident not in options, "missing or repeated option ID")
        attrs(option, ident=ident)
        children(option, "material")
        options[ident] = material(option)
    require(len(options) >= 2 and len(set(options.values())) == len(options),
            "missing or duplicate option text")
    # Feedback is the only subtree outside the closed question and scoring grammar.
    for feedback in item.findall("itemfeedback"):
        require(not any(n.tag in {"resprocessing", "outcomes", "decvar", "respcondition",
                                  "conditionvar", "setvar"} for n in feedback.iter()),
                "unexpected scoring structure in itemfeedback")
    key = canvas_key(item, rid, set(options), single)
    # Classic interprets this export pattern as a key, not an all-or-nothing QTI rule.
    result.weights = {text: Fraction(1 if ident in key else (0 if single else -1), len(key))
                      for ident, text in options.items()}


def moodle_text(node):
    text = one(node, "text")
    attrs(text)
    require(not node.findall("file"), "file attachment")
    return plain(text, node.get("format", "html"))


def moodle(item, result):
    allowed_attrs(item, "type")
    require(item.get("type") == "multichoice", "unsupported Moodle question type")
    children(item, "name", "questiontext", "generalfeedback", "defaultgrade", "penalty",
             "hidden", "idnumber", "single", "shuffleanswers", "answernumbering",
             "showstandardinstruction", "correctfeedback", "partiallycorrectfeedback",
             "incorrectfeedback", "shownumcorrect", "answer", "hint", "tags")
    allowed_attrs(one(item, "questiontext"), "format")
    children(one(item, "questiontext"), "text")
    for tag in ("questiontext", "answer", "single"):
        require(len(list(item.iter(tag))) == len(item.findall(tag)), f"nested {tag}")
    flag = one(item, "single")
    attrs(flag)
    value = (flag.text or "").strip(" \t\r\n")
    require(not len(flag) and value in {"true", "false", "1", "0"}, "unknown single flag")
    result.mode = "single" if value in {"true", "1"} else "multiple"
    weights = {}
    for option in item.findall("answer"):
        allowed_attrs(option, "format", "fraction")
        children(option, "text", "feedback")
        text = moodle_text(option)
        require(text not in weights, "duplicate option text")
        percent = option.get("fraction", "")
        require(re.fullmatch(r"[+-]?[0-9]{1,3}(?:\.[0-9]{1,12})?", percent),
                "invalid or missing answer fraction")
        require(abs(Fraction(percent)) <= 100, "answer fraction outside -100..100")
        weights[text] = Fraction(percent) / 100
    require(len(weights) >= 2, "missing options")
    result.weights = weights


def read(path, side) -> List[Item]:
    root = load(path)
    if side == "canvas":
        require(root.tag == "questestinterop", "expected Canvas questestinterop")
        allowed_attrs(root, "{http://www.w3.org/2001/XMLSchema-instance}schemaLocation")
        children(root, "assessment")
        assessment = one(root, "assessment")
        allowed_attrs(assessment, "ident", "title")
        children(assessment, "qtimetadata", "section")
        if assessment.findall("qtimetadata"):
            read_metadata(one(assessment, "qtimetadata"), {"qmd_timelimit", "cc_maxattempts"})
        section = one(assessment, "section")
        allowed_attrs(section, "ident")
        children(section, "item")
        nodes = section.findall("item")
        require(len(nodes) == len(list(root.iter("item"))), "unexpected item location")
    else:
        require(root.tag == "quiz", "expected Moodle quiz")
        attrs(root)
        children(root, "question")
        require(len(list(root.iter("question"))) == len(root), "nested Moodle question")
        nodes = [n for n in root if n.get("type") != "category" or
                 any(field.tag in {"questiontext", "single", "answer"} for field in n.iter())]
    require(nodes, "no questions found")
    results = []
    for index, node in enumerate(nodes, 1):
        result = Item(None, f"{side} #{index}")
        try:
            if side == "canvas":
                result.stem = material(one(node, "presentation"))
                canvas(node, result)
            else:
                require(node.get("type") != "category", "category contains question or answer fields")
                result.stem = moodle_text(one(node, "questiontext"))
                moodle(node, result)
        except Unsupported as error:
            result.issue = str(error)
        results.append(result)
    return results
