import os
from jose import jwt
from datetime import datetime, timedelta
from fastapi import HTTPException
from sqlalchemy.orm import Session
from models.asistencia import Asistencia
from models.actividad import Actividad
from models.becario import Becario
from models.estado_asistencia import EstadoAsistencia
from models.estado_actividad import EstadoActividad
from models.usuario import Usuario
from schemas.actividad import ActividadAccesoResponse
from schemas.asistencia import (
    AgregarInvitadosInput,
    InscripcionInput,
    InscripcionResponse,
    MisInscripcionesResponse,
    UnirseActividadInput,
    UnirsePorLlaveInput,
)
from utils.acceso_actividad import hash_llave, verificar_llave
from utils.qr import generar_qr


from datetime import date, time, datetime
from zoneinfo import ZoneInfo

SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = "HS256"

# Ventanas de marcación respecto al horario de la actividad.
QR_MARGEN_ANTES_MIN = 60
QR_MARGEN_DESPUES_MIN = 60


def _horario_actividad(actividad):
    tz_hn = ZoneInfo("America/Tegucigalpa")
    inicio = datetime.combine(
        actividad.fecha_actividad, actividad.hora_inicio, tzinfo=tz_hn
    )
    fin = datetime.combine(
        actividad.fecha_actividad, actividad.hora_final, tzinfo=tz_hn
    )
    return inicio, fin


def _ventana_qr(actividad, tipo: str):
    """
    Entrada: desde una hora antes del inicio hasta el final de la actividad.
    Salida: desde el inicio hasta una hora después del final.
    """
    inicio, fin = _horario_actividad(actividad)

    if tipo == "entrada":
        return (
            inicio - timedelta(minutes=QR_MARGEN_ANTES_MIN),
            fin,
            f"{QR_MARGEN_ANTES_MIN} minutos antes del inicio",
        )

    return (
        inicio,
        fin + timedelta(minutes=QR_MARGEN_DESPUES_MIN),
        "el inicio de la actividad",
    )


def _obtener_usuario(num_cuenta: str, db: Session) -> Usuario | None:
    return db.query(Usuario).filter(Usuario.num_cuenta == num_cuenta).first()


def _validar_carrera(
    actividad: Actividad, usuario: Usuario | None, db: Session
):
    if not actividad.carreras:
        return

    permitidas = {carrera.id for carrera in actividad.carreras}
    if usuario is None or usuario.carrera_id not in permitidas:
        raise HTTPException(
            status_code=403,
            detail="Esta actividad no está disponible para tu carrera",
        )


def _crear_inscripcion(
    actividad: Actividad, num_cuenta: str, db: Session
) -> Asistencia:
    estado_actividad = (
        db.query(EstadoActividad)
        .filter(EstadoActividad.id == actividad.estado_actividad_id)
        .first()
    )
    if not estado_actividad or estado_actividad.nombre_estado != "Programada":
        raise HTTPException(
            status_code=400,
            detail="La actividad no está disponible para inscripción",
        )

    hoy = datetime.now(ZoneInfo("America/Tegucigalpa")).date()
    if actividad.fecha_actividad < hoy:
        raise HTTPException(status_code=400, detail="La actividad ya pasó")

    inscritos = (
        db.query(Asistencia)
        .filter(Asistencia.actividad_id == actividad.id)
        .count()
    )
    if inscritos >= actividad.cupos:
        raise HTTPException(status_code=400, detail="No hay cupos disponibles")

    ya_inscrito = (
        db.query(Asistencia)
        .filter(
            Asistencia.actividad_id == actividad.id,
            Asistencia.num_cuenta == num_cuenta,
        )
        .first()
    )
    if ya_inscrito:
        raise HTTPException(
            status_code=400, detail="Ya estás inscrito en esta actividad"
        )

    estado = (
        db.query(EstadoAsistencia)
        .filter(EstadoAsistencia.nombre_estado == "Inscrito")
        .first()
    )
    if not estado:
        raise HTTPException(
            status_code=500,
            detail="El estado 'Inscrito' no está configurado en la base de datos",
        )

    nueva_inscripcion = Asistencia(
        actividad_id=actividad.id,
        num_cuenta=num_cuenta,
        check_in=False,
        check_out=False,
        estado_asistencia_id=estado.id,
        horas_registradas=0,
    )

    db.add(nueva_inscripcion)
    db.commit()
    db.refresh(nueva_inscripcion)

    return nueva_inscripcion


