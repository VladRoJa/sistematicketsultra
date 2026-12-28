"""Sugerencia de categoría por parecido con tickets de Sistemas ya clasificados.

Todo ocurre en el servidor. Solo sugiere cuando hay un parecido claro; en la
duda no devuelve nada y decide Sistemas.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict


NEIGHBORS = 7
# Valores conservadores de arranque; se ajustan con los aciertos del piloto.
MIN_SIMILARITY = 0.30
MIN_SHARE = 0.60

_WORD = re.compile(r"[a-z]{3,}")
_STOPWORDS = frozenset("""
ahi ahora algo antes aqui ayer ayuda ayudan ayudar bien buen buena buenas bueno buenos como con cual
cuando del desde dia dias donde ella ellos entre era esa ese eso esta estaba estan estar este esto
favor fue gracias hace hacer hasta hay hola hoy las les los mas mismo mucho muy nada nos otra otro
para pero podria por porfa porque puede pueden puedo que quien sale ser sin sobre son sus tambien
tarde tardes tenemos tener tengo tiene todo todos una uno unos vez
""".split())


def _features(text: str) -> Counter:
    plain = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    features: Counter = Counter()
    for word in _WORD.findall(plain):
        if word in _STOPWORDS:
            continue
        stem = word[:-1] if len(word) > 4 and word.endswith("s") else word
        features[stem] += 1
        # El inicio une «imprime», «impresora» e «imprimir».
        if len(stem) > 4:
            features[f"{stem[:4]}*"] += 1
    return features


def suggest_classification(text: str, examples: list[tuple[int, str]]) -> int | None:
    """``examples`` son pares (clasificación, texto). Devuelve una clasificación o None."""
    query = _features(text)
    if not query:
        return None
    documents = [(category, _features(body)) for category, body in examples]
    documents = [(category, features) for category, features in documents if features]
    if not documents:
        return None

    frequency = Counter(feature for _, features in documents for feature in features)
    total = len(documents)

    def weigh(features: Counter) -> dict[str, float]:
        weights = {
            feature: (1 + math.log(count)) * math.log((total + 1) / (frequency[feature] + 0.5))
            for feature, count in features.items()
            # Una palabra que nunca se ha visto no acerca ni aleja a ninguna categoría.
            if feature in frequency
        }
        norm = math.sqrt(sum(value * value for value in weights.values()))
        return {feature: value / norm for feature, value in weights.items()} if norm else {}

    target = weigh(query)
    scored = []
    for category, features in documents:
        if not query.keys() & features.keys():
            continue
        weights = weigh(features)
        score = sum(target.get(feature, 0.0) * value for feature, value in weights.items())
        scored.append((score, category))
    scored.sort(reverse=True)
    nearest = scored[:NEIGHBORS]
    if not nearest or nearest[0][0] < MIN_SIMILARITY:
        return None

    votes: defaultdict[int, float] = defaultdict(float)
    for score, category in nearest:
        votes[category] += score
    best = max(votes, key=votes.get)
    return best if votes[best] / sum(votes.values()) >= MIN_SHARE else None
