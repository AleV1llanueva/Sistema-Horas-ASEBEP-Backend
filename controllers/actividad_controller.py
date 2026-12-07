# controllers/actividad_controller.py
from fastapi import HTTPException
from sqlalchemy.orm import Session
from models.actividad import Actividad
from models.actividad_carrera import ActividadCarrera
from models.carrera import Carrera
from models.estado_actividad import EstadoActividad
from models.asistencia import Asistencia
from models.usuario import Usuario
from schemas.actividad import CrearActividadInput, ActividadResponse
from utils.acceso_actividad import (
    generar_token_acceso,
    hash_llave,
    obtener_url_acceso,
)
from utils.qr import generar_qr_url


from datetime import date, time, datetime
from zoneinfo import ZoneInfo


def _cupos_disponibles(actividad_id: int, cupos_totales: int, db: Session) -> int:
    inscritos = (
        db.query(Asistencia).filter(Asistencia.actividad_id == actividad_id).count()
    )
    return cupos_totales - inscritos


ROL_BECARIO = "Becario"
ROLES_ADMINISTRATIVOS = {"Admin General", "Admin Horas", "Admin Aportaciones"}


def _sincronizar_carreras(actividad: Actividad, carreras_ids: list[int], db: Session):
    ids = list(dict.fromkeys(int(c) for c in carreras_ids))

    if ids:
        existentes = (
            db.query(Carrera.id).filter(Carrera.id.in_(ids)).all()
        )
        encontradas = {fila[0] for fila in existentes}
        faltantes = [c for c in ids if c not in encontradas]
        if faltantes:
            raise HTTPException(
                status_code=400,
                detail=f"Carrera no encontrada: {faltantes[0]}",
            )

    db.query(ActividadCarrera).filter(
        ActividadCarrera.actividad_id == actividad.id
    ).delete(synchronize_session=False)

    for carrera_id in ids:
        db.add(
            ActividadCarrera(
                actividad_id=actividad.id,
                carrera_id=carrera_id,
            )
        )


def construir_actividad_response(
    actividad: Actividad,
    db: Session,
    incluir_token: bool = False,
) -> ActividadResponse:
    return ActividadResponse(
        id=actividad.id,
        titulo=actividad.titulo,
        descripcion=actividad.descripcion,
        ubicacion=actividad.ubicacion,
        fecha_actividad=actividad.fecha_actividad,
        horas_asignar=actividad.horas_asignar,
        hora_inicio=actividad.hora_inicio,
        hora_final=actividad.hora_final,
        cupos=actividad.cupos,
        cupos_disponibles=_cupos_disponibles(
            actividad.id, actividad.cupos, db
        ),
        estado=_calcular_estado_dinamico(actividad),
        es_privada=bool(actividad.es_privada),
        carreras=[c.id for c in actividad.carreras],
        tiene_llave=bool(actividad.llave_acceso_hash),
        token_acceso=actividad.token_acceso if incluir_token else None,
    )


def _calcular_estado_dinamico(actividad) -> str:
    estado_guardado = actividad.estado.nombre_estado if actividad.estado else None

    if estado_guardado == "Cancelada":
        return "Cancelada"

    tz_hn = ZoneInfo("America/Tegucigalpa")
    ahora = datetime.now(tz_hn)
    inicio_dt = datetime.combine(
        actividad.fecha_actividad, actividad.hora_inicio, tzinfo=tz_hn
    )
    fin_dt = datetime.combine(
        actividad.fecha_actividad, actividad.hora_final, tzinfo=tz_hn
    )

    if ahora < inicio_dt:
        return "Programada"
    elif inicio_dt <= ahora <= fin_dt:
        return "En curso"
    else:
        return "Completada"


def crear_actividad_controller(
    data: CrearActividadInput, db: Session, incluir_token: bool = False
) -> ActividadResponse:
    # Obtener estado "programada" por defecto
    estado = (
        db.query(EstadoActividad)
        .filter(EstadoActividad.nombre_estado == "Programada")
        .first()
    )

    if not estado:
        raise HTTPException(
            status_code=500, detail="Estado 'Programada' no encontrado en BD"
        )

    es_privada = bool(data.es_privada)
    llave = (data.llave_acceso or "").strip()

    nueva_actividad = Actividad(
        titulo=data.titulo,
        descripcion=data.descripcion,
        ubicacion=data.ubicacion,
        fecha_actividad=data.fecha_actividad,
        horas_asignar=data.horas_asignar,
        hora_inicio=data.hora_inicio,
        hora_final=data.hora_final,
        cupos=data.cupos,
        estado_actividad_id=estado.id,
        es_privada=es_privada,
        token_acceso=generar_token_acceso() if es_privada else None,
        llave_acceso_hash=(
            hash_llave(llave) if es_privada and llave else None
        ),
    )

    db.add(nueva_actividad)
    db.flush()

    _sincronizar_carreras(nueva_actividad, data.carreras, db)

    db.commit()
    db.refresh(nueva_actividad)

    return construir_actividad_response(
        nueva_actividad, db, incluir_token=incluir_token
    )


