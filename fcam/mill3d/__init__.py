"""Fresamento 3D do Fcam (malha + drop-cutter próprio; OpenCamLib opcional)."""

from . import base  # noqa: F401

try:  # import protegido: sem OCL o 2D e o drop-cutter próprio continuam funcionando
    import opencamlib as ocl  # type: ignore  # noqa: F401
    HAS_OCL = True
except Exception:
    try:
        import ocl  # type: ignore  # noqa: F401
        HAS_OCL = True
    except Exception:
        HAS_OCL = False
    ocl = None


class Mill3DError(RuntimeError):
    """Falha de geração 3D."""