def _respuesta_inscripcion(inscripcion: Asistencia) -> InscripcionResponse:
    return InscripcionResponse(
        id=inscripcion.id,
        actividad_id=inscripcion.actividad_id,
        num_cuenta=inscripcion.num_cuenta,
        estado=inscripcion.estado.nombre_estado
        if inscripcion.estado
        else "Inscrito",
    )


def inscribirse_controller(data: InscripcionInput, num_cuenta: str, db: Session):
    actividad = db.query(Actividad).filter(Actividad.id == data.actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    if actividad.es_privada:
        raise HTTPException(
            status_code=403,
            detail=(
                "Esta actividad es privada. "
                "Usa la llave o el enlace de acceso"
            ),
        )

    usuario = _obtener_usuario(num_cuenta, db)
    _validar_carrera(actividad, usuario, db)

    return _respuesta_inscripcion(
        _crear_inscripcion(actividad, num_cuenta, db)
    )


def cancelar_inscripcion_controller(actividad_id: int, num_cuenta: str, db: Session):
    # 1. Buscar inscripción
    inscripcion = (
        db.query(Asistencia)
        .filter(
            Asistencia.actividad_id == actividad_id, Asistencia.num_cuenta == num_cuenta
        )
        .first()
    )

    if not inscripcion:
        raise HTTPException(
            status_code=404, detail="No estás inscrito en esta actividad"
        )

    # 2. Verificar que la actividad no haya comenzado
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()

    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    tz_hn = ZoneInfo("America/Tegucigalpa")
    ahora = datetime.now(tz_hn)

    #
    # `datetime.combine` sin tzinfo devuelve una fecha *naive*, que no se
    # puede comparar con `ahora` (aware). Se construye con la zona horaria
    # del país, igual que el resto de controladores.
    #
    inicio_actividad = datetime.combine(
        actividad.fecha_actividad, actividad.hora_inicio, tzinfo=tz_hn
    )

    if ahora >= inicio_actividad - timedelta(hours=2):
        raise HTTPException(
            status_code=400,
            detail="No puedes cancelar con menos de 2 horas de anticipación",
        )

    # 3. Eliminar inscripción
    db.delete(inscripcion)
    db.commit()

    return {"mensaje": "Inscripción cancelada exitosamente"}


def mis_inscripciones_controller(num_cuenta: str, db: Session):
    inscripciones = (
        db.query(Asistencia).filter(Asistencia.num_cuenta == num_cuenta).all()
    )

    return [
        MisInscripcionesResponse(
            id=i.id,
            actividad_id=i.actividad_id,
            titulo=i.actividad.titulo if i.actividad else None,
            fecha_actividad=i.actividad.fecha_actividad,
            hora_inicio=i.actividad.hora_inicio,
            hora_final=i.actividad.hora_final,
            ubicacion=i.actividad.ubicacion,
            horas_asignar=i.actividad.horas_asignar,
            estado=i.estado.nombre_estado,
            check_in=bool(i.check_in),
            check_out=bool(i.check_out),
            horas_registradas=i.horas_registradas or 0,
        )
        for i in inscripciones
    ]


def _verificar_inscripcion(actividad_id: int, num_cuenta: str, db: Session) -> tuple:
    """Retorna (actividad, inscripcion) o lanza HTTPException"""
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    inscripcion = (
        db.query(Asistencia)
        .filter(
            Asistencia.actividad_id == actividad_id, Asistencia.num_cuenta == num_cuenta
        )
        .first()
    )
    if not inscripcion:
        raise HTTPException(
            status_code=403, detail="No estás inscrito en esta actividad"
        )

    return actividad, inscripcion


def _verificar_token_qr(token: str, tipo: str, db) -> dict:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except Exception as e:
        print(f"Error decodificando JWT: {e}")
        raise HTTPException(status_code=400, detail="QR inválido o expirado")

    if payload.get("tipo") != tipo:
        raise HTTPException(status_code=400, detail="QR incorrecto")

    actividad_id = payload.get("actividad_id")
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    token_guardado = (
        actividad.token_entrada if tipo == "entrada" else actividad.token_salida
    )

    if not actividad or token_guardado != token:
        raise HTTPException(status_code=400, detail="QR inválido")

    tz_hn = ZoneInfo("America/Tegucigalpa")
    ahora = datetime.now(tz_hn)

    vigente_desde, vigente_hasta, texto_inicio = _ventana_qr(actividad, tipo)

    if ahora < vigente_desde:
        raise HTTPException(
            status_code=400,
            detail=f"El QR de {tipo} solo es válido desde {texto_inicio}",
        )

    if ahora > vigente_hasta:
        raise HTTPException(
            status_code=400,
            detail=f"El QR de {tipo} ya expiró",
        )

    return payload


def _actualizar_estado(inscripcion, nombre_estado: str, db):
    estado = (
        db.query(EstadoAsistencia)
        .filter(EstadoAsistencia.nombre_estado == nombre_estado)
        .first()
    )
    # Si el estado no existe en la BD es un error de configuración, no se
    # debe ignorar en silencio (antes se tragaba el error y la asistencia
    # se quedaba con el estado anterior sin avisar).
    if not estado:
        raise HTTPException(
            status_code=500,
            detail=f"El estado '{nombre_estado}' no está configurado en la base de datos",
        )
    inscripcion.estado_asistencia_id = estado.id


def _sumar_horas(inscripcion, actividad, num_cuenta: str, db):
    inscripcion.check_out = True
    inscripcion.horas_registradas = actividad.horas_asignar


def generar_qr_entrada_controller(actividad_id: int, db) -> bytes:
    # buscar actividad
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    # El QR vive toda la ventana, no solo veinte minutos.
    _, exp_time, _ = _ventana_qr(actividad, "entrada")

    # generar token JWT para el QR
    token = jwt.encode(
        {
            "actividad_id": actividad_id,
            "tipo": "entrada",
            "exp": int(exp_time.timestamp()),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )

    # Guardar token en la actividad
    actividad.token_entrada = token
    db.commit()

    return generar_qr(token, "entrada")


def registrar_entrada_qr_controller(token: str, num_cuenta: str, db):
    payload = _verificar_token_qr(token, "entrada", db)
    actividad, inscripcion = _verificar_inscripcion(
        payload["actividad_id"], num_cuenta, db
    )

    # Verificar que no haya registrado entrada ya
    if inscripcion.check_in:
        raise HTTPException(status_code=400, detail="Ya registraste tu entrada")

    inscripcion.check_in = True
    _actualizar_estado(inscripcion, "Asistió", db)
    db.commit()
    return {"mensaje": "Entrada registrada exitosamente"}


def generar_qr_salida_controller(actividad_id: int, db) -> bytes:
    # buscar actividad
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    # El QR vive toda la ventana, no solo veinte minutos.
    _, exp_fin, _ = _ventana_qr(actividad, "salida")

    # generar token JWT para el QR
    token = jwt.encode(
        {
            "actividad_id": actividad_id,
            "tipo": "salida",
            "exp": int(exp_fin.timestamp()),
        },
        SECRET_KEY,
        algorithm=ALGORITHM,
    )

    # Guardar token en la actividad
    actividad.token_salida = token
    db.commit()

    return generar_qr(token, "salida")


def registrar_salida_qr_controller(token: str, num_cuenta: str, db):
    payload = _verificar_token_qr(token, "salida", db)
    actividad, inscripcion = _verificar_inscripcion(
        payload["actividad_id"], num_cuenta, db
    )

    if not inscripcion.check_in:
        raise HTTPException(status_code=400, detail="Debes registrar entrada primero")
    if inscripcion.check_out:
        raise HTTPException(status_code=400, detail="Ya registraste tu sallida")

    _sumar_horas(inscripcion, actividad, num_cuenta, db)
    db.commit()
    return {"mensaje": "Salida registrada, horas acumuladas"}


def registrar_entrada_manual_controller(
    actividad_id: int, num_cuenta: str, db: Session
):
    actividad, inscripcion = _verificar_inscripcion(actividad_id, num_cuenta, db)

    if inscripcion.check_in:
        raise HTTPException(status_code=400, detail="Ya se registró la entrada")

    inscripcion.check_in = True
    _actualizar_estado(inscripcion, "Asistió", db)
    db.commit()
    return {"mensaje": f"Entrada registrada para {num_cuenta}"}


def registrar_salida_manual_controller(actividad_id: int, num_cuenta: str, db: Session):
    actividad, inscripcion = _verificar_inscripcion(actividad_id, num_cuenta, db)

    if not inscripcion.check_in:
        raise HTTPException(status_code=400, detail="Debes registrar entrada primero")
    if inscripcion.check_out:
        raise HTTPException(status_code=400, detail="Ya se registró la salida")

    _sumar_horas(inscripcion, actividad, num_cuenta, db)
    db.commit()
    return {"mensaje": f"Salida registrada para {num_cuenta}"}


def agregar_estudiante_actividad_controller(
    actividad_id: int, num_cuenta: str, db: Session
):
    """Agrega retroactivamente a un estudiante a una actividad finalizada.

    Crea la inscripción ya asistida: marca entrada y salida y acredita
    las horas asignadas a la actividad. Las horas del becario se
    calculan sumando ``Asistencia.horas_registradas``, por lo que basta
    con registrar este valor.
    """
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    tz_hn = ZoneInfo("America/Tegucigalpa")
    ahora = datetime.now(tz_hn)
    _, fin_actividad = _horario_actividad(actividad)

    if ahora <= fin_actividad:
        raise HTTPException(
            status_code=400,
            detail="Solo se pueden agregar estudiantes a actividades finalizadas",
        )

    becario = (
        db.query(Becario).filter(Becario.num_cuenta == num_cuenta).first()
    )
    if not becario:
        raise HTTPException(status_code=404, detail="Estudiante no encontrado")

    ya_inscrito = (
        db.query(Asistencia)
        .filter(
            Asistencia.actividad_id == actividad_id,
            Asistencia.num_cuenta == num_cuenta,
        )
        .first()
    )
    if ya_inscrito:
        raise HTTPException(
            status_code=400,
            detail="El estudiante ya está inscrito en esta actividad",
        )

    estado = (
        db.query(EstadoAsistencia)
        .filter(EstadoAsistencia.nombre_estado == "Asistió")
        .first()
    )
    if not estado:
        raise HTTPException(
            status_code=500,
            detail="El estado 'Asistió' no está configurado en la base de datos",
        )

    horas = actividad.horas_asignar or 0

    nueva_asistencia = Asistencia(
        actividad_id=actividad_id,
        num_cuenta=num_cuenta,
        check_in=True,
        check_out=True,
        estado_asistencia_id=estado.id,
        horas_registradas=horas,
    )

    db.add(nueva_asistencia)
    db.commit()
    db.refresh(nueva_asistencia)

    return {
        "mensaje": (
            f"{num_cuenta} fue agregado a la actividad y se acreditaron "
            f"{horas} horas"
        ),
        "num_cuenta": num_cuenta,
        "horas_registradas": horas,
    }


def ver_lista_asistencia_controller(actividad_id: int, db):
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    inscripciones = (
        db.query(Asistencia).filter(Asistencia.actividad_id == actividad_id).all()
    )

    return [
        {
            "num_cuenta": i.num_cuenta,
            "check_in": i.check_in,
            "check_out": i.check_out,
            "horas_registradas": i.horas_registradas,
            "estado": i.estado.nombre_estado,
        }
        for i in inscripciones
    ]

def historial_actividades_controller(num_cuenta: str, db: Session,
                                     incluir_futuras: bool = False):
    hoy = datetime.now(ZoneInfo("America/Tegucigalpa")).date()

    query = (
        db.query(Asistencia)
        .join(Actividad, Asistencia.actividad_id == Actividad.id)
        .filter(Asistencia.num_cuenta == num_cuenta)
    )
    if not incluir_futuras:
        query = query.filter(Actividad.fecha_actividad <= hoy)

    registros = query.order_by(
        Actividad.fecha_actividad.desc(),
        Actividad.hora_inicio.desc()
    ).all()

    return {
        "num_cuenta": num_cuenta,
        "total_actividades": len(registros),
        "total_horas": sum(r.horas_registradas or 0 for r in registros),
        "actividades": [
            {
                "id": r.id,
                "actividad_id": r.actividad_id,
                "titulo": r.actividad.titulo if r.actividad else None,
                "fecha_actividad": r.actividad.fecha_actividad,
                "hora_inicio": r.actividad.hora_inicio,
                "hora_final": r.actividad.hora_final,
                "ubicacion": r.actividad.ubicacion,
                "horas_asignar": r.actividad.horas_asignar,
                "estado": r.estado.nombre_estado if r.estado else None,
                "check_in": bool(r.check_in),
                "check_out": bool(r.check_out),
                "horas_registradas": r.horas_registradas or 0,
            }
            for r in registros
        ],
    }


def _cupos_libres(actividad: Actividad, db: Session) -> int:
    inscritos = (
        db.query(Asistencia)
        .filter(Asistencia.actividad_id == actividad.id)
        .count()
    )
    return actividad.cupos - inscritos


def _motivo_no_unirse(
    actividad: Actividad,
    num_cuenta: str,
    usuario: Usuario | None,
    db: Session,
) -> str | None:
    ya_inscrito = (
        db.query(Asistencia)
        .filter(
            Asistencia.actividad_id == actividad.id,
            Asistencia.num_cuenta == num_cuenta,
        )
        .first()
    )
    if ya_inscrito:
        return "ya_inscrito"

    tz_hn = ZoneInfo("America/Tegucigalpa")
    ahora = datetime.now(tz_hn)
    inicio, fin = _horario_actividad(actividad)

    if ahora > fin:
        return "finalizada"

    estado_actividad = (
        db.query(EstadoActividad)
        .filter(EstadoActividad.id == actividad.estado_actividad_id)
        .first()
    )
    if not estado_actividad or estado_actividad.nombre_estado != "Programada":
        return "finalizada"

    if _cupos_libres(actividad, db) <= 0:
        return "cupos"

    if actividad.carreras:
        permitidas = {carrera.id for carrera in actividad.carreras}
        if usuario is None or usuario.carrera_id not in permitidas:
            return "carrera"

    return None


def acceso_actividad_controller(token: str, num_cuenta: str, db: Session):
    actividad = (
        db.query(Actividad)
        .filter(Actividad.token_acceso == token)
        .first()
    )
    if not actividad:
        raise HTTPException(status_code=404, detail="Enlace de acceso inválido")

    usuario = _obtener_usuario(num_cuenta, db)
    motivo = _motivo_no_unirse(actividad, num_cuenta, usuario, db)

    return ActividadAccesoResponse(
        id=actividad.id,
        titulo=actividad.titulo,
        descripcion=actividad.descripcion,
        ubicacion=actividad.ubicacion,
        fecha_actividad=actividad.fecha_actividad,
        hora_inicio=actividad.hora_inicio,
        hora_final=actividad.hora_final,
        horas_asignar=actividad.horas_asignar,
        cupos=actividad.cupos,
        cupos_disponibles=_cupos_libres(actividad, db),
        es_privada=bool(actividad.es_privada),
        carreras=[carrera.id for carrera in actividad.carreras],
        puede_unirse=motivo is None,
        motivo=motivo,
    )


def _unirse_a_actividad(
    actividad: Actividad, num_cuenta: str, db: Session
) -> InscripcionResponse:
    tz_hn = ZoneInfo("America/Tegucigalpa")
    ahora = datetime.now(tz_hn)
    _, fin = _horario_actividad(actividad)

    if ahora > fin:
        raise HTTPException(
            status_code=400, detail="La actividad ya finalizó"
        )

    usuario = _obtener_usuario(num_cuenta, db)
    _validar_carrera(actividad, usuario, db)
    return _respuesta_inscripcion(
        _crear_inscripcion(actividad, num_cuenta, db)
    )


def unirse_actividad_controller(
    actividad_id: int,
    data: UnirseActividadInput,
    num_cuenta: str,
    db: Session,
):
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    if actividad.es_privada:
        if data.token:
            if not actividad.token_acceso or data.token != actividad.token_acceso:
                raise HTTPException(
                    status_code=404, detail="Enlace de acceso inválido"
                )
        elif data.llave:
            if not verificar_llave(
                data.llave, actividad.llave_acceso_hash
            ):
                raise HTTPException(
                    status_code=400, detail="Llave de acceso inválida"
                )
        else:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Esta actividad es privada. "
                    "Usa la llave o el enlace de acceso"
                ),
            )

    return _unirse_a_actividad(actividad, num_cuenta, db)


