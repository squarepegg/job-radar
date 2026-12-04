"""Your search profile. Everything personal to the person running the radar lives here.

radar.py imports these; edit this file, not radar.py. The defaults describe the
author's search: Staff/Principal backend or platform engineer, remote and
eligible from Canada, at least CAD 180k, no hard Go/Rust requirement. Change the
regexes, the score weights and the floor to describe yours.
"""
import re

# -------------------- comp floor --------------------
MIN_COMP_CAD = 180_000


# -------------------- titles, locations, scoring --------------------
TITLE_OK = re.compile(
    r"\b(staff|principal|senior staff|lead engineer|architect|forward deployed)\b",
    re.I,
)
TITLE_SENIOR = re.compile(r"\b(senior|sr\.?)\b", re.I)
TITLE_BAD = re.compile(
    r"\b(manager|director|vp|vice president|head of|intern|new grad|junior|"
    r"graduate|writer|designer|product manager|program manager|project manager|"
    r"analyst|recruiter|marketing|sales|account executive|customer success|"
    r"technical writer|gtm|revenue|strategist|professional services|"
    r"solutions architect|frontend|mobile|ios|android|operations lead|"
    r"chief of staff|accountant|business systems|machine learning engineer|"
    r"ml engineer|data scientist|mlops|scientist|specialist|consultant|"
    r"educator|advocate|evangelist|counsel|legal|strategy|strategic|"
    r"partnerships|associate|solution architect|demo engineer|"
    r"support engineer|solutions engineer|implementation|security|network|"
    r"compliance|firmware|embedded|hardware|kernel|gpu|cuda|compiler|"
    r"devsecops|secops|appsec|infosec|dbre|dba|database reliability)\b",
    re.I,
)
# A title must name an engineering job; "Staff"/"Principal"/"Senior" alone is not
# enough (Staff Accountant, Principal Pricing Intelligence, Senior Data Architect).
TITLE_ENG = re.compile(
    r"\b(engineers?|engineering|developers?|programmer|swe|sre|devops|"
    r"member of (?:the )?technical staff|"
    r"(?:software|platform|systems|backend|back-end|cloud|infrastructure|"
    r"distributed|application|devops)\s+architect)\b",
    re.I,
)
LOC_CANADA = re.compile(
    r"\b(canada|can|british columbia|bc|ontario|quebec|alberta)\b", re.I
)
LOC_AMERICAS = re.compile(r"\b(americas|north america|amer)\b", re.I)
LOC_REMOTE = re.compile(r"\b(remote|anywhere|distributed)\b", re.I)
LOC_US_ONLY = re.compile(
    r"(\bunited states\b|\bu\.s\.|\busa\b|\bus[- ]only\b|"
    r"remote\s*[-–—(]?\s*us\b|\bus\s+remote\b|\bus[- ]based\b)",
    re.I,
)

GROUPS = (
    (
        "streaming",
        20,
        re.compile(
            r"\b(?:kafka|event[- ]driven|change data capture|cdc|stream(?:ing|s)?|"
            r"messaging|pub/?sub|real[- ]time|restate|temporal|flink)\b",
            re.I,
        ),
    ),
    (
        "correctness",
        15,
        re.compile(
            r"\b(?:distributed|consistency|idempoten(?:t|cy)|exactly[- ]once|"
            r"at[- ]least[- ]once|reconcil(?:e|iation)|correctness|tla\+|formal|"
            r"concurren(?:t|cy)|race condition|fault[- ]toleran(?:t|ce))\b",
            re.I,
        ),
    ),
    (
        "ai",
        15,
        re.compile(
            r"\b(?:ai|llms?|agents?|agentic|evals?|evaluations?|mcp|rag|prompts?)\b",
            re.I,
        ),
    ),
    (
        "integration",
        10,
        re.compile(
            r"\b(?:apis?|sdks?|integrations?|webhooks?|oauth|schemas?|partner|"
            r"developer platform|cli)\b",
            re.I,
        ),
    ),
    (
        "observability",
        10,
        re.compile(
            r"\b(?:observability|monitoring|alerts?|alerting|on[- ]call|sre|"
            r"reliability|incidents?|telemetry|datadog|metrics)\b",
            re.I,
        ),
    ),
    (
        "domain",
        5,
        re.compile(
            r"\b(?:identity|consent|privacy|healthcare|health tech|fintech|"
            r"payments|regulated|compliance)\b",
            re.I,
        ),
    ),
)

