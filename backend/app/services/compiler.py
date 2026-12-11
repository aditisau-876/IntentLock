import os, json, re
import httpx

def _heuristic_compile(description: str):
    text = description.strip().rstrip(".")
    chunks = re.split(r",|;|\band\b|\bwith\b", text, flags=re.I)
    chunks = [c.strip(" .") for c in chunks if len(c.strip(" .")) > 3]
    if len(chunks) <= 1:
        chunks = [text]
    out = []
    for i, chunk in enumerate(chunks[:12], 1):
        low = chunk.lower()
        priority = "critical" if any(w in low for w in ["secure", "password", "payment", "auth", "permission", "token"]) else "medium"
        method = "static_and_test" if any(w in low for w in ["expire", "hash", "validate", "verify", "prevent", "store", "save"]) else "static_and_test"
        out.append({
            "code": f"R{i}",
            "text": chunk[0].upper() + chunk[1:],
            "priority": priority,
            "verification_method": method
        })
    return out or [{"code":"R1","text":text,"priority":"medium","verification_method":"static_and_test"}]

async def compile_requirement(description: str):
    base = os.getenv("LLM_BASE_URL", "").rstrip("/")
    key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "")
    if base and key and model:
        prompt = (
            "Convert the developer requirement into 3-10 atomic, testable acceptance criteria. "
            "Return JSON only: {criteria:[{text:string,priority:low|medium|high|critical,"
            "verification_method:static|test|static_and_test}]}. Do not claim implementation exists. "
            "Requirement: " + description
        )
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                r = await client.post(base + "/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": model, "temperature": 0.1,
                          "messages":[{"role":"user","content":prompt}]})
                r.raise_for_status()
                content = r.json()["choices"][0]["message"]["content"]
                data = json.loads(content[content.find("{"):content.rfind("}")+1])
                items = data.get("criteria", [])
                clean = []
                for i, item in enumerate(items[:12], 1):
                    if isinstance(item.get("text"), str) and item["text"].strip():
                        clean.append({"code":f"R{i}", "text":item["text"].strip(),
                          "priority":item.get("priority","medium"),
                          "verification_method":item.get("verification_method","static_and_test")})
                if clean:
                    return clean, "llm"
        except Exception:
            pass
    return _heuristic_compile(description), "local"
