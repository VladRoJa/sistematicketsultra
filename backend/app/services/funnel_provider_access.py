"""What the external Original Funnel profile may request."""
from flask import request

from app.utils.scope_utils import normalize_role


PROVEEDOR_FUNNEL_ORIGINAL = "PROVEEDOR_FUNNEL_ORIGINAL"
FUNNEL_OPERATION = ("GET", "marketing_sales_funnel.get_marketing_sales_funnel_endpoint")
FUNNEL_PARAMETERS = frozenset({"month", "visit_mode", "branch_ids", "cutoff_date", "cutoff_policy"})


def is_funnel_provider(user):
    return normalize_role(getattr(user, "rol", None)) == PROVEEDOR_FUNNEL_ORIGINAL


def is_original_funnel_request():
    return (
        (request.method, request.endpoint) == FUNNEL_OPERATION
        and request.args.getlist("visit_mode") == ["registered_only"]
        and set(request.args).issubset(FUNNEL_PARAMETERS)
        and all(len(request.args.getlist(key)) == 1 for key in request.args)
    )
