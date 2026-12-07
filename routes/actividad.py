# routes/actividad.py
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session
from typing import List
from utils.database import get_db
from schemas.actividad import CrearActividadInput, ActividadResponse
from controllers.actividad_controller import (
    crear_actividad_controller,
    ver_actividades_controller,
    editar_actividad_controller,
    cancelar_actividad_controller,
    reactivar_actividad_controller,
    generar_qr_acceso_controller,
)
from controllers.asistencia_controller import acceso_actividad_controller
from schemas.actividad import ActividadAccesoResponse
from core.security import admin_horas, cualquier_usuario

router = APIRouter()

ROLES_ADMINISTRATIVOS = {"Admin General", "Admin Horas", "Admin Aportaciones"}


def _puede_ver_token(request: Request) -> bool:
    return request.state.rol in ROLES_ADMINISTRATIVOS

#Crear Actividad
@router.post("/actividades", response_model=ActividadResponse, tags=["Actividades"])
@admin_horas
def crear_actividad(request: Request, data: CrearActividadInput, db: Session = Depends(get_db)):
    return crear_actividad_controller(data, db, incluir_token=_puede_ver_token(request))

#Ver Actividades
@router.get("/actividades", response_model=List[ActividadResponse], tags=["Actividades"])
@cualquier_usuario
def ver_actividades(
    request: Request,
    incluir_pasadas: bool = False,
    db: Session = Depends(get_db),
):
    return ver_actividades_controller(
        db,
        incluir_pasadas,
        num_cuenta=request.state.num_cuenta,
        rol=request.state.rol,
    )

#Editar Actividad
@router.put("/actividades/{actividad_id}", tags=["Actividades"])
@admin_horas
def editar_actividad(
    request: Request,
    actividad_id: int,
    data: CrearActividadInput,
    db: Session = Depends(get_db)
):
    return editar_actividad_controller(
        actividad_id,
        data,
        db,
        incluir_token=_puede_ver_token(request),
    )

#Desactivar Actividad
@router.delete("/actividades/{actividad_id}", tags=["Actividades"])
@admin_horas
def cancelar_actividad(request: Request, actividad_id: int, db: Session = Depends(get_db)):
    return cancelar_actividad_controller(actividad_id, db)

#Reactivar
@router.patch("/actividades/{actividad_id}", tags=["Actividades"])
@admin_horas
def reactivar_actividad(request: Request, actividad_id: int, db: Session = Depends(get_db)):
    return reactivar_actividad_controller(actividad_id, db)


#Vista previa de una actividad a partir del enlace de acceso
@router.get(
    "/actividades/acceso",
    response_model=ActividadAccesoResponse,
    tags=["Actividades"],
)
@cualquier_usuario
def acceso_actividad(
    request: Request,
    token: str,
    db: Session = Depends(get_db),
):
    return acceso_actividad_controller(
        token, request.state.num_cuenta, db
    )


#Descargar QR de acceso a actividad privada
@router.get("/actividades/{actividad_id}/qr-acceso", tags=["Actividades"])
@admin_horas
def generar_qr_acceso(request: Request, actividad_id: int, db: Session = Depends(get_db)):
    qr_bytes = generar_qr_acceso_controller(actividad_id, db)
    return Response(content=qr_bytes, media_type="image/png", headers={
        "Content-Disposition": f"attachment; filename=qr_acceso_{actividad_id}.png"
    })


