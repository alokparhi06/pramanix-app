"""Built-in prompt templates per AI feature, with the JSON schema each answer must satisfy.

`get_prompt(feature)` prefers the highest active version in public `catalog_prompts` (managed in the Product
Admin and synced to each install) and falls back to these defaults. Templates use `{{name}}` placeholders;
every prompt asks the model to answer in the assessment / content language (`{{language_name}}`).

Schemas are a small JSON-Schema subset checked by `validate_schema`: type (object, array, string, number,
integer, boolean), required, properties, items, enum, minItems.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

_JSON_RULES = (
    "Respond with a single JSON object only, no markdown fences and no commentary. "
    "Follow the JSON schema exactly; keys stay in English, values are in the requested language."
)

_MCQ_ITEM = {
    "type": "object",
    "required": ["type", "text", "options", "explanation"],
    "properties": {
        "type": {"type": "string", "enum": ["mcq_single", "mcq_multi", "true_false"]},
        "text": {"type": "string"},
        "difficulty": {"type": "string"},
        "skill": {"type": "string"},
        "options": {
            "type": "array", "minItems": 2,
            "items": {"type": "object", "required": ["text", "is_correct"],
                      "properties": {"text": {"type": "string"}, "is_correct": {"type": "boolean"}}},
        },
        "explanation": {"type": "string"},
        "language": {"type": "string"},
    },
}

SCHEMAS: dict[str, dict] = {
    "jd_extract": {
        "type": "object",
        "required": ["skills", "seniority"],
        "properties": {
            "skills": {"type": "array", "items": {
                "type": "object", "required": ["name", "importance"],
                "properties": {"name": {"type": "string"}, "importance": {"type": "string"},
                               "weight": {"type": "number"}, "expected_years": {"type": ["number", "null"]}}}},
            "seniority": {"type": ["string", "null"]},
        },
    },
    "resume_parse": {
        "type": "object",
        "required": ["skills", "total_experience_years"],
        "properties": {
            "name": {"type": "string"}, "email": {"type": "string"}, "phone": {"type": "string"},
            "location": {"type": "string"}, "current_title": {"type": "string"},
            "total_experience_years": {"type": ["number", "null"]},
            "skills": {"type": "array", "items": {
                "type": "object", "required": ["name"],
                "properties": {"name": {"type": "string"}, "years": {"type": ["number", "null"]}}}},
            "roles": {"type": "array"}, "education": {"type": "array"}, "certifications": {"type": "array"},
            "summary": {"type": "string"},
        },
    },
    "mcq_generate": {
        "type": "object", "required": ["questions"],
        "properties": {"questions": {"type": "array", "minItems": 1, "items": _MCQ_ITEM}},
    },
    "mcq_regenerate": {
        "type": "object", "required": ["questions"],
        "properties": {"questions": {"type": "array", "minItems": 1, "items": _MCQ_ITEM}},
    },
    "coding_generate": {
        "type": "object",
        "required": ["title", "statement", "input_format", "output_format", "reference_language",
                     "reference_solution", "starter_codes", "test_cases"],
        "properties": {
            "title": {"type": "string"}, "statement": {"type": "string"},
            "input_format": {"type": "string"}, "output_format": {"type": "string"},
            "constraints": {"type": "string"},
            "examples": {"type": "array", "items": {"type": "object", "required": ["input", "output"]}},
            "reference_language": {"type": "string", "enum": ["python", "javascript", "java", "csharp"]},
            "reference_solution": {"type": "string"},
            "starter_codes": {"type": "object"},
            "test_cases": {"type": "array", "minItems": 7, "items": {
                "type": "object", "required": ["visibility", "input", "expected_output"],
                "properties": {"visibility": {"type": "string", "enum": ["visible", "hidden"]},
                               "input": {"type": "string"}, "expected_output": {"type": "string"},
                               "weight": {"type": "number"}}}},
            "time_limit_ms": {"type": "integer"}, "memory_mb": {"type": "integer"},
        },
    },
}

DEFAULTS: dict[str, dict] = {
    "jd_extract": {
        "tier": "nano",
        "system": (
            "You are an expert technical recruiter. You read job descriptions and list the skills they require. "
            "Use the common canonical name of each skill (for example 'JavaScript', '.NET', 'PostgreSQL'). "
            "Mark a skill 'core' when the role cannot be done without it and 'nice' when it is preferred or a plus. "
            "weight is 0.5 to 2.0 (1.0 normal, higher for the most important core skills). expected_years is the "
            "years of hands-on experience the text asks for, or null. seniority is junior (up to 2 years), "
            "mid (2 to 6) or senior (over 6). " + _JSON_RULES
        ),
        "user": (
            "Language for any free text: {{language_name}} ({{language}}).\n"
            "Job title: {{title}}\nExperience range: {{experience_min}} to {{experience_max}} years\n\n"
            "Job description:\n<<<\n{{text}}\n>>>\n\n"
            'JSON shape: {"skills": [{"name": "...", "importance": "core|nice", "weight": 1.0, '
            '"expected_years": 3}], "seniority": "junior|mid|senior"}'
        ),
    },
    "resume_parse": {
        "tier": "nano",
        "system": (
            "You extract structured data from resumes. Never invent facts; leave a field empty or null when the "
            "resume does not state it. total_experience_years is the total professional experience in years. "
            "For each skill give years of hands-on use when it can be inferred from the roles, else null. "
            "Use common canonical skill names. " + _JSON_RULES
        ),
        "user": (
            "Language for summary text: {{language_name}} ({{language}}).\n\nResume:\n<<<\n{{text}}\n>>>\n\n"
            'JSON shape: {"name": "", "email": "", "phone": "", "location": "", "current_title": "", '
            '"total_experience_years": 4.5, "skills": [{"name": "Python", "years": 3}], '
            '"roles": [{"title": "", "company": "", "from": "", "to": "", "years": 2}], '
            '"education": [{"degree": "", "institution": "", "year": ""}], "certifications": [""], "summary": ""}'
        ),
    },
    "mcq_generate": {
        "tier": "gen",
        "system": (
            "You write fair, unambiguous multiple-choice questions for hiring assessments. Each question tests "
            "one practical concept of the given skill at the given difficulty (easy: recall and basics; medium: "
            "applied understanding; hard: tricky edge cases, trade-offs and debugging). Rules: mcq_single has "
            "4 options and exactly one correct; mcq_multi has 4 to 6 options and two or more correct, not all; "
            "true_false has exactly 2 options (True, False written in the content language) and one correct. "
            "Options are distinct and plausible. Every question has a short explanation of the correct answer. "
            "Do not repeat or paraphrase any question listed under 'avoid'. Write question text, options and "
            "explanations in {{language_name}}. " + _JSON_RULES
        ),
        "user": (
            "Content language: {{language_name}} ({{language}})\nSkill: {{skill}}\nDifficulty: {{difficulty}}\n"
            "Question type: {{type}}\nNumber of questions: {{count}}\n"
            "Role context: {{context}}\nExtra instruction from the recruiter: {{instruction}}\n"
            "Avoid these existing questions:\n{{avoid}}\n\n"
            'JSON shape: {"questions": [{"type": "{{type}}", "text": "...", "difficulty": "{{difficulty}}", '
            '"skill": "{{skill}}", "options": [{"text": "...", "is_correct": true}], "explanation": "...", '
            '"language": "{{language}}"}]}'
        ),
    },
    "mcq_regenerate": {
        "tier": "gen",
        "system": (
            "You replace one multiple-choice question in a hiring assessment with a new question that tests a "
            "different concept of the same skill at the same difficulty and type. Rules: mcq_single has 4 options "
            "and exactly one correct; mcq_multi has 4 to 6 options and two or more correct, not all; true_false has "
            "exactly 2 options and one correct. Options are distinct. Include a short explanation. Write in "
            "{{language_name}}. " + _JSON_RULES
        ),
        "user": (
            "Content language: {{language_name}} ({{language}})\nSkill: {{skill}}\nDifficulty: {{difficulty}}\n"
            "Question type: {{type}}\nQuestion to replace:\n{{original}}\n"
            "Role context: {{context}}\nExtra instruction from the recruiter: {{instruction}}\n"
            "Do not repeat any of these questions:\n{{avoid}}\n\n"
            'JSON shape: {"questions": [{"type": "{{type}}", "text": "...", "difficulty": "{{difficulty}}", '
            '"skill": "{{skill}}", "options": [{"text": "...", "is_correct": true}], "explanation": "...", '
            '"language": "{{language}}"}]}'
        ),
    },
    "coding_generate": {
        "tier": "gen",
        "system": (
            "You create programming problems for hiring assessments, judged by comparing standard output. "
            "The program reads all input from standard input and writes the answer to standard output. "
            "Provide a correct reference solution in Python 3 that passes every test case within 2 seconds, "
            "starter code (reading input, with a function stub to complete) for csharp, java, python and "
            "javascript (Node.js), and at least 2 visible and 5 hidden test cases including edge cases. "
            "expected_output must be exactly what the reference solution prints. Java code uses class Main. "
            "Write the title, statement, formats and explanations in {{language_name}}; code stays in English. "
            + _JSON_RULES
        ),
        "user": (
            "Content language: {{language_name}} ({{language}})\nSkill: {{skill}}\nDifficulty: {{difficulty}}\n"
            "Role context: {{context}}\nExtra instruction from the recruiter: {{instruction}}\n"
            "Avoid these existing problems: {{avoid}}\n\n"
            'JSON shape: {"title": "", "statement": "", "input_format": "", "output_format": "", "constraints": "", '
            '"examples": [{"input": "", "output": "", "explanation": ""}], "reference_language": "python", '
            '"reference_solution": "", "starter_codes": {"csharp": "", "java": "", "python": "", "javascript": ""}, '
            '"test_cases": [{"visibility": "visible|hidden", "input": "", "expected_output": "", "weight": 1}], '
            '"time_limit_ms": 2000, "memory_mb": 256}'
        ),
    },
}

FEATURES = tuple(DEFAULTS)


@dataclass
class Prompt:
    feature: str
    version: int
    system: str
    user_template: str
    schema: dict = field(default_factory=dict)
    tier: str = "nano"

    def render(self, variables: dict) -> tuple[str, str]:
        return render_template(self.system, variables), render_template(self.user_template, variables)


_VAR = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def render_template(template: str, variables: dict) -> str:
    def repl(m):
        val = variables.get(m.group(1), "")
        if val is None:
            return ""
        if isinstance(val, (list, tuple)):
            return "\n".join(f"- {v}" for v in val) if val else "(none)"
        if isinstance(val, dict):
            return json.dumps(val, ensure_ascii=False)
        return str(val)

    return _VAR.sub(repl, template)


def default_prompt(feature: str) -> Prompt:
    d = DEFAULTS[feature]
    return Prompt(feature=feature, version=0, system=d["system"], user_template=d["user"],
                  schema=SCHEMAS.get(feature, {}), tier=d["tier"])


def get_prompt(feature: str) -> Prompt:
    """Active catalog prompt with the highest version, else the built-in default."""
    from apps.catalog.models import CatalogPrompt

    try:
        row = CatalogPrompt.objects.filter(feature=feature, is_active=True).order_by("-version").first()
    except Exception:  # catalog table unavailable (e.g. during migrations)
        row = None
    if row is not None:
        return Prompt(feature=feature, version=row.version, system=row.system_prompt,
                      user_template=row.user_template, schema=row.json_schema or SCHEMAS.get(feature, {}),
                      tier=row.model_tier)
    if feature not in DEFAULTS:
        raise KeyError(f"Unknown AI feature: {feature}")
    return default_prompt(feature)


# ----------------------------------------------------------------------------- schema validation
_TYPES = {
    "object": dict, "array": list, "string": str, "boolean": bool,
    "number": (int, float), "integer": int, "null": type(None),
}


def _type_ok(value, expected) -> bool:
    names = expected if isinstance(expected, list) else [expected]
    for name in names:
        py = _TYPES.get(name)
        if py is None:
            return True
        if name in ("number", "integer") and isinstance(value, bool):
            continue
        if isinstance(value, py):
            return True
    return False


def validate_schema(data, schema: dict, path: str = "$") -> list[str]:
    """Return a list of problems ([] when `data` satisfies the schema subset)."""
    errors: list[str] = []
    if not schema:
        return errors
    expected = schema.get("type")
    if expected and not _type_ok(data, expected):
        return [f"{path}: expected {expected}"]
    if "enum" in schema and data not in schema["enum"]:
        errors.append(f"{path}: not one of {schema['enum']}")
    if isinstance(data, dict):
        for key in schema.get("required", []):
            if key not in data:
                errors.append(f"{path}.{key}: missing")
        for key, sub in schema.get("properties", {}).items():
            if key in data:
                errors.extend(validate_schema(data[key], sub, f"{path}.{key}"))
    if isinstance(data, list):
        if len(data) < schema.get("minItems", 0):
            errors.append(f"{path}: needs at least {schema['minItems']} items")
        items = schema.get("items")
        if items:
            for i, item in enumerate(data):
                errors.extend(validate_schema(item, items, f"{path}[{i}]"))
    return errors
