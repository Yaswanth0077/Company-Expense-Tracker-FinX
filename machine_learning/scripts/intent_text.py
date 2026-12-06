"""Normalize questions and route them through the local intent classifier."""

import unicodedata

from intents import PREFIXES, SUFFIXES

_SOCIAL_PREFIXES = tuple(sorted((item.casefold() for item in PREFIXES if item), key=len, reverse=True))
_SOCIAL_SUFFIXES = tuple(sorted((item.casefold() for item in SUFFIXES if item), key=len, reverse=True))


def question_core(question):
    if not isinstance(question, str) or not question.strip() or len(question) > 2000:
        return ""
    value = " ".join(unicodedata.normalize("NFKC", question).casefold().replace("’", "'").split())
    for prefix in _SOCIAL_PREFIXES:
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    for suffix in _SOCIAL_SUFFIXES:
        if value.endswith(suffix):
            value = value[:-len(suffix)]
            break
    return value.strip()


def normalize_question(question):
    return question_core(question).strip(" .?!")


def predict_intent(bundle, question):
    core = normalize_question(question)
    if not core:
        return {"intent": None, "confidence": None, "status": "clarify"}
    pipeline = bundle["pipeline"]
    if pipeline.named_steps["tfidf"].transform([core]).nnz == 0:
        return {"intent": None, "confidence": None, "status": "clarify"}
    probabilities = pipeline.predict_proba([core])[0]
    index = int(probabilities.argmax())
    confidence = float(probabilities[index])
    intent = str(pipeline.classes_[index])
    if bundle["confidence_threshold"] is None or confidence < bundle["confidence_threshold"]:
        return {"intent": None, "confidence": confidence, "status": "clarify"}
    return {"intent": intent, "confidence": confidence,
            "status": "unsupported" if intent == "out_of_scope" else "ok"}
