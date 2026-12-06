"""Text preprocessing shared by training and local inference."""

import re
import unicodedata

_VENDOR_PREFIX = re.compile(r"^.+? billed us for\s+|^checked .+?'s charge for\s+")
_VENDOR_SUFFIX = re.compile(r"; cleared by .+$")
_REFERENCE = re.compile(r"\b(?:voucher|invoice|receipt|ref(?:erence)?)[\s:#-]+[0-9]{4,}\b")
_GROUPING_COMMA = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_CURRENCY = str.maketrans({"₹": " inr ", "$": " usd ", "€": " eur ", "£": " gbp "})


def normalize_description(value):
    """Normalize casing and spacing while retaining product names, quantities and currency."""
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value).casefold().translate(_CURRENCY)
    value = value.replace("’", "'").strip()
    value = _VENDOR_SUFFIX.sub("", _VENDOR_PREFIX.sub("", value))
    value = _REFERENCE.sub(" ", value)
    value = _GROUPING_COMMA.sub("", value)
    return " ".join(re.findall(r"[^\W_]+(?:[./+-][^\W_]+)*", value, flags=re.UNICODE))


def predict_expense(bundle, description):
    """Return the calibrated confidence and an explicit review decision."""
    normalized = normalize_description(description)
    if not normalized:
        return {"category": "unknown", "confidence": None, "manual_review": True,
                "reason": "invalid_description"}

    vectorizer = bundle["pipeline"].named_steps["tfidf"]
    if vectorizer.transform([description]).nnz == 0:
        return {"category": "unknown", "confidence": None, "manual_review": True,
                "reason": "out_of_vocabulary"}

    classifier = bundle["calibrated"]
    probabilities = classifier.predict_proba([description])[0]
    index = int(probabilities.argmax())
    confidence = float(probabilities[index])
    threshold = bundle["confidence_threshold"]
    if threshold is None or confidence < threshold:
        return {"category": "unknown", "confidence": confidence, "manual_review": True,
                "reason": "low_confidence"}
    return {"category": str(classifier.classes_[index]), "confidence": confidence,
            "manual_review": False, "reason": None}
