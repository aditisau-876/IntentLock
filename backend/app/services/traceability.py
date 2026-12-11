import re
from collections import Counter

STOP = {"the","and","for","with","from","that","this","into","using","must","should","have","has","are","was","were","will","user","feature","implement","implementation"}

def tokens(text):
    return {x for x in re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", text.lower()) if x not in STOP}

def build_traceability(criteria, symbols, files):
    results = []
    file_text = {}
    for f in files:
        file_text[f["path"]] = f
    for criterion in criteria:
        ct = tokens(criterion.text)
        matches = []
        for symbol in symbols:
            st = tokens((symbol.get("name","") + " " + symbol.get("text","") + " " + symbol.get("file_path","")).replace("_"," "))
            overlap = ct & st
            if overlap:
                score = len(overlap) / max(1, len(ct))
                if score >= 0.16:
                    matches.append({**symbol,"confidence":round(min(score,0.95),2),
                                    "explanation":"Matched terms: " + ", ".join(sorted(overlap))})
        matches.sort(key=lambda x:x["confidence"], reverse=True)
        # Evidence match alone is not sufficient to claim behavior is correct.
        if not matches:
            status = "unverified"
            reason = "No relevant source-code evidence was found. This does not prove the feature is absent."
        elif len(matches) >= 2 and matches[0]["confidence"] >= 0.45:
            status = "partial"
            reason = "Relevant code evidence exists, but behavior has not been proven by an executed test."
        else:
            status = "unverified"
            reason = "Potentially relevant code was found; behavioral verification is still required."
        results.append({"criterion_id":criterion.id,"code":criterion.code,"text":criterion.text,
                        "priority":criterion.priority,"status":status,"reason":reason,
                        "evidence":matches[:8]})
    return results

def apply_test_results(results, test_summary):
    # Test outcomes are attached as evidence, but do not automatically prove every natural-language criterion.
    for item in results:
        item["test_summary"] = test_summary
        if test_summary.get("status") == "passed" and item["evidence"]:
            item["status"] = "partial"
            item["reason"] = "Relevant code was found and selected tests passed; criterion-specific coverage still needs confirmation."
        elif test_summary.get("status") == "failed":
            item["status"] = "partial" if item["evidence"] else "unverified"
            item["reason"] = "Selected tests failed. Inspect test output to determine whether this criterion is affected."
    return results
