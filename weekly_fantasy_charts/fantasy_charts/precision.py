"""Decimal JSON numbers and a separate approximate model for pixel geometry."""
import json
from decimal import Decimal


def dumps(value, *, ensure_ascii=False, **_):
    """Emit Decimal as JSON numeric tokens, without a binary-float conversion."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError('Nonfinite decimal in JSON')
        return format(value, 'f') if value else '0'
    if isinstance(value, dict):
        return '{' + ','.join(json.dumps(str(k), ensure_ascii=ensure_ascii) + ':' + dumps(v, ensure_ascii=ensure_ascii) for k, v in value.items()) + '}'
    if isinstance(value, (tuple, list)):
        return '[' + ','.join(dumps(v, ensure_ascii=ensure_ascii) for v in value) + ']'
    return json.dumps(value, ensure_ascii=ensure_ascii, allow_nan=False)


def geometry(value):
    """Only layout coordinates/browser checks use floats; never statistical storage."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: geometry(v) for k, v in value.items()}
    if isinstance(value, list):
        return [geometry(v) for v in value]
    return value
