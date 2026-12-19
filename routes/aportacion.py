from fastapi import APIRouter, Depends, Query, Request, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from utils.database import get_db
from schemas.aportacion import (
    AportacionResponse,
    AportacionesPaginadasResponse,
    RevisionAportacionInput,
)
from controllers.aportacion_controller import (
    crear_aportacion_controller,
    mis_aportaciones_controller,
    listar_aportaciones_pendientes_controller,
    revisar_aportacion_controller,
    obtener_archivo_aportacion_controller,
)
from core.security import becario, admin_aportaciones

router = APIRouter()

# Subir aportación
@router.post("/aportaciones", response_model=AportacionResponse, tags=["Aportaciones"])
@becario
def crear_aportacion(
    request: Request,
    num_referencia: str | None = Form(None),
    descripcion: str = Form(...),
    archivo_pdf: UploadFile | None = File(None),
    archivo_imagen: UploadFile | None = File(None),
    db: Session = Depends(get_db)
):
    num_cuenta = request.state.num_cuenta
    return crear_aportacion_controller(
        num_cuenta=num_cuenta, 
        num_referencia=num_referencia, 
        descripcion=descripcion,
        archivo_pdf=archivo_pdf, 
        archivo_imagen=archivo_imagen,
        db=db
    )

# Ver mis aportaciones (Becario)
@router.get("/becario/aportaciones", response_model=list[AportacionResponse], tags=["Aportaciones"])
@becario
def ver_mis_aportaciones(
    request: Request,
    db: Session = Depends(get_db)
):
    num_cuenta = request.state.num_cuenta
    return mis_aportaciones_controller(num_cuenta, db)

# Ver aportaciones pendientes de revisión (Administrador)
# Sin pagina ni limite devuelve la lista completa (contrato anterior).
# Con ambos parametros devuelve una pagina junto con los totales.
@router.get(
    "/aportaciones/pendientes",
    response_model=list[AportacionResponse] | AportacionesPaginadasResponse,
    tags=["Aportaciones"],
)
@admin_aportaciones
def ver_aportaciones_pendientes(
    request: Request,
    pagina: int | None = Query(
        default=None, ge=1, description="Página solicitada (1-based)"
    ),
    limite: int | None = Query(
        default=None, ge=1, le=100, description="Registros por página (máximo 100)"
    ),
    estado: str | None = Query(
        default=None,
        description="Filtra por estado: Pendiente, Aprobado o Rechazado",
    ),
    busqueda: str | None = Query(
        default=None,
        description="Filtra por cuenta, referencia o descripción",
    ),
    db: Session = Depends(get_db),
):
    resultado = listar_aportaciones_pendientes_controller(
        db, pagina=pagina, limite=limite, estado=estado, busqueda=busqueda
    )

    if pagina is None or limite is None:
        return resultado

    return resultado

# Descargar el comprobante PDF de una aportación (Administrador)
# Se declara antes de /aportaciones/{aportacion_id} para que no la capture.
@router.get("/aportaciones/{aportacion_id}/comprobante", tags=["Aportaciones"])
@admin_aportaciones
def descargar_comprobante_aportacion(
    request: Request,
    aportacion_id: int,
    db: Session = Depends(get_db),
):
    return obtener_archivo_aportacion_controller(aportacion_id, db)

# Aprobar o rechazar aportación (Administrador)
@router.put("/aportaciones/{aportacion_id}", tags=["Aportaciones"])
@admin_aportaciones
def revisar_aportacion(
    request: Request,
    aportacion_id: int,
    data: RevisionAportacionInput,
    db: Session = Depends(get_db),
):
    return revisar_aportacion_controller(
        aportacion_id=aportacion_id,
        nombre_estado=data.estado,
        meses_aprobados=data.meses_aprobados,
        comentario=data.comentario,
        db=db,
    )
