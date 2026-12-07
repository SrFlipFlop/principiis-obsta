"""Credential redaction for retained Codex runtime logs."""
import re


def redact(value):
    """Remove recognizable credential fields without reading credential stores."""
    value = re.sub(r'(?i)("(?:api_key|access_token|refresh_token|id_token|authorization|password)"\s*:\s*)"[^"\n]*"', r'\1"[REDACTED]"', value)
    # A credential is long and has a digit; prose such as "bearer tokens" reaches later prompts intact.
    value = re.sub(r'(?i)(Bearer\s+)(?=[A-Za-z0-9._~+/-]*[0-9])[A-Za-z0-9._~+/-]{16,}', r'\1[REDACTED]', value)
    return re.sub(r'\bsk-[A-Za-z0-9_-]+', '[REDACTED]', value)