LABELS = {
    "streaming": "streaming/event-driven",
    "correctness": "correctness/concurrency",
    "ai": "AI agents/evals",
    "integration": "APIs/SDKs",
    "observability": "observability/on-call",
    "domain": "regulated domain",
}


# -------------------- hard-skill gates --------------------
# Languages that are slow to ramp on for a JVM/TypeScript/Python/C# engineer. A hard
# requirement for one of them gates the role; "a plus" or "X or Python" does not.
# Bare "Go" must be capitalised ("go to market", "go further" are English), and
# "Go-to-market" / "Go to market" is never the language.
LANG = (
    r"(?<![\w+#.])(?P<lang>golang|(?-i:Go)|rust|c\+\+|elixir|erlang|haskell|swift|scala|ocaml)"
    r"(?![\w+#]|-to\b|\s+to[- ]market)"
)
LANG_ANON = LANG.replace("?P<lang>", "?:")
GO_HARD = re.compile(
    r"(?:\b\d+\+?\s*years?[^.]{0,70}" + LANG
    + r"|\b(?:proficien(?:t|cy)|expertise|expert|strong|deep(?:ly)?|solid|fluent|fluency|competent)\b[^.]{0,60}" + LANG_ANON
    + r"|\bmust have\b[^.]{0,40}" + LANG_ANON
    + r"|" + LANG_ANON + r"[^.]{0,40}\b(?:required|must|essential)\b"
    + r"|\b(?:built|written|stack)\b[^.]{0,40}" + LANG_ANON + r")",
    re.I,
)
GO_ALT = re.compile(
    LANG_ANON + r"\s*(?:or|/)\s*"
    r"(?:java|kotlin|python|typescript|c#|ruby|node|similar|equivalent|"
    r"demonstrated ability to learn|willingness to learn|willing to learn|"
    r"ability to learn)\b",
    re.I,
)
# "Rust preferred" after a required list is still a requirement; only a language that
# is itself described as a plus or "is preferred" is soft.
GO_SOFT = re.compile(
    r"(?:nice to have|a plus|bonus|preferably|preferred qualifications|"
    r"\b(?:is|are|would be)\s+(?:a\s+)?(?:preferred|desirable))",
    re.I,
)
LANG_NAMES = {"go": "Golang", "golang": "Golang", "c++": "C++"}


# "Expert-level PostgreSQL" is a database-specialist requirement, not a backend one.
DB_EXPERT = re.compile(
    r"\b(?:expert|deep|advanced|extensive|in-depth)\b[- ]?(?:level\b)?[^.\n]{0,40}"
    r"\b(?:postgres(?:ql)?|mysql)\b"
    r"|\b(?:postgres(?:ql)?|mysql)\b[^.\n]{0,40}\b(?:internals|performance tuning|expert|expertise)\b",
    re.I,
)


# -------------------- location phrases --------------------
# "Anywhere in Latin America" is not "anywhere"; it names a region that is not Canada.
ANYWHERE_ELSEWHERE = re.compile(
    r"\banywhere\s+(?:in|within)\s+(?:the\s+)?(?:latin america|latam|europe|emea|apac|"
    r"asia|africa|uk|united kingdom|india|australia|eu|us|u\.s\.|usa|united states)\b",
    re.I,
)


# -------------------- company aliases --------------------
# Map a normalised company key (lowercase letters and digits only) to the key of the
# board it belongs to, when your applied-folder names differ from the watchlist names,
# e.g. a folder "acme-staff" should count as "acme":
#   RESUME_ALIASES = {"acmestaff": "acme"}
RESUME_ALIASES: dict[str, str] = {}
