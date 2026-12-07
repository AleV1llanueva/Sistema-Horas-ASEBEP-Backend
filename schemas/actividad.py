# schemas/actividad.py
from pydantic import BaseModel, field_validator
from typing import Optional
from datetime import date, time, datetime
from zoneinfo import ZoneInfo


class CrearActividadInput(BaseModel):
    titulo: str
    descripcion: str
    ubicacion: str
    fecha_actividad: date
    horas_asignar: int
    hora_inicio: time
    hora_final: time
    cupos: int
    es_privada: bool = False
    carreras: list[int] = []
    llave_acceso: Optional[str] = None

    @field_validator("titulo", "descripcion", "ubicacion")
    @classmethod
    def validar_no_vacio(cls, v):
        if not v or not v.strip():
            raise ValueError("Este campo no puede estar vacío")
        return v.strip()

    @field_validator("horas_asignar")
    @classmethod
    def validar_horas(cls, v):
        if v <= 0:
            raise ValueError("Las horas deben ser mayor a 0")
        return v

    @field_validator("cupos")
    @classmethod
    def validar_cupos(cls, v):
        if v <= 0:
            raise ValueError("Los cupos deben ser mayor a 0")
        return v

    @field_validator("fecha_actividad")
    @classmethod
    def validar_fecha(cls, v):

        hoy = datetime.now(ZoneInfo("America/Tegucigalpa")).date()

        print(f"Fecha recibida: {v} | Hoy: {hoy}")
        if v < hoy:
            raise ValueError("La fecha de la actividad no puede ser en el pasado")
        return v

    @field_validator("hora_inicio", "hora_final", mode="before")
    @classmethod
    def validar_hora_formato(cls, v):
        if isinstance(v, str):
            partes = v.split(":")
            if len(partes) >= 2:
                hora = partes[0].zfill(2)
                minutos = partes[1].zfill(2)
                segundos = partes[2].zfill(2) if len(partes) > 2 else "00"
                return f"{hora}:{minutos}:{segundos}"
        return v

    @field_validator("hora_inicio")
    @classmethod
    def validar_hora_inicio(cls, v, info):
        fecha = info.data.get("fecha_actividad")
        if fecha:
            tz_hn = ZoneInfo("America/Tegucigalpa")
            ahora = datetime.now(tz_hn)
            # quitar timezone del time si lo tiene
            v_sin_tz = v.replace(tzinfo=None) if getattr(v, "tzinfo", None) else v
            inicio_naive = datetime.combine(fecha, v_sin_tz)

            inicio = inicio_naive.replace(tzinfo=tz_hn)
            if inicio <= ahora:
                raise ValueError("El horario de la actividad ya pasó")
        return v

    @field_validator("hora_final")
    @classmethod
    def validar_hora_final(cls, v, info):
        hora_inicio = info.data.get("hora_inicio")
        if hora_inicio and v <= hora_inicio:
            raise ValueError("La hora final debe ser mayor a la hora inicial")
        return v

    @field_validator("llave_acceso")
    @classmethod
    def validar_llave_acceso(cls, v):
        if v is None:
            return v
        llave = v.strip()
        if llave == "":
            return ""
        if not 4 <= len(llave) <= 64:
            raise ValueError(
                "La llave de acceso debe tener entre 4 y 64 caracteres"
            )
        return llave


class ActividadResponse(BaseModel):
    id: int
    titulo: str
    descripcion: str
    ubicacion: str
    fecha_actividad: date
    horas_asignar: int
    hora_inicio: time
    hora_final: time
    cupos: int
    cupos_disponibles: int
    estado: str
    es_privada: bool = False
    carreras: list[int] = []
    tiene_llave: bool = False
    token_acceso: Optional[str] = None

    class Config:
        from_attributes = True


class ActividadAccesoResponse(BaseModel):
    id: int
    titulo: str
    descripcion: str
    ubicacion: str
    fecha_actividad: date
    hora_inicio: time
    hora_final: time
    horas_asignar: int
    cupos: int
    cupos_disponibles: int
    es_privada: bool
    carreras: list[int] = []
    puede_unirse: bool
    motivo: Optional[str] = None