def ver_actividades_controller(
    db: Session,
    incluir_pasadas: bool = False,
    num_cuenta: str | None = None,
    rol: str | None = None,
):
    hoy = datetime.now(ZoneInfo("America/Tegucigalpa")).date()

    consulta = db.query(Actividad).join(EstadoActividad)

    if not incluir_pasadas:
        consulta = consulta.filter(Actividad.fecha_actividad >= hoy)

    actividades = consulta.all()

    es_administrador = rol in ROLES_ADMINISTRATIVOS

    if not es_administrador:
        usuario = None
        if num_cuenta:
            usuario = (
                db.query(Usuario)
                .filter(Usuario.num_cuenta == num_cuenta)
                .first()
            )

        inscripciones = set()
        if num_cuenta:
            inscripciones = {
                fila[0]
                for fila in db.query(Asistencia.actividad_id)
                .filter(Asistencia.num_cuenta == num_cuenta)
                .all()
            }

        visibles = []
        for actividad in actividades:
            carreras = {c.id for c in actividad.carreras}

            if actividad.es_privada:
                if actividad.id in inscripciones:
                    visibles.append(actividad)
                continue

            if carreras:
                if usuario is None or usuario.carrera_id not in carreras:
                    continue

            visibles.append(actividad)

        actividades = visibles

    return [
        construir_actividad_response(
            a, db, incluir_token=es_administrador
        )
        for a in actividades
    ]


def editar_actividad_controller(
    actividad_id: int,
    data: CrearActividadInput,
    db: Session,
    incluir_token: bool = False,
) -> ActividadResponse:
    # 1. Buscar la actividad existente
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    # 2. Validar que la actividad aún no haya pasado (que sea en el futuro o hoy)
    hoy = date.today()
    if actividad.fecha_actividad < hoy:
        raise HTTPException(
            status_code=400,
            detail="No se puede editar una actividad cuya fecha ya pasó",
        )

    campos_enviados = data.model_fields_set

    # 3. Actualizar los campos con los nuevos datos enviados
    actividad.titulo = data.titulo
    actividad.descripcion = data.descripcion
    actividad.ubicacion = data.ubicacion
    actividad.fecha_actividad = data.fecha_actividad
    actividad.horas_asignar = data.horas_asignar
    actividad.hora_inicio = data.hora_inicio
    actividad.hora_final = data.hora_final
    actividad.cupos = data.cupos

    if "es_privada" in campos_enviados:
        actividad.es_privada = bool(data.es_privada)

    if actividad.es_privada and not actividad.token_acceso:
        actividad.token_acceso = generar_token_acceso()

    if not actividad.es_privada:
        actividad.token_acceso = None
        actividad.llave_acceso_hash = None

    if "llave_acceso" in campos_enviados:
        llave = (data.llave_acceso or "").strip()
        actividad.llave_acceso_hash = hash_llave(llave) if llave else None

    if "carreras" in campos_enviados:
        db.flush()
        _sincronizar_carreras(actividad, data.carreras, db)

    db.commit()
    db.refresh(actividad)

    return construir_actividad_response(
        actividad, db, incluir_token=incluir_token
    )


def obtener_estado_actividad_id(nombre_estado: str, db: Session) -> int:
    estado = (
        db.query(EstadoActividad)
        .filter(EstadoActividad.nombre_estado == nombre_estado)
        .first()
    )
    if not estado:
        raise HTTPException(
            status_code=500,
            detail=f"Estado de actividad '{nombre_estado}' no configurado",
        )
    return estado.id


def cancelar_actividad_controller(actividad_id: int, db: Session):
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    if actividad.fecha_actividad < date.today():
        raise HTTPException(
            status_code=400,
            detail="No se puede cancelar una actividad cuya fecha ya pasó",
        )

    estado_actual = actividad.estado.nombre_estado if actividad.estado else None
    if estado_actual == "Cancelada":
        raise HTTPException(status_code=400, detail="La actividad ya está cancelada")

    actividad.estado_actividad_id = obtener_estado_actividad_id("Cancelada", db)
    db.commit()
    return {"mensaje": "Actividad cancelada exitosamente"}


def generar_qr_acceso_controller(actividad_id: int, db: Session) -> bytes:
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    if not actividad.es_privada or not actividad.token_acceso:
        raise HTTPException(
            status_code=400,
            detail="La actividad no tiene enlace de acceso",
        )

    return generar_qr_url(obtener_url_acceso(actividad.token_acceso))


def reactivar_actividad_controller(actividad_id: int, db: Session):
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    if actividad.fecha_actividad < date.today():
        raise HTTPException(
            status_code=400,
            detail="No se puede reactivar una actividad cuya fecha ya pasó",
        )

    estado_actual = actividad.estado.nombre_estado if actividad.estado else None
    if estado_actual != "Cancelada":
        raise HTTPException(status_code=400, detail="La actividad no está cancelada")

    actividad.estado_actividad_id = obtener_estado_actividad_id("Programada", db)
    db.commit()
    return {"mensaje": "Actividad reactivada exitosamente"}
