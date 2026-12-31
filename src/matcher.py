"""Қазақ/орыс кирилл есімдерін ақылды нормализациялау және сәйкестендіру."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

# Қазақ ерекше әріптерін және жиі кездесетін OCR қателерін теңестіру
_KZ_FOLD_MAP = str.maketrans(
    {
        "ә": "а",
        "і": "и",
        "ң": "н",
        "ғ": "г",
        "ү": "у",
        "ұ": "у",
        "қ": "к",
        "ө": "о",
        "һ": "х",
        "ё": "е",
        "й": "и",
        "ъ": "",
        "ь": "",
        "э": "е",
    }
)

# Латын-кирилл OCR аралас тануын түзету
_LATIN_LOOKALIKES = str.maketrans(
    {
        "a": "а",
        "e": "е",
        "o": "о",
        "p": "р",
        "c": "с",
        "x": "х",
        "y": "у",
        "k": "к",
        "m": "м",
        "h": "н",
        "t": "т",
        "i": "и",
    }
)


def normalize_name(name: str) -> str:
    """Есімді салыстыруға ыңғайлы қалыпқа келтіреді."""
    text = (name or "").strip().lower()
    text = text.translate(_LATIN_LOOKALIKES)
    text = text.translate(_KZ_FOLD_MAP)
    text = re.sub(r"[^а-я0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def name_tokens(name: str) -> list[str]:
    norm = normalize_name(name)
    return [tok for tok in norm.split(" ") if tok]


def similarity_score(query_name: str, candidate_name: str) -> float:
    """Екі оқушы есімінің ұқсастығын 0.0..1.0 аралығында есептейді.

    Қысқартылған жазуларды да қолдайды: мысалы "Әлібеков А." <-> "Әлібеков Айдос Серікұлы".
    """
    q_norm = normalize_name(query_name)
    c_norm = normalize_name(candidate_name)
    if not q_norm or not c_norm:
        return 0.0
    if q_norm == c_norm:
        return 1.0

    q_tokens = name_tokens(query_name)
    c_tokens = name_tokens(candidate_name)

    full_ratio = SequenceMatcher(None, q_norm, c_norm).ratio()

    # Есімдердің реті ауысып кетсе ("Айдос Әлібеков" <-> "Әлібеков Айдос")
    sorted_q = " ".join(sorted(q_tokens))
    sorted_c = " ".join(sorted(c_tokens))
    sorted_ratio = SequenceMatcher(None, sorted_q, sorted_c).ratio()

    # Токен деңгейіндегі сәйкестік (әсіресе фамилия + инициал үшін)
    token_scores: list[float] = []
    used_indices: set[int] = set()
    for qt in q_tokens:
        best_t = 0.0
        best_i = -1
        for i, ct in enumerate(c_tokens):
            if i in used_indices:
                continue
            if qt == ct:
                sc = 1.0
            elif len(qt) == 1 and ct.startswith(qt):
                # Инициал: "А." -> "Айдос"
                sc = 0.90
            elif len(ct) == 1 and qt.startswith(ct):
                sc = 0.85
            else:
                sc = SequenceMatcher(None, qt, ct).ratio()
            if sc > best_t:
                best_t = sc
                best_i = i
        if best_i >= 0 and best_t >= 0.55:
            used_indices.add(best_i)
        token_scores.append(best_t)

    avg_token = sum(token_scores) / len(token_scores) if token_scores else 0.0

    # Егер тек 1 ғана сөз (мысалы тек есім "Айдос") жазылса, дәл сәйкестікке жоғары балл
    if len(q_tokens) == 1 and len(c_tokens) >= 1:
        if any(qt == ct for qt in q_tokens for ct in c_tokens):
            return max(0.84, full_ratio, sorted_ratio)

    # Қорытынды баға
    combined = max(
        full_ratio,
        sorted_ratio,
        avg_token * 0.96 if len(q_tokens) >= 2 else avg_token * 0.88,
    )
    return min(1.0, round(combined, 4))


@dataclass
class StudentMatch:
    query_name: str
    matched_name: str | None
    matched_index: int | None
    score: float
    confident: bool
    ambiguous: bool = False
    alternatives: list[tuple[str, float]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.alternatives is None:
            self.alternatives = []


def match_student(
    query_name: str,
    roster: list[str],
    threshold: float = 0.78,
    ambiguity_margin: float = 0.05,
) -> StudentMatch:
    """Оқушыны журнал тізімінен табады, күмәнді/бірдей есімдерді ескертеді."""
    if not roster:
        return StudentMatch(query_name=query_name, matched_name=None, matched_index=None, score=0.0, confident=False)

    scored: list[tuple[int, str, float]] = []
    for idx, candidate in enumerate(roster):
        sc = similarity_score(query_name, candidate)
        scored.append((idx, candidate, sc))

    scored.sort(key=lambda item: item[2], reverse=True)
    best_idx, best_name, best_score = scored[0]

    alternatives = [(name, round(sc, 3)) for _, name, sc in scored[1:3] if sc >= 0.5]
    ambiguous = False
    if len(scored) > 1 and best_score >= threshold:
        second_score = scored[1][2]
        if (best_score - second_score) < ambiguity_margin and best_score < 0.99:
            ambiguous = True

    confident = best_score >= threshold and not ambiguous
    return StudentMatch(
        query_name=query_name,
        matched_name=best_name if best_score >= 0.45 else None,
        matched_index=best_idx if best_score >= 0.45 else None,
        score=round(best_score, 4),
        confident=confident,
        ambiguous=ambiguous,
        alternatives=alternatives,
    )
