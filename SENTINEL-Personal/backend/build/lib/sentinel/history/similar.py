from dataclasses import dataclass, field
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from sentinel.correlate.engine import Problem


@dataclass
class HistoryIncident:
    number: str
    root_component: str
    layer: str
    symptom_text: str
    fix: str
    duration_min: int
    alert_rules: list[str] = field(default_factory=list)


@dataclass
class Match:
    incident: HistoryIncident
    score: float
    why: str


def similar(
    problem: Problem,
    history: list[HistoryIncident],
    k: int = 3,
    symptoms: str = "",
    rules: list[str] | None = None,
) -> list[Match]:
    """Find top-k similar past incidents with score >= 0.3."""
    if not history:
        return []

    prob_app = problem.root.split("/", 1)[0]
    prob_rules = set(rules if rules is not None else problem.alerts)
    prob_text = symptoms or f"{problem.root} {problem.layer}"

    docs = [prob_text] + [h.symptom_text for h in history]
    try:
        mat = TfidfVectorizer().fit_transform(docs)
        sims = cosine_similarity(mat[0:1], mat[1:]).flatten()
    except ValueError:
        sims = [0.0] * len(history)

    matches: list[Match] = []
    for inc, text_sim in zip(history, sims):
        reasons: list[str] = []
        if inc.root_component == problem.root:
            comp_score = 1.0
            reasons.append(f"same component {inc.root_component}")
        elif inc.root_component.split("/", 1)[0] == prob_app and inc.layer == problem.layer:
            comp_score = 0.5
            reasons.append(f"same layer {inc.layer} in {prob_app}")
        else:
            comp_score = 0.0

        inc_rules = set(inc.alert_rules)
        rule_score = (len(prob_rules & inc_rules) / len(prob_rules | inc_rules)) if (prob_rules and inc_rules) else 0.0
        if rule_score > 0:
            reasons.append("matching alert rules")
        if text_sim > 0.2:
            reasons.append("similar symptoms")

        total = 0.5 * comp_score + 0.3 * float(text_sim) + 0.2 * rule_score
        if total >= 0.3:
            matches.append(Match(incident=inc, score=round(total, 3), why=", ".join(reasons)))

    matches.sort(key=lambda m: -m.score)
    return matches[:k]
