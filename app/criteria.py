from __future__ import annotations

from typing import Any

from .errors import FilterError

FACTOR_OPTIONS = [
    {"value": "role", "label": "Cargo y nivel económico"},
    {"value": "company", "label": "Empresa y sector"},
    {"value": "stability", "label": "Estabilidad y experiencia"},
    {"value": "activity", "label": "Actividad y marca profesional"},
]

STRICTNESS_OPTIONS = [
    {
        "value": "exigente",
        "label": "Exigente",
        "description": "Solo los mejores perfiles superan 75 y es más difícil llegar a 45.",
    },
    {
        "value": "equilibrado",
        "label": "Equilibrado (recomendado)",
        "description": "75-100 muy probable, 45-74 probable y 0-44 poco probable.",
    },
    {
        "value": "amplio",
        "label": "Amplio",
        "description": "Más personas superan 45 y los porcentajes tienden a ser más altos.",
    },
]

QUESTIONS: list[dict[str, Any]] = [
    {
        "id": "priority",
        "type": "textarea",
        "label": "¿Qué es lo más importante para considerar a alguien buen cliente?",
        "help": "Escribe con tus palabras qué debe valorar más la IA.",
        "placeholder": "Ej.: que tenga buen cargo, ingresos altos y una empresa estable.",
        "required": True,
    },
    {
        "id": "best_roles",
        "type": "textarea",
        "label": "¿Qué cargos o profesiones consideras mejores clientes?",
        "help": "Puedes escribir varios separados por coma.",
        "placeholder": "Ej.: dueños, fundadores, gerentes, directores, vicepresidentes.",
        "required": True,
    },
    {
        "id": "preferred_companies",
        "type": "textarea",
        "label": "¿Qué tipo de empresas prefieres?",
        "help": "Tamaño, sector o tipo de empresa que te interesa más.",
        "placeholder": "Ej.: empresas grandes o consolidadas de tecnología, finanzas o salud.",
        "required": True,
    },
    {
        "id": "negative_signals",
        "type": "textarea",
        "label": "¿Qué características hacen que alguien NO sea buen cliente?",
        "help": "Lo que debe bajar el porcentaje.",
        "placeholder": "Ej.: cargos junior, empresas muy pequeñas, inestabilidad o poca información.",
        "required": True,
    },
    {
        "id": "important_factors",
        "type": "checkboxes",
        "label": "¿Qué debe pesar más al calcular la probabilidad?",
        "help": "Marca todo lo que aplique.",
        "options": FACTOR_OPTIONS,
        "required": True,
    },
    {
        "id": "strictness",
        "type": "radio",
        "label": "¿Qué tan exigente quieres que sea el porcentaje?",
        "help": "Esto ajusta qué tan fácil es obtener un porcentaje alto.",
        "options": STRICTNESS_OPTIONS,
        "required": True,
    },
    {
        "id": "extra_instructions",
        "type": "textarea",
        "label": "¿Algo más que la IA deba tener en cuenta? (opcional)",
        "help": "Puedes dejarlo vacío.",
        "placeholder": "Ej.: dar más peso a quienes trabajan en empresas de tecnología.",
        "required": False,
    },
]

DEFAULT_ANSWERS: dict[str, Any] = {
    "priority": "Que tenga buen cargo, buen nivel económico y una empresa estable.",
    "best_roles": "Dueños, fundadores, socios, gerentes, directores, vicepresidentes y altos cargos.",
    "preferred_companies": "Empresas grandes o consolidadas, de sectores que pagan bien como tecnología, finanzas, salud privada, industria y servicios profesionales.",
    "negative_signals": "Cargos junior o sin capacidad de pago, empresas muy pequeñas o informales, inestabilidad laboral o perfiles con poca información.",
    "important_factors": ["role", "company", "stability", "activity"],
    "strictness": "equilibrado",
    "extra_instructions": "",
}