def unirse_por_llave_controller(
    data: UnirsePorLlaveInput, num_cuenta: str, db: Session
):
    buscado = hash_llave((data.llave or "").strip())
    actividad = (
        db.query(Actividad)
        .filter(Actividad.llave_acceso_hash == buscado)
        .first()
    )
    if not actividad:
        raise HTTPException(status_code=404, detail="Llave de acceso inválida")

    return _unirse_a_actividad(actividad, num_cuenta, db)


def agregar_invitados_controller(
    actividad_id: int, data: AgregarInvitadosInput, db: Session
):
    actividad = db.query(Actividad).filter(Actividad.id == actividad_id).first()
    if not actividad:
        raise HTTPException(status_code=404, detail="Actividad no encontrada")

    estado_actividad = (
        db.query(EstadoActividad)
        .filter(EstadoActividad.id == actividad.estado_actividad_id)
        .first()
    )
    if not estado_actividad or estado_actividad.nombre_estado != "Programada":
        raise HTTPException(
            status_code=400,
            detail="La actividad no está disponible para inscripción",
        )

    hoy = datetime.now(ZoneInfo("America/Tegucigalpa")).date()
    if actividad.fecha_actividad < hoy:
        raise HTTPException(status_code=400, detail="La actividad ya pasó")

    resultados = []

    for cuenta_cruda in data.num_cuentas:
        cuenta = (cuenta_cruda or "").strip()

        if not cuenta:
            resultados.append(
                {
                    "num_cuenta": cuenta,
                    "ok": False,
                    "mensaje": "Número de cuenta vacío",
                }
            )
            continue

        becario = (
            db.query(Becario)
            .filter(Becario.num_cuenta == cuenta)
            .first()
        )
        if not becario:
            resultados.append(
                {
                    "num_cuenta": cuenta,
                    "ok": False,
                    "mensaje": "Estudiante no encontrado",
                }
            )
            continue

        ya_inscrito = (
            db.query(Asistencia)
            .filter(
                Asistencia.actividad_id == actividad.id,
                Asistencia.num_cuenta == cuenta,
            )
            .first()
        )
        if ya_inscrito:
            resultados.append(
                {
                    "num_cuenta": cuenta,
                    "ok": False,
                    "mensaje": "El estudiante ya está inscrito",
                }
            )
            continue

        if _cupos_libres(actividad, db) <= 0:
            resultados.append(
                {
                    "num_cuenta": cuenta,
                    "ok": False,
                    "mensaje": "No hay cupos disponibles",
                }
            )
            continue

        _crear_inscripcion(actividad, cuenta, db)
        resultados.append(
            {
                "num_cuenta": cuenta,
                "ok": True,
                "mensaje": "Estudiante agregado",
            }
        )

    return resultados
    

