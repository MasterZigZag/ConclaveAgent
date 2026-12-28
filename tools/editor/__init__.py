"""Editor: convierte reportes aprobados en documentos con la identidad de la casa (HTML + PDF)."""
from .render import EditorError, publicar

__all__ = ["publicar", "EditorError"]
