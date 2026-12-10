"""Exact approved draft for the permanent courtesy/tour template."""
from hashlib import sha256
import json
from app.services.marketing_campaign_v2_template_upload_service import validate_template

TEMPLATE_NAME = "conversion_pases_v1"
MESSAGE = (
    "¡Hola! 👋 Somos de *Ultra Gym Villas del Rey*. 🧡\n\n"
    "Hace un tiempo nos visitaste y nos encantaría que dieras el siguiente paso con nosotros.\n\n"
    "🔥 Tenemos promociones especiales para que comiences a entrenar y alcances tus objetivos.\n\n"
    "*¿Te gustaría conocer nuestras promociones y encontrar el plan ideal para ti?*\n\n"
    "¡Estamos listos para ayudarte! 💪"
)
def _units(value):
    return len(value.encode("utf-16-le"))//2

def template_payload():
    example="Villas del Rey"
    start=_units(MESSAGE[:MESSAGE.index(example)])
    return {"name":TEMPLATE_NAME,"message":MESSAGE,"category":"MARKETING",
            "fields":[{"start":start,"end":start+_units(example)}],
            "buttons":["Quiero detalles"],
            "catalog":{"purpose":"NEW_SALE","sources":["branch"],"file_url":""}}

def expected_fingerprint():
    validated=validate_template(template_payload())
    material={k:validated[k] for k in ("name","message","category","fields","buttons")}
    material.update(variables=validated["catalog"]["variables"],file_url="",image_sha256=None)
    return sha256(json.dumps(material,sort_keys=True).encode()).hexdigest()
