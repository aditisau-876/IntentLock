"""Capability concept catalog.

A *concept* is a testable behaviour family (token expiry, password hashing,
authorization, ...). The compiler uses concepts to turn a natural-language
requirement into atomic criteria; the traceability engine uses the very same
definitions to look for concrete implementation and test evidence.

Both directions share one catalog on purpose: a criterion and the evidence
that can verify it must agree on what the behaviour actually is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from .textutil import STOPWORDS, tokenize


@lru_cache(maxsize=None)
def compile_pattern(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


@dataclass(frozen=True)
class LogicPattern:
    pattern: str
    label: str
    evidence_type: str = "operation"
    weight: float = 0.75


@dataclass(frozen=True)
class Concept:
    key: str
    label: str
    triggers: tuple[str, ...]
    canonical: str
    priority: str = "medium"
    method: str = "static_and_test"
    symbol_hints: tuple[str, ...] = ()
    file_hints: tuple[str, ...] = ()
    logic: tuple[LogicPattern, ...] = ()
    negative: tuple[LogicPattern, ...] = ()
    test_hints: tuple[str, ...] = ()
    domain_hints: tuple[str, ...] = ()
    synonyms: tuple[str, ...] = ()
    security_sensitive: bool = False

    def trigger_matches(self, text: str) -> list[tuple[str, int]]:
        hits: list[tuple[str, int]] = []
        for pattern in self.triggers:
            for match in compile_pattern(pattern).finditer(text):
                hits.append((match.group(0), match.start()))
        return hits

    def all_tokens(self) -> set[str]:
        tokens = tokenize(self.label) | tokenize(self.key.replace("_", " "))
        for word in self.synonyms:
            tokens |= tokenize(word)
        return {t for t in tokens if t not in STOPWORDS}


CONCEPTS: tuple[Concept, ...] = (
    Concept(
        key="token_generation",
        label="token generation",
        triggers=(
            r"\b(?:generat|issu|creat|produc)\w*\b[^,.;]{0,40}\b(?:token|code|link|secret|otp|nonce)\b",
            r"\b(?:token|otp|nonce)\b[^,.;]{0,30}\b(?:generat|issu|creat|produc)\w*",
        ),
        canonical="The system generates a {resource} token for an eligible account.",
        priority="high",
        method="static_and_test",
        symbol_hints=(r"token", r"generat", r"issu", r"reset", r"nonce", r"otp"),
        file_hints=(r"token", r"reset", r"auth"),
        logic=(
            LogicPattern(
                r"\b(?:secrets\.token_\w+|token_urlsafe|token_hex|uuid4|uuid\.uuid4|nanoid|"
                r"crypto\.randomUUID|randomUUID|urandom|random\.\w+|randomBytes)\b",
                "generates an unpredictable token value",
                "call",
                0.9,
            ),
            LogicPattern(
                r"\b(?:jwt\.encode|encode\(|sign\(|itsdangerous|make_token)\b",
                "creates a signed token",
                "call",
                0.8,
            ),
            LogicPattern(
                r"\b(?:TOKENS\[|tokens\[|\.save\(|db\.add|\.create\(|redis|\.set\(|insert)",
                "persists the issued token",
                "operation",
                0.7,
            ),
        ),
        test_hints=(r"test_.*(generat|issu|creat)\w*.*token", r"test_.*token.*(generat|issu|creat|request)"),
        domain_hints=(r"reset", r"password", r"token", r"recover", r"forgot"),
        synonyms=("issue token", "create token", "generate token", "request token"),
        security_sensitive=True,
    ),
    Concept(
        key="email_verification",
        label="email ownership verification",
        triggers=(
            r"\bemail\b[^,.;]{0,40}\b(?:verif|ownership|confirm|validat|match|belong)\w*",
            r"\b(?:verif|confirm|validat)\w*\b[^,.;]{0,40}\b(?:email|ownership|address)\b",
            r"\bproof of ownership\b",
        ),
        canonical="The system verifies email ownership before permitting the {resource}.",
        priority="critical",
        method="static_and_test",
        symbol_hints=(r"email", r"verif", r"confirm", r"ownership", r"valid"),
        file_hints=(r"email", r"verif", r"auth", r"reset"),
        logic=(
            LogicPattern(
                r"(?:==|!=)\s*\w*email\b|\bemail\w*\s*(?:==|!=)\s*\w+",
                "compares the supplied email with the email bound to the request",
                "condition",
                0.9,
            ),
            LogicPattern(
                r"(?:record|entry|row|token_data|payload)\s*\[\s*[\"']email[\"']|\.email\b",
                "reads the email bound to the token record",
                "operation",
                0.8,
            ),
            LogicPattern(
                r"\b(?:send_email|send_mail|smtp|mailer|EmailMessage|sendgrid|ses\.send)\b",
                "sends the verification message to the account email",
                "call",
                0.7,
            ),
        ),
        negative=(
            LogicPattern(
                r"if\s+True\s*:|#\s*(?:todo|fixme).*email",
                "contains an unimplemented verification placeholder",
                "negative",
                0.6,
            ),
        ),
        test_hints=(r"test_.*email", r"test_.*(ownership|verif|confirm)"),
        domain_hints=(r"email", r"reset", r"verif", r"token", r"account"),
        synonyms=("email verification", "verify email", "email ownership"),
        security_sensitive=True,
    ),
    Concept(
        key="token_expiry",
        label="token expiration",
        triggers=(
            r"\bexpir\w*",
            r"\bttl\b",
            r"\bvalidity\b",
            r"\bvalid for\b",
            r"\blifetime\b",
            r"\bmax(?:imum)? age\b",
            r"\bstale\b",
            r"\btime[\s-]?limited\b",
        ),
        canonical="The {resource} token expires after its configured validity period.",
        priority="high",
        method="static_and_test",
        symbol_hints=(r"expir", r"ttl", r"valid", r"deadline", r"timeout", r"token"),
        file_hints=(r"token", r"reset", r"auth"),
        logic=(
            LogicPattern(
                r"\b(?:expires?_at|expiry|expire_at|expires|valid_until|deadline|ttl|exp)\b",
                "stores an expiry timestamp for the token",
                "operation",
                0.85,
            ),
            LogicPattern(
                r"\btimedelta\b|\badd\(\s*(?:minutes|hours|seconds|days)\b|\bsetMinutes\b|\bsetHours\b",
                "computes the validity window",
                "operation",
                0.8,
            ),
            LogicPattern(
                r"\bdatetime\.now\b|\bdatetime\.utcnow\b|\butcnow\b|\btime\.time\b|\bDate\.now\b|\bnew Date\b",
                "compares the token timestamp against the current time",
                "condition",
                0.75,
            ),
            LogicPattern(
                r"\bis_expired\b|\bhas_expired\b|\bexpired\b|>\s*\w*expir\w*|\bexpir\w*\s*<",
                "rejects tokens past their expiry",
                "condition",
                0.85,
            ),
        ),
        test_hints=(r"test_.*(expir|ttl|validity|stale|timeout)", r"test_.*token.*(expir|old|stale)"),
        domain_hints=(r"expir", r"token", r"reset", r"ttl"),
        synonyms=("expiring token", "token expiry", "expires", "ttl"),
    ),
    Concept(
        key="token_single_use",
        label="single-use token",
        triggers=(
            r"\bone[\s-]?time\b",
            r"\bsingle[\s-]?use\b",
            r"\b(?:cannot|can't|can not|not|never|no)\b[^,.;]{0,25}\breus\w*",
            r"\breus\w*",
            r"\bused? once\b",
            r"\bconsum\w*",
            r"\binvalidat\w*",
            r"\brevok\w*",
            r"\bburn\w*",
        ),
        canonical="A successfully used {resource} token cannot be reused.",
        priority="high",
        method="static_and_test",
        symbol_hints=(r"consume", r"invalidat", r"revoke", r"used", r"single", r"token", r"reset"),
        file_hints=(r"token", r"reset", r"auth"),
        logic=(
            LogicPattern(
                r"\.pop\(\s*\w+|\.pop\(\s*[\"']",
                "removes the token from the store after use",
                "operation",
                0.9,
            ),
            LogicPattern(r"\bdel\s+\w+\[", "deletes the token after use", "operation", 0.9),
            LogicPattern(
                r"\bused\s*=\s*True\b|\bconsumed\s*=\s*True\b|\bmark_used\b|\bused_at\b|\bconsumed_at\b|\bis_used\b",
                "marks the token as used",
                "operation",
                0.9,
            ),
            LogicPattern(
                r"\binvalidat\w*|\brevok\w*|\bdelete\(\s*\w*token|\bremove\(\s*\w*token|\bdelete_one\(",
                "invalidates the token after use",
                "operation",
                0.8,
            ),
            LogicPattern(
                r"if\s+\w*used\w*\s*:|if\s+\w*consumed\w*\s*:|already\s+used",
                "rejects a token that was already used",
                "condition",
                0.9,
            ),
        ),
        test_hints=(
            r"test_.*(reuse|reused|single[_-]?use|one[_-]?time|consum|second[_-]?use)",
            r"test_.*cannot.*(use|replay|reset)",
        ),
        domain_hints=(r"reset", r"password", r"token", r"recover"),
        synonyms=("one-time use", "single use", "cannot be reused", "consume token"),
    ),
    Concept(
        key="password_hashing",
        label="password hashing",
        triggers=(
            r"\bhash\w*",
            r"\bbcrypt\b",
            r"\bargon2\w*",
            r"\bscrypt\b",
            r"\bpbkdf2\b",
            r"\bsalt\w*",
            r"\bdigest\b",
            r"\bpassword\b[^,.;]{0,25}\b(?:storage|stored|storage|encrypt)\w*",
            r"\b(?:storage|store|stored)\b[^,.;]{0,25}\bpassword\b",
        ),
        canonical="Passwords are stored using a salted password-hashing algorithm.",
        priority="critical",
        method="static_and_test",
        symbol_hints=(r"hash", r"password", r"passwd", r"credential", r"salt"),
        file_hints=(r"auth", r"password", r"security", r"user", r"reset"),
        logic=(
            LogicPattern(
                r"\b(?:pbkdf2_hmac|bcrypt|argon2\w*|scrypt|make_password|hashpw|gensalt|"
                r"werkzeug\.security|passlib)\b",
                "uses a dedicated password-hashing algorithm",
                "call",
                0.95,
            ),
            LogicPattern(
                r"\bhashlib\.\w+|\bcreateHash\(|\bcrypto\.\w+\(",
                "applies a cryptographic digest to the password",
                "call",
                0.7,
            ),
            LogicPattern(
                r"\bsalt\b|\burandom\b|\btoken_bytes\b|\bgenSalt\b",
                "uses a per-password salt",
                "operation",
                0.8,
            ),
        ),
        negative=(
            LogicPattern(
                r"\bhashlib\.(?:md5|sha1)\b|\bcreateHash\(\s*[\"'](?:md5|sha1)",
                "uses MD5/SHA-1, which are not suitable password hashes",
                "negative",
                0.8,
            ),
            LogicPattern(
                r"\bhashlib\.sha256\b|\bcreateHash\(\s*[\"']sha256",
                "uses a bare SHA-256 digest instead of a password-hashing function",
                "negative",
                0.6,
            ),
            LogicPattern(
                r"\bpassword\s*==\s*\w+|\w+\s*==\s*password\b|\bpassword\s*=\s*[\"'][^\"']+[\"']",
                "compares or stores passwords in plain text",
                "negative",
                0.9,
            ),
        ),

        test_hints=(r"test_.*(hash|salt|plain)", r"test_.*password.*(hash|salt|plain|stor)"),
        domain_hints=(r"password", r"hash", r"user", r"reset", r"auth"),
        synonyms=("hashed password", "password hashing", "bcrypt", "argon2", "salted hash"),
        security_sensitive=True,
    ),
    Concept(
        key="invalid_token_handling",
        label="invalid token handling",
        triggers=(
            r"\binvalid\b",
            r"\bunknown\b",
            r"\bmalformed\b",
            r"\bexpired\b[^,.;]{0,25}\btoken\b",
            r"\breject\w*",
            r"\berror handling\b",
            r"\bgraceful\w*",
            r"\b(?:does not|doesn't|must not)\b[^,.;]{0,25}\b(?:change|reset|leak)\w*",
        ),
        canonical="The system rejects invalid or unknown {resource} tokens without changing account state.",
        priority="high",
        method="static_and_test",
        symbol_hints=(r"valid", r"error", r"raise", r"reject", r"guard", r"handle", r"token"),
        file_hints=(r"reset", r"token", r"auth", r"error"),
        logic=(
            LogicPattern(
                r"\braise\s+\w*(?:Error|Exception)\b",
                "raises an explicit error for an invalid token",
                "exception",
                0.85,
            ),
            LogicPattern(
                r"\bHTTPException\b|\babort\(|\bstatus_code\s*=\s*4\d\d|\bres\.status\(4\d\d\)",
                "returns a client error for an invalid token",
                "operation",
                0.8,
            ),
            LogicPattern(
                r"\.get\(\s*\w+\s*\)|\bis\s+None\b|\bif\s+not\s+\w+|\breturn\s+(?:None|False)\b|\b\|\|\s*!",
                "guards against a missing or unknown token record",
                "condition",
                0.75,
            ),
        ),
        test_hints=(r"test_.*(invalid|unknown|missing|malformed|bad)", r"test_.*error"),
        domain_hints=(r"token", r"reset", r"valid", r"error"),
        synonyms=("invalid token", "unknown token", "reject invalid", "error handling"),
    ),
    Concept(
        key="rate_limiting",
        label="rate limiting",
        triggers=(
            r"\brate[\s-]?limit\w*",
            r"\bthrottl\w*",
            r"\bbrute[\s-]?force\b",
            r"\btoo many\b",
            r"\battempts?\b",
            r"\blockout\b",
            r"\bcooldown\b",
        ),
        canonical="The system limits repeated {resource} attempts to prevent abuse.",
        priority="high",
        method="static_and_test",
        symbol_hints=(r"rate", r"limit", r"throttle", r"attempt", r"lockout"),
        file_hints=(r"rate", r"limit", r"auth", r"security"),
        logic=(
            LogicPattern(
                r"\brate[_ ]?limit\w*|\bthrottl\w*|\btoo many\b|\b429\b",
                "enforces a request rate limit",
                "operation",
                0.9,
            ),
            LogicPattern(
                r"\battempts?\b|\blockout\b|\bcooldown\b|\bmax_attempts\b|\bretry_after\b",
                "counts attempts and blocks abusive clients",
                "condition",
                0.8,
            ),
        ),
        test_hints=(r"test_.*(rate|limit|throttle|lockout|attempt)",),
        domain_hints=(r"limit", r"attempt", r"throttle", r"rate"),
        synonyms=("rate limit", "throttle", "brute force protection"),
    ),
    Concept(
        key="password_policy",
        label="password policy",
        triggers=(
            r"\bpassword\s+(?:policy|strength|complexity|requirements)\b",
            r"\bminimum\s+(?:password\s+)?length\b",
            r"\bstrong\s+password\b",
            r"\bpassword\s+validation\b",
        ),
        canonical="The system enforces the configured password strength policy before accepting a new password.",
        priority="high",
        method="static_and_test",
        symbol_hints=(r"policy", r"strength", r"validate", r"password"),
        file_hints=(r"password", r"valid", r"policy"),
        logic=(
            LogicPattern(
                r"\blen\(\s*\w*password\w*\s*\)|\bmin_?length\b|\bminimum_length\b",
                "enforces a minimum password length",
                "condition",
                0.85,
            ),
            LogicPattern(
                r"\b(?:regex|re\.match|re\.search|test\()\b|\bstrength\b|\bcomplexity\b",
                "checks password composition rules",
                "condition",
                0.75,
            ),
        ),
        test_hints=(r"test_.*(weak|strong|policy|strength|length)",),
        domain_hints=(r"password", r"policy", r"strength"),
        synonyms=("password strength", "password policy", "complexity"),
    ),
    Concept(
        key="notification",
        label="notification delivery",
        triggers=(
            r"\bnotif\w*",
            r"\b(?:send|sends|sent)\b[^,.;]{0,25}\b(?:email|mail|message|sms|link)\b",
            r"\bemail\b[^,.;]{0,25}\b(?:sent|deliver\w*|containing|with a link)\b",
            r"\binform\w*",
        ),
        canonical="The system notifies the account owner when a {resource} event occurs.",
        priority="medium",
        method="static_and_test",
        symbol_hints=(r"notif", r"email", r"mail", r"message", r"send"),
        file_hints=(r"email", r"notif", r"mail", r"service"),
        logic=(
            LogicPattern(
                r"\b(?:send_email|send_mail|smtp|mailer|EmailMessage|sendgrid|ses\.send|notify|"
                r"send_notification|push)\b",
                "sends a notification to the account owner",
                "call",
                0.85,
            ),
            LogicPattern(
                r"\b(?:subject|body|template|message)\s*=",
                "builds the notification content",
                "operation",
                0.6,
            ),
        ),
        test_hints=(r"test_.*(notif|email|mail|send)",),
        domain_hints=(r"email", r"notif", r"mail", r"message"),
        synonyms=("email notification", "notify user", "send email"),
    ),
    Concept(
        key="audit_logging",
        label="audit logging",
        triggers=(
            r"\baudit\w*",
            r"\blogg?\w*",
            r"\btrack\w*",
            r"\brecord\w*\b[^,.;]{0,25}\b(?:event|attempt|action)\b",
        ),
        canonical="The system records {resource} events for auditing.",
        priority="medium",
        method="static",
        symbol_hints=(r"log", r"audit", r"track", r"event"),
        file_hints=(r"log", r"audit", r"event"),
        logic=(
            LogicPattern(
                r"\blogger\.\w+|\blogging\.\w+|\baudit\w*\(|\blog_event\(|\bconsole\.log\(",
                "writes an audit or log entry",
                "call",
                0.85,
            ),
            LogicPattern(
                r"\b(?:event|action|attempt)\s*[:=]",
                "records structured event details",
                "operation",
                0.6,
            ),
        ),
        test_hints=(r"test_.*(log|audit|event)",),
        domain_hints=(r"log", r"audit", r"event"),
        synonyms=("audit log", "logging", "event tracking"),
    ),
    Concept(
        key="persistence",
        label="persistence",
        triggers=(
            r"\b(?:store|stored|save|saved|persist\w*|database|db)\b",
            r"\brecord\w*\b[^,.;]{0,20}\b(?:in|to)\b[^,.;]{0,20}\b(?:database|storage)\b",
        ),
        canonical="The system persists {resource} data so it survives a process restart.",
        priority="medium",
        method="static_and_test",
        symbol_hints=(r"save", r"store", r"persist", r"repo", r"db", r"repository", r"model"),
        file_hints=(r"model", r"repo", r"db", r"store", r"service"),
        logic=(
            LogicPattern(
                r"\bdb\.(?:add|commit|execute)|\bsession\.(?:add|commit|query)|\b\.save\(|"
                r"\bINSERT\b|\bUPDATE\b|\bprisma\.\w+|\bModel\.objects\b",
                "writes the record to persistent storage",
                "operation",
                0.85,
            ),
            LogicPattern(
                r"\b(?:commit|flush|transaction)\b",
                "commits the transaction",
                "operation",
                0.7,
            ),
        ),
        test_hints=(r"test_.*(save|store|persist|database|repository)",),
        domain_hints=(r"save", r"store", r"db", r"model", r"repository"),
        synonyms=("persist data", "save to database", "store record"),
    ),
    Concept(
        key="validation",
        label="input validation",
        triggers=(
            r"\bvalidat\w*",
            r"\bsaniti[sz]\w*",
            r"\binput\s+(?:validation|checking)\b",
            r"\bensure\b",
            r"\bcheck\w*\b[^,.;]{0,20}\b(?:input|field|format|email)\b",
        ),
        canonical="The system validates {resource} input before processing it.",
        priority="high",
        method="static_and_test",
        symbol_hints=(r"valid", r"schema", r"check", r"parse", r"guard"),
        file_hints=(r"schema", r"valid", r"route", r"api", r"controller"),
        logic=(
            LogicPattern(
                r"\bisinstance\(|\btypeof\s+\w+\s*[!=]==|if\s+not\s+\w+|\bif\s+!\w+|raise\s+ValueError|"
                r"\bHTTPException\b|\bValidationError\b|\bzod\b|\byup\b|\bjoi\b",
                "rejects invalid input before processing",
                "condition",
                0.8,
            ),
            LogicPattern(
                r"\b(?:min_length|max_length|pattern|regex|required|min\(|max\()\b",
                "applies field-level constraints",
                "condition",
                0.7,
            ),
        ),
        test_hints=(r"test_.*(valid|invalid|required|reject)",),
        domain_hints=(r"valid", r"schema", r"input", r"route"),
        synonyms=("validate input", "input validation", "sanitize input"),
    ),
    Concept(
        key="authorization",
        label="authorization",
        triggers=(
            r"\bpermission\w*",
            r"\brole[s]?\b",
            r"\bauthoriz\w*",
            r"\baccess control\b",
            r"\badmin\w*",
            r"\bonly the owner\b",
            r"\bforbidden\b",
        ),
        canonical="The system authorizes {resource} operations against the caller's permissions.",
        priority="critical",
        method="static_and_test",
        symbol_hints=(r"auth", r"permission", r"role", r"admin", r"owner", r"guard"),
        file_hints=(r"auth", r"permission", r"middleware", r"guard"),
        logic=(
            LogicPattern(
                r"\b(?:permission|role|is_admin|is_owner|current_user|require_auth|authorize|"
                r"has_role|check_permission|Depends\()\b",
                "checks the caller's permissions",
                "condition",
                0.85,
            ),
            LogicPattern(
                r"\b403\b|\bForbidden\b|\bAccessDenied\b|\bUnauthorized\b",
                "denies unauthorized access",
                "exception",
                0.8,
            ),
        ),
        test_hints=(r"test_.*(permission|role|forbidden|unauthor|admin)",),
        domain_hints=(r"auth", r"permission", r"role", r"user"),
        synonyms=("authorization", "permission check", "role based access"),
        security_sensitive=True,
    ),
    Concept(
        key="authentication",
        label="authentication",
        triggers=(
            r"\blogin\b",
            r"\blog[\s-]in\b",
            r"\bsign[\s-]in\b",
            r"\bauthenticat\w*",
            r"\bcredential\w*",
            r"\bsession\b",
        ),
        canonical="The system authenticates the caller before granting a {resource} session.",
        priority="critical",
        method="static_and_test",
        symbol_hints=(r"auth", r"login", r"session", r"credential", r"token"),
        file_hints=(r"auth", r"login", r"session"),
        logic=(
            LogicPattern(
                r"\b(?:authenticate|verify_password|login|signin|check_password|jwt\.decode|"
                r"create_session)\b",
                "verifies credentials and issues a session",
                "call",
                0.85,
            ),
            LogicPattern(
                r"\b(?:session|jwt|bearer|token)\b",
                "issues or checks a session token",
                "operation",
                0.7,
            ),
        ),
        test_hints=(r"test_.*(login|auth|session|credential)",),
        domain_hints=(r"auth", r"login", r"session", r"user"),
        synonyms=("login", "authentication", "session"),
        security_sensitive=True,
    ),
    Concept(
        key="api_endpoint",
        label="API endpoint",
        triggers=(
            r"\bendpoint\w*",
            r"\bapi\b",
            r"\broute\w*",
            r"\brest\w*",
            r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/",
            r"\bhttp\s+(?:request|response)\b",
        ),
        canonical="The system exposes an API endpoint for the {resource} flow.",
        priority="medium",
        method="static",
        symbol_hints=(r"route", r"router", r"app", r"api", r"endpoint", r"controller", r"handler"),
        file_hints=(r"route", r"api", r"controller", r"main", r"app", r"handler"),
        logic=(
            LogicPattern(
                r"@\w+\.(?:get|post|put|patch|delete)\(|\b(?:router|app)\.(?:get|post|put|patch|delete)\(",
                "registers an HTTP route",
                "route",
                0.9,
            ),
            LogicPattern(
                r"\b(?:Request|Response|JSONResponse|HttpResponse|status_code)\b",
                "handles the HTTP request and response",
                "operation",
                0.6,
            ),
        ),
        test_hints=(r"test_.*(api|route|endpoint|client)", r"test_.*(get|post|put|delete)"),
        domain_hints=(r"route", r"api", r"controller", r"handler"),
        synonyms=("api endpoint", "route", "rest endpoint"),
    ),
    Concept(
        key="encryption",
        label="encryption",
        triggers=(
            r"\bencrypt\w*",
            r"\bdecrypt\w*",
            r"\bcipher\w*",
            r"\btls\b",
            r"\bhttps\b",
            r"\bat[\s-]rest\b",
        ),
        canonical="The system encrypts {resource} data at rest and in transit.",
        priority="critical",
        method="static_and_test",
        symbol_hints=(r"encrypt", r"decrypt", r"cipher", r"crypto", r"aes", r"fernet"),
        file_hints=(r"crypto", r"encrypt", r"security"),
        logic=(
            LogicPattern(
                r"\b(?:fernet|aes|cipher|encrypt|decrypt|gpg|kms|createCipheriv)\b",
                "encrypts or decrypts the data",
                "call",
                0.85,
            ),
            LogicPattern(r"\bhttps\b|\btls\b|\bssl\b", "enforces transport encryption", "operation", 0.5),
        ),
        test_hints=(r"test_.*(encrypt|decrypt|cipher)",),
        domain_hints=(r"encrypt", r"crypto", r"cipher"),
        synonyms=("encryption", "encrypt data"),
        security_sensitive=True,
    ),
    Concept(
        key="idempotency",
        label="idempotency",
        triggers=(
            r"\bidempoten\w*",
            r"\bduplicate\w*",
            r"\btwice\b",
            r"\balready\b[^,.;]{0,25}\b(?:exists|created|processed)\b",
        ),
        canonical="The system treats repeated {resource} requests idempotently.",
        priority="medium",
        method="static_and_test",
        symbol_hints=(r"idempot", r"unique", r"duplicate", r"exists"),
        file_hints=(r"service", r"handler", r"store"),
        logic=(
            LogicPattern(
                r"\b(?:idempoten\w*|already_exists|duplicate|unique|exists\(|get_or_create|upsert)\b",
                "detects or prevents duplicate processing",
                "condition",
                0.85,
            ),
        ),
        test_hints=(r"test_.*(idempoten|duplicate|twice)",),
        domain_hints=(r"idempot", r"duplicate", r"unique"),
        synonyms=("idempotent", "duplicate request"),
    ),
    Concept(
        key="pagination",
        label="pagination",
        triggers=(
            r"\bpaginat\w*",
            r"\bpage\s+size\b",
            r"\blimit\s+and\s+offset\b",
            r"\bcursor\b",
        ),
        canonical="The system paginates {resource} results.",
        priority="low",
        method="static_and_test",
        symbol_hints=(r"page", r"paginat", r"limit", r"offset", r"cursor"),
        file_hints=(r"route", r"api", r"repository", r"service"),
        logic=(
            LogicPattern(
                r"\b(?:limit|offset|page|page_size|per_page|cursor)\b",
                "applies pagination parameters",
                "operation",
                0.8,
            ),
            LogicPattern(r"\[\s*offset\s*:\s*offset\s*\+\s*limit\s*\]|\.slice\(", "slices the result set", "operation", 0.7),
        ),
        test_hints=(r"test_.*(paginat|page|limit|offset)",),
        domain_hints=(r"page", r"limit", r"offset"),
        synonyms=("pagination", "page through results"),
    ),
    Concept(
        key="error_handling",
        label="error handling",
        triggers=(
            r"\berror\s+handling\b",
            r"\bgraceful\w*",
            r"\bexception\w*",
            r"\bretry\w*",
            r"\bfallback\b",
            r"\brobust\w*",
        ),
        canonical="The system handles {resource} failures gracefully and reports a clear error.",
        priority="medium",
        method="static_and_test",
        symbol_hints=(r"error", r"exception", r"handler", r"retry", r"fallback"),
        file_hints=(r"error", r"exception", r"middleware", r"handler"),
        logic=(
            LogicPattern(
                r"\btry\s*:|\bexcept\b|\bcatch\s*\(|\bfinally\b",
                "handles exceptions around the risky operation",
                "exception",
                0.85,
            ),
            LogicPattern(
                r"\bretry\w*|\bbackoff\b|\bfallback\b|\bHTTPException\b|\braise\s+\w*(?:Error|Exception)",
                "raises or recovers from failures explicitly",
                "exception",
                0.75,
            ),
        ),
        test_hints=(r"test_.*(error|exception|fail|retry)",),
        domain_hints=(r"error", r"exception", r"handler"),
        synonyms=("error handling", "graceful failure", "retry"),
    ),
    Concept(
        key="concurrency",
        label="concurrency safety",
        triggers=(
            r"\bconcurren\w*",
            r"\brace\s+condition\b",
            r"\batomic\w*",
            r"\block\w*\b[^,.;]{0,20}\b(?:record|row|resource)\b",
            r"\bthread[\s-]?safe\b",
        ),
        canonical="The system applies {resource} updates atomically under concurrency.",
        priority="high",
        method="static_and_test",
        symbol_hints=(r"lock", r"mutex", r"atomic", r"transaction", r"concurren"),
        file_hints=(r"service", r"repo", r"store"),
        logic=(
            LogicPattern(
                r"\b(?:Lock\(|with_lock|mutex|atomic|select_for_update|transaction\.atomic|BEGIN)\b",
                "protects the update with a lock or transaction",
                "operation",
                0.85,
            ),
        ),
        test_hints=(r"test_.*(concurren|race|parallel|thread)",),
        domain_hints=(r"lock", r"atomic", r"transaction"),
        synonyms=("race condition", "atomic update", "thread safe"),
    ),
    Concept(
        key="ui",
        label="user interface",
        triggers=(
            r"\bui\b",
            r"\binterface\b",
            r"\bpage\b",
            r"\bbutton\b",
            r"\bform\b",
            r"\bdisplay\w*",
            r"\bdashboard\b",
            r"\bscreen\b",
        ),
        canonical="The user interface exposes the {resource} flow to the user.",
        priority="low",
        method="static",
        symbol_hints=(r"component", r"page", r"view", r"screen", r"form", r"modal"),
        file_hints=(r"component", r"page", r"view", r"ui"),
        logic=(
            LogicPattern(
                r"\b(?:return\s*\(|className|useState|onClick|<(?:div|form|button|input))\b",
                "renders the interactive interface",
                "operation",
                0.8,
            ),
        ),
        test_hints=(r"test_.*(render|component|page|ui)",),
        domain_hints=(r"component", r"page", r"view"),
        synonyms=("user interface", "frontend page", "screen"),
    ),
    Concept(
        key="documentation",
        label="documentation",
        triggers=(r"\bdocumentation\b", r"\breadme\b", r"\bdocs\b", r"\bguide\b"),
        canonical="The {resource} behaviour is documented.",
        priority="low",
        method="static",
        symbol_hints=(r"readme", r"doc", r"guide"),
        file_hints=(r"readme", r"docs", r"guide"),
        logic=(
            LogicPattern(r"\"\"\"|'''|/\*\*|^#\s", "documents the behaviour", "documentation", 0.7),
        ),
        test_hints=(),
        domain_hints=(r"readme", r"doc", r"guide"),
        synonyms=("documentation", "readme"),
    ),
)

CONCEPT_BY_KEY: dict[str, Concept] = {concept.key: concept for concept in CONCEPTS}

DOMAIN_NOUNS: tuple[tuple[str, str], ...] = (
    ("password reset", r"\bpassword[\s-]?reset\b|\breset\b[^,.;]{0,20}\bpassword\b|\bforgot\w*\b[^,.;]{0,15}\bpassword\b"),
    ("account registration", r"\b(?:user\s+)?(?:registration|sign[\s-]?up|register)\b"),
    ("login", r"\b(?:login|log[\s-]?in|sign[\s-]?in)\b"),
    ("authentication", r"\bauthentication\b"),
    ("checkout", r"\bcheckout\b"),
    ("payment", r"\bpayments?\b"),
    ("file upload", r"\bfile\s+uploads?\b|\buploads?\b"),
    ("search", r"\bsearch\b"),
    ("order management", r"\borders?\b"),
    ("shopping cart", r"\b(?:shopping\s+)?cart\b"),
    ("user profile", r"\bprofile\b"),
    ("notification", r"\bnotifications?\b"),
    ("task list", r"\b(?:todo|task)\s*(?:list|app)?\b"),
    ("chat", r"\bchat\b"),
    ("dashboard", r"\bdashboard\b"),
    ("inventory", r"\binventory\b"),
    ("booking", r"\bbooking\b|\breservation\b"),
)

_VERB_LEAD = re.compile(
    r"\b(?:implement|add|build|create|support|provide|introduce|develop|enable)\b\s+",
    re.IGNORECASE,
)
_RESOURCE_STOP = STOPWORDS | {
    "secure", "securely", "simple", "basic", "full", "complete", "robust", "proper",
    "new", "feature", "functionality", "flow", "mechanism", "endpoint",
}


def detect_resource(text: str) -> str:
    """Derive the noun phrase the requirement is about (used in criterion text)."""
    lowered = (text or "").lower()
    for label, pattern in DOMAIN_NOUNS:
        if compile_pattern(pattern).search(lowered):
            return label
    match = _VERB_LEAD.search(text or "")
    if match:
        remainder = (text or "")[match.end():]
        words = re.findall(r"[A-Za-z][A-Za-z0-9-]*", remainder)
        picked: list[str] = []
        for word in words:
            if word.lower() in _RESOURCE_STOP:
                if picked:
                    break
                continue
            picked.append(word.lower())
            if len(picked) == 2:
                break
        if picked:
            return " ".join(picked)
    return "feature"


@dataclass
class ConceptMatch:
    concept: Concept
    matched_text: str
    position: int
    specificity: int = 0
    source: str = "text"


def detect_concepts(text: str) -> list[ConceptMatch]:
    """Find concepts in a clause, most specific trigger first, one per concept."""
    if not text:
        return []
    found: list[ConceptMatch] = []
    for concept in CONCEPTS:
        hits = concept.trigger_matches(text)
        if not hits:
            continue
        matched_text, position = max(hits, key=lambda hit: (len(hit[0]), -hit[1]))
        found.append(
            ConceptMatch(
                concept=concept,
                matched_text=matched_text.strip(),
                position=position,
                specificity=len(matched_text.strip()),
            )
        )
    found.sort(key=lambda item: (-item.specificity, item.position))
    return found


def concepts_for_text(text: str, stored_keys: list[str] | None = None) -> list[Concept]:
    """Concepts that apply to a criterion, combining detection and stored keys."""
    by_key: dict[str, Concept] = {}
    for match in detect_concepts(text):
        by_key.setdefault(match.concept.key, match.concept)
    for key in stored_keys or []:
        concept = CONCEPT_BY_KEY.get(key)
        if concept:
            by_key.setdefault(key, concept)
    return list(by_key.values())


def concept_tokens(concepts: list[Concept]) -> set[str]:
    tokens: set[str] = set()
    for concept in concepts:
        tokens |= concept.all_tokens()
    return tokens


@dataclass
class DomainPresence:
    present: bool
    matched_hints: list[str] = field(default_factory=list)
    matching_symbols: list[str] = field(default_factory=list)


def domain_presence(
    concepts: list[Concept], symbol_names: list[str], file_paths: list[str]
) -> DomainPresence:
    """Does the repository contain the *feature area* this criterion talks about?

    This is what separates "the reset module exists but never invalidates the
    token" (missing) from "nothing related was found" (unverified).
    """
    hints: list[str] = []
    for concept in concepts:
        hints.extend(concept.domain_hints)
    if not hints:
        return DomainPresence(present=False)

    matched: list[str] = []
    symbols: list[str] = []
    corpus = [name.lower() for name in symbol_names] + [path.lower() for path in file_paths]
    for hint in dict.fromkeys(hints):
        regex = compile_pattern(hint)
        hit = next((entry for entry in corpus if regex.search(entry)), None)
        if hit is None:
            continue
        matched.append(hint)
        for name in symbol_names:
            if regex.search(name.lower()) and name not in symbols:
                symbols.append(name)

    threshold = 1 if len(symbol_names) < 8 else 2
    return DomainPresence(present=len(matched) >= threshold, matched_hints=matched, matching_symbols=symbols[:10])