STRICTNESS_TEXT = {
    "exigente": (
        "Sé exigente: solo los perfiles muy fuertes deben superar 75. Entre 45 y 74 solo los que tienen "
        "capacidad clara pero alguna duda; la mayoría de perfiles normales deben quedar por debajo de 45."
    ),
    "equilibrado": (
        "Usa esta referencia: 75 a 100 muy probable (buen nivel económico, cargo alto y estabilidad clara); "
        "45 a 74 probable (capacidad media o buena con dudas); 0 a 44 poco probable (capacidad limitada, "
        "cargo junior, inestable o con pocos datos)."
    ),
    "amplio": (
        "Sé más flexible: asigna 75 o más a perfiles con señales razonables de buen nivel económico; usa "
        "45 a 74 con frecuencia para capacidad media o información incompleta y reserva 0 a 44 para perfiles "
        "claramente junior, inestables o sin datos."
    ),
}


def _clean_text(value: Any, max_len: int = 1500) -> str:
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n").strip()[:max_len]


def normalize_answers(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise FilterError("Las respuestas no son válidas.")

    answers = dict(DEFAULT_ANSWERS)
    required_texts = [
        ("priority", "lo más importante para considerar a alguien buen cliente"),
        ("best_roles", "los cargos o profesiones que prefieres"),
        ("preferred_companies", "el tipo de empresas que prefieres"),
        ("negative_signals", "qué características hacen que alguien NO sea buen cliente"),
    ]
    for key, description in required_texts:
        text = _clean_text(raw.get(key, DEFAULT_ANSWERS[key]))
        if len(text) < 5:
            raise FilterError(f"Completa la respuesta sobre {description}.")
        answers[key] = text

    factors_raw = raw.get("important_factors", DEFAULT_ANSWERS["important_factors"])
    if isinstance(factors_raw, str):
        factors_raw = [factors_raw]
    if not isinstance(factors_raw, list):
        raise FilterError("Selecciona al menos un factor que deba pesar más.")
    allowed = {option["value"] for option in FACTOR_OPTIONS}
    factors: list[str] = []
    for value in factors_raw:
        value = str(value)
        if value in allowed and value not in factors:
            factors.append(value)
    if not factors:
        raise FilterError("Selecciona al menos un factor que deba pesar más.")
    answers["important_factors"] = factors

    strictness = str(raw.get("strictness", DEFAULT_ANSWERS["strictness"])).strip().lower()
    if strictness not in STRICTNESS_TEXT:
        raise FilterError("Elige un nivel de exigencia válido.")
    answers["strictness"] = strictness
    answers["extra_instructions"] = _clean_text(raw.get("extra_instructions", ""), 1200)
    return answers


def build_criteria_markdown(answers: dict[str, Any]) -> str:
    labels = {option["value"]: option["label"] for option in FACTOR_OPTIONS}
    factor_lines = "\n".join(f"- {labels[value]}" for value in answers["important_factors"])
    extra = answers.get("extra_instructions") or "Sin indicaciones adicionales."
    strict_text = STRICTNESS_TEXT.get(answers["strictness"], STRICTNESS_TEXT["equilibrado"])
    return f"""# Cómo quiero que califiques a los clientes

Somos asesores de seguros de vida en Colombia. Para cada persona quiero saber qué tan probable es que acepte y pueda pagar un seguro de vida. El porcentaje va de 0 a 100: más alto significa más probabilidad de que sea un buen cliente.

## Lo más importante
{answers['priority']}

## Cargos y profesiones que prefiero
{answers['best_roles']}

## Empresas y sectores que prefiero
{answers['preferred_companies']}

## Qué debe restar probabilidad
{answers['negative_signals']}

## Factores que deben pesar más
{factor_lines}

Ten más en cuenta estos factores al calcular el porcentaje; los factores no marcados deben pesar menos.

## Cómo interpretar el porcentaje
{strict_text}

## Indicaciones adicionales
{extra}

## Cómo quiero la explicación
- Primero dime en una o dos frases quién es la persona y en qué trabaja.
- Luego explica en 2 a 4 frases por qué le pusiste ese porcentaje, usando datos concretos de su perfil.
- Añade de 2 a 5 puntos clave (a favor o en contra) y, si aplica, riesgos o dudas.
- Escribe en español claro, como si me lo explicaras a mí para decidir a quién escribirle.
"""
