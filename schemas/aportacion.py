from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional


class MesAportacion(BaseModel):
    clave: str
    anio: int
    mes: int
    estado: str


class AportacionResponse(BaseModel):
    id: int
    num_cuenta: str
    num_referencia: Optional[str] = None
    descripcion: Optional[str]
    ruta_pdf: Optional[str] = None
    ruta_imagen: Optional[str] = None
    estado: str
    meses_aprobados: int = 0
    fecha_subida: datetime
    comentario: Optional[str] = None
    meses: list[MesAportacion] = []
    primero_pendiente: Optional[str] = None
    cubierto_hasta: Optional[str] = None
    cubierto_hasta_texto: Optional[str] = None
    nombre_estudiante: Optional[str] = None

    class Config:
        from_attributes = True

class AportacionesPaginadasResponse(BaseModel):
    """
    Página de aportaciones junto con los totales necesarios
    para construir la navegación en el cliente.
    """
    elementos: list[AportacionResponse]
    total: int
    pagina: int
    limite: int
    total_paginas: int


class RevisionAportacionInput(BaseModel):
    estado: str
    meses_aprobados: int = 0
    comentario: Optional[str] = Field(default=None, max_length=500)

class AportacionCrear(BaseModel):
    num_referencia: Optional[str] = None
    descripcion: str