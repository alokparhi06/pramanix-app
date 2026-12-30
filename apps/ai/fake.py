"""Offline, deterministic AI provider (AI_PROVIDER=fake).

Produces realistic, feature-aware JSON so the whole product can be demonstrated without a model:
JD skill extraction and resume parsing by keyword/regex matching against the skill master, MCQ drafting from
per-skill concept sheets, and coding problems with a Python reference solution and computed test cases.
The same inputs (including `seed`) always produce the same output.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from functools import lru_cache

from . import skilldata

# --------------------------------------------------------------------------------------------- keywords
_CASE_SENSITIVE = {"Excel", "Sales", "Spring", "Shell", "Node", "Elastic", "Rails", "Mongo", "Oracle", "QA", "UX",
                   "Presentation", "Express", "React", "Swift", "Dart", "Rust", "Ruby", "Go", "Git", "Helm",
                   "Leadership", "Communication", "Teamwork", "Security", "Networking", "Statistics", "Accounting"}
_SKIP = {"C", "R", "Py", "EF", "TS", "DL", "MVC", "ES6", "Bash"}


def _all_keywords() -> list[tuple[str, str]]:
    """(keyword, canonical name) pairs from the catalog when available plus the built-in skill data."""
    pairs: dict[str, str] = {}
    for name, _cat in skilldata.SKILLS:
        pairs[name] = name
    for alias, name in skilldata.ALIASES.items():
        pairs[alias] = name
    try:
        from apps.catalog.models import CatalogSkill, CatalogSkillAlias

        for name in CatalogSkill.objects.filter(is_active=True).values_list("name", flat=True)[:2000]:
            pairs.setdefault(name, name)
        for alias, name in (CatalogSkillAlias.objects.filter(status="approved", skill__isnull=False)
                            .values_list("alias", "skill__name")[:5000]):
            pairs.setdefault(alias, name)
    except Exception:
        pass
    return sorted(pairs.items(), key=lambda kv: -len(kv[0]))


@lru_cache(maxsize=4096)
def _kw_regex(keyword: str) -> re.Pattern:
    flags = 0 if (len(keyword) <= 4 or keyword in _CASE_SENSITIVE) else re.IGNORECASE
    return re.compile(r"(?<![\w+#.])" + re.escape(keyword) + r"(?![\w+#])", flags)


def find_skills(text: str) -> list[dict]:
    """Skills mentioned in text: [{"name", "first", "count", "lines": [line indexes]}] in order of appearance."""
    lines = text.splitlines() or [text]
    found: dict[str, dict] = {}
    taken: list[tuple[int, int, int]] = []  # (line, start, end) spans already claimed by longer keywords
    for kw, canon in _all_keywords():
        if kw in _SKIP:
            continue
        rx = _kw_regex(kw)
        for li, line in enumerate(lines):
            for m in rx.finditer(line):
                s, e = m.span()
                if any(tl == li and s < te and e > ts for tl, ts, te in taken):
                    continue
                taken.append((li, s, e))
                rec = found.setdefault(canon, {"name": canon, "first": (li, s), "count": 0, "lines": [],
                                               "hits": []})
                rec["count"] += 1
                rec["hits"].append((li, s))
                rec["first"] = min(rec["first"], (li, s))
                if li not in rec["lines"]:
                    rec["lines"].append(li)
    return sorted(found.values(), key=lambda r: r["first"])


_YEARS = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years?|yrs?)\b", re.IGNORECASE)


def _years_in(line: str) -> float | None:
    vals = [float(m.group(1)) for m in _YEARS.finditer(line)]
    vals = [v for v in vals if 0 < v <= 45]
    return max(vals) if vals else None


# --------------------------------------------------------------------------------------------- JD extract
_NICE_PREFIX = ("nice to have", "nice-to-have", "good to have", "good-to-have", "bonus", "desirable")
_NICE_SUFFIX = ("preferred", "is a plus", "a plus", "optional", "advantage")
_CORE_HEADERS = ("requirement", "must have", "must-have", "required", "responsibilit", "qualification",
                 "what you", "key skills", "mandatory", "you have", "you will")
_STRONG = ("strong", "expert", "must", "deep", "excellent", "advanced", "proficien", "solid", "hands-on")


def jd_extract(v: dict) -> dict:
    text = str(v.get("text") or "")
    title = str(v.get("title") or "")
    lines = text.splitlines() or [text]
    # nice_from[i]: None = the line is core; n = text from character n onwards is nice-to-have
    nice_from: list[int | None] = []
    nice_mode = False
    for line in lines:
        low = line.lower()
        is_header = len(low.strip()) < 60
        prefix = min((low.find(mk) for mk in _NICE_PREFIX if mk in low), default=-1)
        if prefix >= 0:
            nice_mode = nice_mode or (is_header and not low[prefix:].split(":", 1)[-1].strip())
            nice_from.append(prefix)
            continue
        if any(mk in low for mk in _NICE_SUFFIX):
            nice_from.append(0)
            continue
        if is_header and any(h in low for h in _CORE_HEADERS):
            nice_mode = False
        nice_from.append(0 if nice_mode else None)
    skills = []
    for rec in find_skills(title + "\n" + text)[:20]:
        # line indexes are offset by one because the title is prepended
        text_lines = [li - 1 for li in rec["lines"] if li >= 1]
        hits = [(li - 1, pos) for li, pos in rec["hits"] if li >= 1]
        core = any(nice_from[li] is None or pos < nice_from[li] for li, pos in hits) if hits else True
        rel = [lines[li] for li in text_lines] or [title]
        strong = rec["count"] >= 2 or any(any(w in ln.lower() for w in _STRONG) for ln in rel)
        years = None
        for ln in rel:
            years = years or _years_in(ln)
        skills.append({
            "name": rec["name"], "importance": "core" if core else "nice",
            "weight": (1.5 if strong else 1.0) if core else 1.0, "expected_years": years,
        })
    return {"skills": skills, "seniority": _seniority(title, text, v.get("experience_min"), v.get("experience_max"))}


def _seniority(title: str, text: str, lo, hi) -> str:
    t = title.lower()
    if re.search(r"\b(senior|sr\.?|lead|principal|staff|architect|head)\b", t):
        return "senior"
    if re.search(r"\b(junior|jr\.?|graduate|intern|entry|fresher|trainee|associate)\b", t):
        return "junior"
    try:
        lo_f, hi_f = float(lo or 0), float(hi or 0)
    except (TypeError, ValueError):
        lo_f, hi_f = 0.0, 0.0
    if hi_f and hi_f <= 2:
        return "junior"
    if lo_f >= 6:
        return "senior"
    return "mid"


# --------------------------------------------------------------------------------------------- resume parse
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(\+?\d[\d\s().-]{8,}\d)")
_RANGE = re.compile(r"\b((?:19|20)\d{2})\s*(?:-|–|—|to)\s*((?:19|20)\d{2}|present|current|now|till date)\b",
                    re.IGNORECASE)
_TITLE_WORDS = re.compile(r"\b(engineer|developer|manager|analyst|architect|designer|consultant|lead|scientist|"
                          r"administrator|tester|intern|specialist|executive|officer|programmer|devops|sre)\b",
                          re.IGNORECASE)
_EDU = re.compile(r"\b(b\.?\s?tech|m\.?\s?tech|b\.?e\.?|bachelor|master|mba|b\.?sc|m\.?sc|ph\.?d|bca|mca|"
                  r"diploma|university|college|institute)\b", re.IGNORECASE)
_CERT = re.compile(r"\b(certified|certification|certificate)\b", re.IGNORECASE)


def resume_parse(v: dict) -> dict:
    text = str(v.get("text") or "")
    lines = [ln.strip() for ln in text.splitlines()]
    nonempty = [ln for ln in lines if ln]
    email = (_EMAIL.search(text).group(0) if _EMAIL.search(text) else "")
    phone = ""
    for m in _PHONE.finditer(text):
        if len(re.sub(r"\D", "", m.group(1))) >= 10:
            phone = m.group(1).strip()
            break
    name = ""
    for ln in nonempty[:6]:
        if "@" in ln or re.search(r"\d", ln) or len(ln.split()) > 5:
            continue
        if re.search(r"resume|curriculum|vitae|profile", ln, re.IGNORECASE):
            continue
        name = ln.title() if ln.isupper() else ln
        break
    title = ""
    for ln in nonempty[:15]:
        if ln != name and len(ln) < 80 and _TITLE_WORDS.search(ln) and "@" not in ln:
            title = re.split(r"\s+(?:at|@|\|)\s+|,", ln)[0].strip(" -–:")
            break
    location = ""
    m = re.search(r"(?:location|address|based in)\s*[:\-]\s*([^\n|]{2,80})", text, re.IGNORECASE)
    if m:
        location = m.group(1).strip()

    total = None
    stated = [y for y in (_years_in(ln) for ln in nonempty if re.search(r"experience", ln, re.IGNORECASE)) if y]
    roles, years_from_roles = [], 0.0
    for ln in nonempty:
        rm = _RANGE.search(ln)
        if not rm:
            continue
        start = int(rm.group(1))
        end_raw = rm.group(2).lower()
        end = 2026 if not end_raw.isdigit() else int(end_raw)
        span = max(0, end - start)
        years_from_roles += span
        head = _RANGE.sub("", ln).strip(" -–|,()")
        parts = re.split(r"\s+(?:at|@)\s+|\s*\|\s*|,\s*", head, maxsplit=1)
        roles.append({"title": parts[0].strip() if parts else head, "company": parts[1].strip() if len(parts) > 1 else "",
                      "from": rm.group(1), "to": rm.group(2), "years": span})
    if stated:
        total = max(stated)
    elif years_from_roles:
        total = min(45.0, years_from_roles)
    skills = []
    for rec in find_skills(text)[:30]:
        yrs = None
        for li in rec["lines"]:
            yrs = yrs or _years_in(lines[li] if li < len(lines) else "")
        if yrs is None and total:
            yrs = round(min(total, total * min(1.0, 0.4 + 0.2 * rec["count"])), 1)
        if yrs is not None and total:
            yrs = min(yrs, total)
        skills.append({"name": rec["name"], "years": yrs})
    education = [{"degree": ln[:150], "institution": "", "year": ""} for ln in nonempty if _EDU.search(ln)][:5]
    certifications = [ln[:150] for ln in nonempty if _CERT.search(ln)][:10]
    top = ", ".join(s["name"] for s in skills[:4])
    summary = ""
    for ln in nonempty:
        if len(ln) > 100 and not _RANGE.search(ln):
            summary = ln[:400]
            break
    if not summary and (title or top):
        summary = f"{title or 'Professional'}" + (f" with {total:g} years of experience" if total else "") + \
            (f", skilled in {top}." if top else ".")
    return {"name": name, "email": email, "phone": phone, "location": location, "current_title": title,
            "total_experience_years": total, "skills": skills, "roles": roles[:10], "education": education,
            "certifications": certifications, "summary": summary}


# --------------------------------------------------------------------------------------------- MCQ
_GENERIC = [
    ("unit testing", "verifies small units of code in isolation so regressions are caught early"),
    ("code review", "lets peers catch defects and share knowledge before changes are merged"),
    ("version control", "records every change so work can be compared, reverted and merged safely"),
    ("structured logging", "records machine-readable runtime events that make production issues diagnosable"),
    ("caching", "keeps results of expensive operations so repeated requests are served faster"),
    ("input validation", "rejects malformed or malicious data before it reaches business logic"),
    ("refactoring", "improves internal structure without changing external behaviour"),
    ("profiling", "measures where time and memory are spent to guide optimisation"),
    ("dependency pinning", "fixes third-party package versions so builds are reproducible"),
    ("error handling", "detects failures and responds predictably instead of crashing"),
    ("continuous integration", "builds and tests every change automatically to surface problems quickly"),
    ("least privilege", "grants each component only the permissions it strictly needs"),
]

_SOFT = [
    ("active listening", "confirms understanding by paraphrasing and asking clarifying questions"),
    ("stakeholder alignment", "agrees goals and success criteria with everyone affected before work starts"),
    ("constructive feedback", "describes specific behaviour and its impact, with a suggestion to improve"),
    ("prioritisation", "orders work by impact and urgency so the most valuable tasks are done first"),
    ("escalation", "raises a blocker early to the person who can resolve it, with facts and options"),
    ("delegation", "assigns work with clear outcomes and authority while staying available for support"),
    ("conflict resolution", "focuses on shared interests rather than positions to reach agreement"),
    ("time boxing", "limits a task to a fixed period to avoid over-investing in it"),
    ("written updates", "summarise status, risks and next steps so readers can act without a meeting"),
    ("root-cause analysis", "asks why repeatedly until the underlying cause of a problem is found"),
]

_CONCEPTS: dict[str, list[tuple[str, str]]] = {
    "python": [
        ("list comprehensions", "build a new list from an iterable in a single readable expression"),
        ("generators", "produce values lazily with yield, keeping memory use constant"),
        ("decorators", "wrap a function to add behaviour without changing its code"),
        ("context managers", "guarantee setup and cleanup around a block using the with statement"),
        ("the GIL", "allows only one thread to execute Python bytecode at a time in CPython"),
        ("virtual environments", "isolate a project's installed packages from other projects"),
        ("dataclasses", "generate __init__, __repr__ and comparison methods from annotated fields"),
        ("type hints", "document expected types so static checkers can find mistakes before runtime"),
        ("dictionaries", "map hashable keys to values with average constant-time lookup"),
        ("asyncio", "runs many I/O-bound tasks concurrently on a single thread with an event loop"),
    ],
    "javascript": [
        ("closures", "let a function remember variables from the scope where it was created"),
        ("promises", "represent the eventual result of an asynchronous operation"),
        ("async/await", "write asynchronous code that reads like sequential code"),
        ("the event loop", "runs queued callbacks after the call stack is empty"),
        ("strict equality (===)", "compares value and type without coercion"),
        ("let and const", "declare block-scoped bindings, with const preventing reassignment"),
        ("prototypes", "provide inherited properties through the object's prototype chain"),
        ("arrow functions", "inherit this from the surrounding lexical scope"),
        ("destructuring", "unpacks values from arrays or properties from objects into variables"),
    ],
    "sql": [
        ("indexes", "speed up lookups on columns at the cost of extra storage and slower writes"),
        ("INNER JOIN", "returns only rows that have matching values in both tables"),
        ("LEFT JOIN", "keeps every row of the left table, filling missing matches with NULL"),
        ("GROUP BY", "collapses rows sharing values so aggregates can be computed per group"),
        ("HAVING", "filters groups after aggregation, unlike WHERE which filters rows"),
        ("transactions", "make a set of statements succeed or fail together"),
        ("normalisation", "removes redundant data by splitting it into related tables"),
        ("window functions", "compute values across related rows without collapsing them"),
        ("primary keys", "uniquely identify each row and cannot be NULL"),
    ],
    "java": [
        ("the JVM", "executes bytecode so the same program runs on any supported platform"),
        ("interfaces", "define a contract of methods that implementing classes must provide"),
        ("garbage collection", "reclaims memory of objects that are no longer reachable"),
        ("checked exceptions", "must be declared or handled at compile time"),
        ("generics", "provide compile-time type safety for collections and methods"),
        ("the String pool", "reuses identical string literals to save memory"),
        ("streams", "process collections declaratively with map, filter and reduce"),
        ("synchronized", "lets only one thread at a time enter a block for a given monitor"),
        ("HashMap", "stores key-value pairs with average constant-time access by hash"),
    ],
    "c#": [
        ("LINQ", "queries collections and data sources with a uniform, declarative syntax"),
        ("async/await", "frees the calling thread while awaiting I/O-bound work"),
        ("value types", "are copied on assignment and usually live inline rather than on the heap"),
        ("IDisposable", "releases unmanaged resources deterministically, usually via using"),
        ("properties", "expose fields through get and set accessors with optional logic"),
        ("delegates", "hold references to methods so they can be passed and invoked later"),
        ("nullable reference types", "let the compiler warn about possible null dereferences"),
        ("records", "provide value-based equality for immutable data types"),
        ("extension methods", "add methods to existing types without modifying them"),
    ],
    ".net": [
        ("dependency injection", "supplies a class's dependencies from a container instead of creating them"),
        ("middleware", "forms the request pipeline where each component can handle or pass on a request"),
        ("Entity Framework Core", "maps .NET classes to database tables and translates LINQ to SQL"),
        ("configuration providers", "load settings from files, environment variables and secrets in layers"),
        ("the generic host", "manages app startup, lifetime, logging and dependency injection"),
        ("Kestrel", "is the cross-platform web server that ASP.NET Core apps run on"),
        ("scoped services", "create one instance per request in the DI container"),
        ("minimal APIs", "define HTTP endpoints with very little ceremony"),
    ],
    "react": [
        ("hooks", "let function components use state and lifecycle features"),
        ("useEffect", "runs side effects after render, optionally when dependencies change"),
        ("keys in lists", "help React identify which items changed, were added or removed"),
        ("props", "pass read-only data from a parent component to a child"),
        ("state lifting", "moves shared state to the closest common ancestor"),
        ("memoisation with useMemo", "caches an expensive computed value between renders"),
        ("context", "shares values deeply without passing props through every level"),
        ("controlled components", "keep form input values in React state"),
    ],
    "django": [
        ("the ORM", "maps Python model classes to database tables and builds SQL queries"),
        ("migrations", "version and apply changes to the database schema"),
        ("select_related", "follows foreign keys in the same query to avoid N+1 queries"),
        ("middleware", "processes every request and response globally"),
        ("CSRF protection", "rejects cross-site form posts that lack a valid token"),
        ("class-based views", "organise request handling into reusable methods and mixins"),
        ("signals", "let decoupled code react when certain actions occur"),
        ("the template engine", "renders HTML with auto-escaping of variables"),
    ],
    "docker": [
        ("images", "are immutable layered templates from which containers are created"),
        ("multi-stage builds", "keep build tools out of the final, smaller image"),
        ("volumes", "persist data outside the container's writable layer"),
        ("the build cache", "reuses unchanged layers to make rebuilds faster"),
        ("docker compose", "defines and runs multi-container applications from one file"),
        ("health checks", "let the runtime know whether a container is working correctly"),
        ("networks", "let containers discover and talk to each other by name"),
    ],
    "kubernetes": [
        ("pods", "are the smallest deployable units, holding one or more containers"),
        ("deployments", "declare the desired replicas and roll out updates gradually"),
        ("services", "give a stable network endpoint to a changing set of pods"),
        ("ConfigMaps", "inject non-secret configuration into pods"),
        ("liveness probes", "restart containers that stop responding"),
        ("horizontal pod autoscaling", "adjusts replica count based on observed load"),
        ("namespaces", "partition cluster resources between teams or environments"),
    ],
    "postgresql": [
        ("MVCC", "lets readers and writers work without blocking each other using row versions"),
        ("VACUUM", "reclaims space from dead row versions and prevents wraparound"),
        ("EXPLAIN ANALYZE", "shows the executed plan with real timings"),
        ("JSONB", "stores JSON in a binary format that can be indexed"),
        ("GIN indexes", "speed up searches inside arrays, JSONB and full-text documents"),
        ("schemas", "group tables into namespaces within one database"),
        ("foreign keys", "enforce that referenced rows exist in the parent table"),
    ],
    "aws": [
        ("IAM roles", "grant temporary permissions to services without long-lived keys"),
        ("S3", "stores objects durably and serves them over HTTP"),
        ("auto scaling groups", "add or remove EC2 instances to match demand"),
        ("VPCs", "isolate cloud resources in a private virtual network"),
        ("CloudWatch", "collects metrics, logs and alarms for AWS resources"),
        ("Lambda", "runs code in response to events without managing servers"),
        ("RDS", "provides managed relational databases with backups and patching"),
    ],
}
_SOFT_SKILLS = {"communication", "teamwork", "leadership", "problem solving", "critical thinking", "time management",
                "stakeholder management", "mentoring", "negotiation", "adaptability", "attention to detail",
                "presentation", "customer support", "sales", "project management", "product management"}

_SINGLE_TEMPLATES = {
    "easy": [
        "In {skill}, what is the main purpose of {concept}?",
        "Which statement best describes {concept} in {skill}?",
        "What does {concept} help you achieve when working with {skill}?",
    ],
    "medium": [
        "A team using {skill} needs something that {desc}. Which should they use?",
        "While building a feature with {skill}, you want to {desc_verb}. Which approach fits best?",
        "Which {skill} concept is designed so that it {desc}?",
    ],
    "hard": [
        "In a large {skill} codebase under production load, a reviewer asks for something that {desc}. "
        "Which choice addresses this most directly?",
        "An incident review on a {skill} system concludes the team lacked a mechanism that {desc}. "
        "What should they introduce?",
        "Which {skill} technique would a senior engineer pick when the requirement is that it {desc}?",
    ],
}


def _concepts_for(skill: str) -> list[tuple[str, str]]:
    key = skill.strip().lower()
    if key in _SOFT_SKILLS:
        return list(_SOFT)
    specific = _CONCEPTS.get(key, [])
    return specific + [c for c in _GENERIC if c[0] not in {s[0] for s in specific}]


def _rng(*parts) -> random.Random:
    digest = hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", str(text).lower()).strip()


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _mcq_candidates(skill: str, difficulty: str, qtype: str, rng: random.Random) -> list[dict]:
    concepts = _concepts_for(skill)
    out: list[dict] = []
    if qtype == "true_false":
        for i, (concept, desc) in enumerate(concepts):
            truthful = rng.random() < 0.55
            other = concepts[(i + 1 + rng.randrange(len(concepts) - 1)) % len(concepts)]
            stmt_desc = desc if truthful else other[1]
            prefix = {"easy": "", "medium": "In practice, ", "hard": "Under production conditions, "}[difficulty]
            text = f"True or false: {prefix}in {skill}, {concept} {stmt_desc}."
            expl = f"{_cap(concept)} {desc}." if truthful else \
                f"False. That describes {other[0]}; {concept} {desc}."
            out.append({"type": "true_false", "text": text,
                        "options": [{"text": "True", "is_correct": truthful}, {"text": "False", "is_correct": not truthful}],
                        "explanation": expl})
        return out
    if qtype == "mcq_multi":
        for i in range(len(concepts)):
            a, b = concepts[i], concepts[(i + 3) % len(concepts)]
            others = [c for c in concepts if c not in (a, b)]
            rng.shuffle(others)
            if len(others) < 3:
                continue
            opts = [
                {"text": f"{_cap(a[0])} {a[1]}.", "is_correct": True},
                {"text": f"{_cap(b[0])} {b[1]}.", "is_correct": True},
                {"text": f"{_cap(a[0])} {others[0][1]}.", "is_correct": False},
                {"text": f"{_cap(b[0])} {others[1][1]}.", "is_correct": False},
            ]
            if difficulty == "hard":
                opts.append({"text": f"{_cap(others[2][0])} {a[1]}.", "is_correct": False})
            rng.shuffle(opts)
            stem = {"easy": "Which statements about {a} and {b} in {skill} are correct? Select all that apply.",
                    "medium": "You are explaining {a} and {b} to a new {skill} developer. Which statements are "
                              "accurate? Select all that apply.",
                    "hard": "During a design review of a {skill} system, which claims about {a} and {b} hold? "
                            "Select all that apply."}[difficulty]
            out.append({"type": "mcq_multi", "text": stem.format(a=a[0], b=b[0], skill=skill), "options": opts,
                        "explanation": f"{_cap(a[0])} {a[1]}; {b[0]} {b[1]}. "
                                       "The other options attach a purpose to the wrong concept."})
        return out
    # single choice
    for template in _SINGLE_TEMPLATES[difficulty]:
        for concept, desc in concepts:
            others = [c for c in concepts if c[0] != concept]
            rng.shuffle(others)
            if len(others) < 3:
                continue
            asks_name = "{desc" in template
            text = template.format(skill=skill, concept=concept, desc=desc, desc_verb=_infinitive(desc))
            if asks_name:
                opts = [{"text": _cap(concept), "is_correct": True}] + \
                       [{"text": _cap(o[0]), "is_correct": False} for o in others[:3]]
            else:
                opts = [{"text": _cap(desc), "is_correct": True}] + \
                       [{"text": _cap(o[1]), "is_correct": False} for o in others[:3]]
            rng.shuffle(opts)
            out.append({"type": "mcq_single", "text": text, "options": opts,
                        "explanation": f"{_cap(concept)} {desc}. "
                                       f"The other options describe different concepts."})
    return out


def _infinitive(desc: str) -> str:
    first, _, rest = desc.partition(" ")
    base = {"is": "be", "are": "be", "has": "have", "does": "do"}.get(first)
    if base is None:
        if first.endswith("ies"):
            base = first[:-3] + "y"
        elif first.endswith(("sses", "shes", "ches", "xes")):
            base = first[:-2]
        elif first.endswith("s") and not first.endswith("ss"):
            base = first[:-1]
        else:
            base = first
    return f"{base} {rest}".strip()


def mcq_generate(v: dict) -> dict:
    skill = str(v.get("skill") or "General")
    difficulty = str(v.get("difficulty") or "medium").lower()
    difficulty = difficulty if difficulty in _SINGLE_TEMPLATES else "medium"
    qtype = str(v.get("type") or "mcq_single")
    if qtype not in ("mcq_single", "mcq_multi", "true_false"):
        qtype = "mcq_single"
    count = max(1, min(int(v.get("count") or 1), 20))
    avoid = {_norm(a) for a in (v.get("avoid") or []) if a}
    if v.get("original"):
        avoid.add(_norm(v["original"]))
    rng = _rng("mcq", skill.lower(), difficulty, qtype, v.get("seed", 0))
    pool = _mcq_candidates(skill, difficulty, qtype, rng)
    rng.shuffle(pool)
    if not pool:
        pool = _mcq_candidates(skill, difficulty, "mcq_single", rng)
    chosen = [q for q in pool if _norm(q["text"]) not in avoid][:count]
    lang = v.get("language") or "en"
    for q in chosen:
        q.update({"difficulty": difficulty, "skill": skill, "language": lang})
    return {"questions": chosen}


# --------------------------------------------------------------------------------------------- coding
def _p_sum_even(rng):
    n = rng.randint(1, 12)
    nums = [rng.randint(-50, 99) for _ in range(n)]
    return f"{n}\n{' '.join(map(str, nums))}\n"


def _s_sum_even(inp):
    nums = list(map(int, inp.split()[1:]))
    return str(sum(x for x in nums if x % 2 == 0))


def _p_reverse_words(rng):
    words = ["alpha", "beta", "gamma", "delta", "omega", "pramanix", "hire", "code", "test", "data", "cloud"]
    return " ".join(rng.choice(words) for _ in range(rng.randint(1, 8))) + "\n"


def _s_reverse_words(inp):
    return " ".join(reversed(inp.split()))


def _p_vowels(rng):
    letters = "abcdefghijklmnopqrstuvwxyz AEIOU"
    return "".join(rng.choice(letters) for _ in range(rng.randint(1, 40))).strip() + "x\n"


def _s_vowels(inp):
    return str(sum(1 for ch in inp.strip().lower() if ch in "aeiou"))


def _p_brackets(rng):
    s = []
    depth = 0
    for _ in range(rng.randint(1, 16)):
        if depth and rng.random() < 0.45:
            s.append(")]}"[rng.randrange(3)] if rng.random() < 0.2 else _closer(s))
            depth -= 1
        else:
            s.append("([{"[rng.randrange(3)])
            depth += 1
    return "".join(s) + "\n"


def _closer(s):
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack = []
    for ch in s:
        if ch in pairs:
            stack.append(ch)
        elif stack:
            stack.pop()
    return pairs[stack[-1]] if stack else ")"


def _s_brackets(inp):
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for ch in inp.strip():
        if ch in "([{":
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return "NO"
    return "YES" if not stack else "NO"


def _p_max_sub(rng):
    n = rng.randint(1, 15)
    return f"{n}\n{' '.join(str(rng.randint(-20, 20)) for _ in range(n))}\n"


def _s_max_sub(inp):
    nums = list(map(int, inp.split()[1:]))
    best = cur = nums[0]
    for x in nums[1:]:
        cur = max(x, cur + x)
        best = max(best, cur)
    return str(best)


def _p_pairs(rng):
    n = rng.randint(2, 12)
    target = rng.randint(-5, 15)
    return f"{n} {target}\n{' '.join(str(rng.randint(-5, 10)) for _ in range(n))}\n"


def _s_pairs(inp):
    parts = list(map(int, inp.split()))
    n, target, nums = parts[0], parts[1], parts[2:]
    seen: dict[int, int] = {}
    count = 0
    for x in nums[:n]:
        count += seen.get(target - x, 0)
        seen[x] = seen.get(x, 0) + 1
    return str(count)


def _p_longest(rng):
    return "".join(rng.choice("abcdeabcxyz") for _ in range(rng.randint(1, 30))) + "\n"


def _s_longest(inp):
    s = inp.strip()
    last: dict[str, int] = {}
    start = best = 0
    for i, ch in enumerate(s):
        if ch in last and last[ch] >= start:
            start = last[ch] + 1
        last[ch] = i
        best = max(best, i - start + 1)
    return str(best)


def _p_intervals(rng):
    n = rng.randint(1, 8)
    rows = []
    for _ in range(n):
        a = rng.randint(0, 30)
        rows.append(f"{a} {a + rng.randint(0, 8)}")
    return f"{n}\n" + "\n".join(rows) + "\n"


def _s_intervals(inp):
    nums = list(map(int, inp.split()))
    n = nums[0]
    iv = sorted((nums[1 + 2 * i], nums[2 + 2 * i]) for i in range(n))
    merged = [list(iv[0])]
    for a, b in iv[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return "\n".join(f"{a} {b}" for a, b in merged)


def _p_topword(rng):
    words = ["api", "cloud", "data", "test", "code", "build", "ship"]
    return " ".join(rng.choice(words) for _ in range(rng.randint(1, 20))) + "\n"


def _s_topword(inp):
    counts: dict[str, int] = {}
    for w in inp.split():
        counts[w] = counts.get(w, 0) + 1
    best = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    return f"{best[0]} {best[1]}"


_PROBLEMS = [
    {"key": "sum_even", "difficulty": "easy", "title": "Sum of even numbers",
     "statement": "Given a list of integers, print the sum of the even numbers in it. Print 0 if there are none.",
     "input_format": "The first line contains n. The second line contains n space-separated integers.",
     "output_format": "A single integer: the sum of the even values.",
     "constraints": "1 ≤ n ≤ 10^5; -10^9 ≤ value ≤ 10^9", "gen": _p_sum_even, "solve": _s_sum_even,
     "edge": ["1\n7\n", "3\n-2 -4 5\n"],
     "ref": "import sys\n\ndef main():\n    data = sys.stdin.read().split()\n    nums = list(map(int, data[1:]))\n"
            "    print(sum(x for x in nums if x % 2 == 0))\n\nmain()\n"},
    {"key": "reverse_words", "difficulty": "easy", "title": "Reverse the words",
     "statement": "Read a line of words separated by spaces and print the words in reverse order, separated by "
                  "single spaces.",
     "input_format": "One line of text.", "output_format": "The words in reverse order.",
     "constraints": "1 ≤ number of words ≤ 10^4", "gen": _p_reverse_words, "solve": _s_reverse_words,
     "edge": ["solo\n", "a   b    c\n"],
     "ref": "import sys\n\nprint(' '.join(reversed(sys.stdin.read().split())))\n"},
    {"key": "vowels", "difficulty": "easy", "title": "Count the vowels",
     "statement": "Count how many vowels (a, e, i, o, u, in either case) appear in the given text.",
     "input_format": "One line of text.", "output_format": "A single integer.",
     "constraints": "1 ≤ length ≤ 10^5", "gen": _p_vowels, "solve": _s_vowels, "edge": ["xyz\n", "AEIOUaeiou\n"],
     "ref": "import sys\n\ntext = sys.stdin.read().strip().lower()\nprint(sum(1 for ch in text if ch in 'aeiou'))\n"},
    {"key": "brackets", "difficulty": "medium", "title": "Balanced brackets",
     "statement": "A string contains only the characters ()[]{}. Print YES if every bracket is closed by the "
                  "matching bracket in the correct order, otherwise print NO.",
     "input_format": "One line containing the bracket string.", "output_format": "YES or NO.",
     "constraints": "1 ≤ length ≤ 10^5", "gen": _p_brackets, "solve": _s_brackets, "edge": ["([)]\n", "{[()()]}\n"],
     "ref": "import sys\n\ndef main():\n    s = sys.stdin.read().strip()\n    pairs = {')': '(', ']': '[', '}': '{'}\n"
            "    stack = []\n    for ch in s:\n        if ch in '([{':\n            stack.append(ch)\n"
            "        elif ch in pairs:\n            if not stack or stack.pop() != pairs[ch]:\n"
            "                print('NO')\n                return\n    print('YES' if not stack else 'NO')\n\nmain()\n"},
    {"key": "max_subarray", "difficulty": "medium", "title": "Maximum subarray sum",
     "statement": "Given n integers, find the largest possible sum of a non-empty contiguous subarray.",
     "input_format": "The first line contains n. The second line contains n integers.",
     "output_format": "A single integer: the maximum subarray sum.",
     "constraints": "1 ≤ n ≤ 10^5; -10^4 ≤ value ≤ 10^4", "gen": _p_max_sub, "solve": _s_max_sub,
     "edge": ["3\n-5 -2 -9\n", "1\n42\n"],
     "ref": "import sys\n\ndef main():\n    nums = list(map(int, sys.stdin.read().split()[1:]))\n    best = cur = nums[0]\n"
            "    for x in nums[1:]:\n        cur = max(x, cur + x)\n        best = max(best, cur)\n    print(best)\n\nmain()\n"},
    {"key": "pair_count", "difficulty": "medium", "title": "Pairs with a target sum",
     "statement": "Count the pairs of positions i < j such that a[i] + a[j] equals the target.",
     "input_format": "The first line contains n and target. The second line contains n integers.",
     "output_format": "A single integer: the number of pairs.",
     "constraints": "2 ≤ n ≤ 10^5", "gen": _p_pairs, "solve": _s_pairs, "edge": ["4 2\n1 1 1 1\n", "2 100\n1 2\n"],
     "ref": "import sys\n\ndef main():\n    p = list(map(int, sys.stdin.read().split()))\n    n, target, nums = p[0], p[1], p[2:]\n"
            "    seen = {}\n    count = 0\n    for x in nums[:n]:\n        count += seen.get(target - x, 0)\n"
            "        seen[x] = seen.get(x, 0) + 1\n    print(count)\n\nmain()\n"},
    {"key": "top_word", "difficulty": "medium", "title": "Most frequent word",
     "statement": "Print the word that occurs most often and its count. On a tie, print the alphabetically "
                  "smallest word.",
     "input_format": "One line of lowercase words.", "output_format": "The word and its count, separated by a space.",
     "constraints": "1 ≤ words ≤ 10^5", "gen": _p_topword, "solve": _s_topword, "edge": ["b a\n", "z z y y y\n"],
     "ref": "import sys\n\ncounts = {}\nfor w in sys.stdin.read().split():\n    counts[w] = counts.get(w, 0) + 1\n"
            "w, c = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]\nprint(w, c)\n"},
    {"key": "longest_unique", "difficulty": "hard", "title": "Longest substring without repeats",
     "statement": "Find the length of the longest substring that contains no repeated characters.",
     "input_format": "One line containing the string.", "output_format": "A single integer.",
     "constraints": "1 ≤ length ≤ 10^5", "gen": _p_longest, "solve": _s_longest, "edge": ["aaaa\n", "abcdef\n"],
     "ref": "import sys\n\ndef main():\n    s = sys.stdin.read().strip()\n    last = {}\n    start = best = 0\n"
            "    for i, ch in enumerate(s):\n        if ch in last and last[ch] >= start:\n            start = last[ch] + 1\n"
            "        last[ch] = i\n        best = max(best, i - start + 1)\n    print(best)\n\nmain()\n"},
    {"key": "merge_intervals", "difficulty": "hard", "title": "Merge overlapping intervals",
     "statement": "Merge all overlapping (or touching) closed intervals and print the result sorted by start.",
     "input_format": "The first line contains n. Each of the next n lines contains a start and an end.",
     "output_format": "One merged interval per line: start and end separated by a space.",
     "constraints": "1 ≤ n ≤ 10^5; 0 ≤ start ≤ end ≤ 10^9", "gen": _p_intervals, "solve": _s_intervals,
     "edge": ["1\n5 5\n", "3\n1 4\n4 6\n8 9\n"],
     "ref": "import sys\n\ndef main():\n    v = list(map(int, sys.stdin.read().split()))\n    n = v[0]\n"
            "    iv = sorted((v[1 + 2 * i], v[2 + 2 * i]) for i in range(n))\n    merged = [list(iv[0])]\n"
            "    for a, b in iv[1:]:\n        if a <= merged[-1][1]:\n            merged[-1][1] = max(merged[-1][1], b)\n"
            "        else:\n            merged.append([a, b])\n    print('\\n'.join(f'{a} {b}' for a, b in merged))\n\nmain()\n"},
]

STARTER_CODES = {
    "python": "import sys\n\n\ndef solve(data: str) -> str:\n    # Write your solution here\n    return \"\"\n\n\n"
              "if __name__ == \"__main__\":\n    print(solve(sys.stdin.read()))\n",
    "javascript": "const data = require('fs').readFileSync(0, 'utf8');\n\nfunction solve(data) {\n"
                  "  // Write your solution here\n  return '';\n}\n\nconsole.log(solve(data));\n",
    "java": "import java.io.*;\nimport java.util.*;\n\npublic class Main {\n    static String solve(String data) {\n"
            "        // Write your solution here\n        return \"\";\n    }\n\n"
            "    public static void main(String[] args) throws IOException {\n"
            "        String data = new String(System.in.readAllBytes());\n        System.out.println(solve(data));\n    }\n}\n",
    "csharp": "using System;\nusing System.IO;\nusing System.Linq;\n\npublic class Program\n{\n"
              "    static string Solve(string data)\n    {\n        // Write your solution here\n        return \"\";\n    }\n\n"
              "    public static void Main()\n    {\n        var data = Console.In.ReadToEnd();\n"
              "        Console.WriteLine(Solve(data));\n    }\n}\n",
}


def coding_generate(v: dict) -> dict:
    skill = str(v.get("skill") or "Programming")
    difficulty = str(v.get("difficulty") or "medium").lower()
    avoid = {_norm(a) for a in (v.get("avoid") or []) if a}
    rng = _rng("coding", skill.lower(), difficulty, v.get("seed", 0))
    pool = [p for p in _PROBLEMS if p["difficulty"] == difficulty] or list(_PROBLEMS)
    rng.shuffle(pool)
    fresh = [p for p in pool if _norm(p["title"]) not in avoid]
    if not fresh:
        fresh = [p for p in _PROBLEMS if _norm(p["title"]) not in avoid] or pool
    prob = fresh[0]
    inputs: list[str] = []
    for edge in prob["edge"]:
        inputs.append(edge)
    while len(inputs) < 8:
        candidate = prob["gen"](rng)
        if candidate not in inputs:
            inputs.append(candidate)
    visible_inputs = [inputs[2], inputs[3]]
    hidden_inputs = [inputs[0], inputs[1]] + inputs[4:8]
    cases = []
    for inp in visible_inputs:
        cases.append({"visibility": "visible", "input": inp, "expected_output": prob["solve"](inp) + "\n",
                      "weight": 1, "explanation": ""})
    for inp in hidden_inputs:
        cases.append({"visibility": "hidden", "input": inp, "expected_output": prob["solve"](inp) + "\n",
                      "weight": 1, "explanation": ""})
    examples = [{"input": c["input"], "output": c["expected_output"], "explanation": ""} for c in cases[:2]]
    context = f" This problem is part of a {skill} assessment." if skill.lower() not in ("programming",) else ""
    return {
        "title": prob["title"], "statement": prob["statement"] + context,
        "input_format": prob["input_format"], "output_format": prob["output_format"],
        "constraints": prob["constraints"], "examples": examples, "reference_language": "python",
        "reference_solution": prob["ref"], "starter_codes": dict(STARTER_CODES), "test_cases": cases,
        "time_limit_ms": {"easy": 1000, "medium": 2000, "hard": 3000}.get(difficulty, 2000), "memory_mb": 256,
        "language": v.get("language") or "en",
    }


# --------------------------------------------------------------------------------------------- entry point
HANDLERS = {
    "jd_extract": jd_extract,
    "resume_parse": resume_parse,
    "mcq_generate": mcq_generate,
    "mcq_regenerate": mcq_generate,
    "coding_generate": coding_generate,
    "ping": lambda v: {"ok": True},
}


def complete(feature: str, variables: dict) -> dict:
    handler = HANDLERS.get(feature)
    if handler is None:
        return {}
    return handler(dict(variables))
