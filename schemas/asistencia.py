from pydantic import BaseModel
from typing import Optional
from datetime import date, time

class InscripcionInput(BaseModel):
    actividad_id: int


class UnirseActividadInput(BaseModel):
    token: Optional[str] = None
    llave: Optional[str] = None


class UnirsePorLlaveInput(BaseModel):
    llave: str


class AgregarInvitadosInput(BaseModel):
    num_cuentas: list[str]

class InscripcionResponse(BaseModel):
    id: int
    actividad_id: int
    num_cuenta: str
    estado: str

    class Config:
        from_attributes = True

class MisInscripcionesResponse(BaseModel):
    id: int
    actividad_id: int
    titulo: str
    fecha_actividad: date
    hora_inicio: time
    hora_final: time
    ubicacion: str
    horas_asignar: int
    estado: str
    check_in: bool = False
    check_out: bool = False
    horas_registradas: int = 0

    class Config:
        from_attributes = True

class HistorialActividadesResponse(BaseModel):
    num_cuenta: str
    total_actividades: int
    total_horas: int
    actividades: list[MisInscripcionesResponse]
