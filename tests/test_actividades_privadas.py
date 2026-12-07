"""Pruebas de actividades privadas, filtros por carrera y acceso."""

from datetime import date, time, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import autorizacion
from models import (
    Actividad,
    ActividadCarrera,
    Asistencia,
    Becario,
    Carrera,
    EstadoActividad,
    EstadoAsistencia,
    Usuario,
)
from routes.actividad import router as actividad_router
from routes.asistencia import router as asistencia_router
from routes.carrera import router as carrera_router
from utils.acceso_actividad import (
    generar_token_acceso,
    hash_llave,
    verificar_llave,
)
from utils.qr import generar_qr_url
from utils.database import Base, get_db

CUENTA = "20211000001"
OTRA_CUENTA = "20211000002"
ADMIN = "20209999999"


def _cliente(db):
    _estado_actividad(db, "Programada")
    _estado_asistencia(db, "Inscrito")
    app = FastAPI()
    app.include_router(actividad_router)
    app.include_router(asistencia_router)
    app.include_router(carrera_router)
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def _estado_actividad(db, nombre="Programada"):
    estado = (
        db.query(EstadoActividad)
        .filter(EstadoActividad.nombre_estado == nombre)
        .first()
    )
    if not estado:
        estado = EstadoActividad(nombre_estado=nombre)
        db.add(estado)
        db.commit()
    return estado


def _estado_asistencia(db, nombre="Inscrito"):
    estado = (
        db.query(EstadoAsistencia)
        .filter(EstadoAsistencia.nombre_estado == nombre)
        .first()
    )
    if not estado:
        estado = EstadoAsistencia(nombre_estado=nombre)
        db.add(estado)
        db.commit()
    return estado


def _carrera(db, nombre="Medicina"):
    carrera = Carrera(nombre_carrera=nombre)
    db.add(carrera)
    db.commit()
    db.refresh(carrera)
    return carrera


def _estudiante(db, cuenta=CUENTA, carrera_id=None):
    db.add(
        Usuario(
            num_cuenta=cuenta,
            primer_nombre="Ana",
            primer_apellido="López",
            correo_institucional=f"{cuenta}@unah.hn",
            carrera_id=carrera_id,
            active=True,
        )
    )
    db.add(
        Becario(
            num_cuenta=cuenta,
            periodo_inicio="2025-1",
            anio_inicio=2025,
            mes_inicio=1,
            horas_acumuladas=0,
            monto_acumulado=0,
        )
    )
    db.commit()


def _actividad(
    db,
    *,
    es_privada=False,
    token_acceso=None,
    llave=None,
    carreras=None,
    cupos=20,
    dias=1,
    horas_asignar=4,
):
    estado = _estado_actividad(db)
    fecha = date.today() + timedelta(days=dias)
    actividad = Actividad(
        titulo="Jornada",
        descripcion="Prueba",
        ubicacion="UNAH",
        fecha_actividad=fecha,
        hora_inicio=time(8, 0),
        hora_final=time(10, 0),
        horas_asignar=horas_asignar,
        cupos=cupos,
        estado_actividad_id=estado.id,
        es_privada=es_privada,
        token_acceso=token_acceso,
        llave_acceso_hash=hash_llave(llave) if llave else None,
    )
    db.add(actividad)
    db.commit()
    db.refresh(actividad)

    for carrera in carreras or []:
        db.add(
            ActividadCarrera(
                actividad_id=actividad.id,
                carrera_id=carrera.id,
            )
        )
    db.commit()
    db.refresh(actividad)
    return actividad


def _inscripcion(db, actividad_id, cuenta=CUENTA):
    estado = _estado_asistencia(db, "Inscrito")
    db.add(
        Asistencia(
            actividad_id=actividad_id,
            num_cuenta=cuenta,
            check_in=False,
            check_out=False,
            estado_asistencia_id=estado.id,
            horas_registradas=0,
        )
    )
    db.commit()


def _payload(**extra):
    return {
        "titulo": "Jornada privada",
        "descripcion": "Solo medicina",
        "ubicacion": "UNAH",
        "fecha_actividad": str(date.today() + timedelta(days=10)),
        "horas_asignar": 4,
        "hora_inicio": "08:00",
        "hora_final": "10:00",
        "cupos": 20,
        **extra,
    }


def test_modelo_actividad_publica_por_defecto_y_carreras(db):
    carrera = _carrera(db)
    actividad = _actividad(db, carreras=[carrera])

    assert actividad.es_privada is False
    assert actividad.token_acceso is None
    assert actividad.llave_acceso_hash is None
    assert [c.nombre_carrera for c in actividad.carreras] == ["Medicina"]
    assert "actividades_carreras" in Base.metadata.tables


def test_utilidades_de_llave_token_y_qr(monkeypatch):
    guardado = hash_llave("medicina-2026")

    assert guardado == hash_llave("medicina-2026")
    assert "medicina-2026" not in guardado
    assert verificar_llave("medicina-2026", guardado) is True
    assert verificar_llave("otra", guardado) is False
    assert verificar_llave("x", None) is False
    assert len(generar_token_acceso()) >= 32
    assert generar_qr_url("https://app.test/actividades/unirse?token=x").startswith(
        b"\x89PNG"
    )


def test_crear_privada_genera_token_y_guarda_llave_hasheada(db):
    _carrera(db)
    respuesta = _cliente(db).post(
        "/actividades",
        json=_payload(
            es_privada=True,
            carreras=[1],
            llave_acceso="medicina-2026",
        ),
        headers=autorizacion("Admin General", ADMIN),
    )

    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert cuerpo["es_privada"] is True
    assert cuerpo["carreras"] == [1]
    assert cuerpo["tiene_llave"] is True
    assert cuerpo["token_acceso"]

    actividad = db.query(Actividad).one()
    assert actividad.llave_acceso_hash != "medicina-2026"


def test_editar_conserva_llave_y_luego_la_elimina(db):
    creada = _cliente(db).post(
        "/actividades",
        json=_payload(es_privada=True, llave_acceso="medicina-2026"),
        headers=autorizacion("Admin General", ADMIN),
    ).json()

    conservada = _cliente(db).put(
        f"/actividades/{creada['id']}",
        json=_payload(es_privada=True),
        headers=autorizacion("Admin General", ADMIN),
    )
    assert conservada.status_code == 200, conservada.text
    actividad = db.query(Actividad).filter_by(id=creada["id"]).one()
    assert actividad.llave_acceso_hash is not None
    assert actividad.token_acceso is not None

    eliminada = _cliente(db).put(
        f"/actividades/{creada['id']}",
        json=_payload(es_privada=True, llave_acceso=""),
        headers=autorizacion("Admin General", ADMIN),
    )
    assert eliminada.status_code == 200, eliminada.text
    db.refresh(actividad)
    assert actividad.llave_acceso_hash is None


def test_pasar_a_publica_limpia_token_y_llave(db):
    creada = _cliente(db).post(
        "/actividades",
        json=_payload(es_privada=True, llave_acceso="medicina-2026"),
        headers=autorizacion("Admin General", ADMIN),
    ).json()

    respuesta = _cliente(db).put(
        f"/actividades/{creada['id']}",
        json=_payload(es_privada=False),
        headers=autorizacion("Admin General", ADMIN),
    )

    assert respuesta.status_code == 200, respuesta.text
    actividad = db.query(Actividad).filter_by(id=creada["id"]).one()
    assert actividad.token_acceso is None
    assert actividad.llave_acceso_hash is None


def test_becario_no_ve_privada_sin_invitacion_y_si_la_ve_inscrito(db):
    carrera = _carrera(db)
    _estudiante(db, CUENTA, carrera.id)
    actividad = _actividad(db, es_privada=True)

    sin_ver = _cliente(db).get(
        "/actividades",
        headers=autorizacion("Becario", CUENTA),
    )
    assert [a["id"] for a in sin_ver.json()] == []

    _inscripcion(db, actividad.id)
    con_ver = _cliente(db).get(
        "/actividades",
        headers=autorizacion("Becario", CUENTA),
    )
    assert [a["id"] for a in con_ver.json()] == [actividad.id]


def test_publica_filtrada_por_carrera(db):
    medicina = _carrera(db, "Medicina")
    derecho = _carrera(db, "Derecho")
    _estudiante(db, CUENTA, derecho.id)
    _estudiante(db, OTRA_CUENTA, medicina.id)
    actividad = _actividad(db, carreras=[medicina])

    ajena = _cliente(db).get(
        "/actividades", headers=autorizacion("Becario", CUENTA)
    )
    propia = _cliente(db).get(
        "/actividades", headers=autorizacion("Becario", OTRA_CUENTA)
    )

    assert ajena.json() == []
    assert [a["id"] for a in propia.json()] == [actividad.id]


def test_administrador_ve_todas_las_actividades(db):
    _actividad(db, es_privada=True)

    respuesta = _cliente(db).get(
        "/actividades", headers=autorizacion("Admin General", ADMIN)
    )

    assert len(respuesta.json()) == 1


def test_endpoint_viejo_rechaza_privada_y_carrera(db):
    medicina = _carrera(db, "Medicina")
    derecho = _carrera(db, "Derecho")
    _estudiante(db, CUENTA, derecho.id)

    privada = _actividad(db, es_privada=True)
    respuesta_privada = _cliente(db).post(
        f"/asistencias/actividades/{privada.id}",
        headers=autorizacion("Becario", CUENTA),
    )
    assert respuesta_privada.status_code == 403

    publica = _actividad(db, carreras=[medicina])
    respuesta_carrera = _cliente(db).post(
        f"/asistencias/actividades/{publica.id}",
        headers=autorizacion("Becario", CUENTA),
    )
    assert respuesta_carrera.status_code == 403
    assert db.query(Asistencia).count() == 0


def test_endpoint_viejo_permite_carrera_correcta(db):
    medicina = _carrera(db, "Medicina")
    _estudiante(db, CUENTA, medicina.id)
    actividad = _actividad(db, carreras=[medicina])

    respuesta = _cliente(db).post(
        f"/asistencias/actividades/{actividad.id}",
        headers=autorizacion("Becario", CUENTA),
    )

    assert respuesta.status_code == 200, respuesta.text
    assert db.query(Asistencia).count() == 1


def test_unirse_con_token_y_con_llave(db):
    _estudiante(db, CUENTA, None)
    _estudiante(db, OTRA_CUENTA, None)
    por_token = _actividad(db, es_privada=True, token_acceso="t0ken")
    por_llave = _actividad(db, es_privada=True, llave="clave")

    token = _cliente(db).post(
        f"/asistencias/actividades/{por_token.id}/unirse",
        json={"token": "t0ken"},
        headers=autorizacion("Becario", CUENTA),
    )
    llave = _cliente(db).post(
        "/asistencias/unirse",
        json={"llave": "clave"},
        headers=autorizacion("Becario", OTRA_CUENTA),
    )

    assert token.status_code == 200, token.text
    assert llave.status_code == 200, llave.text
    assert db.query(Asistencia).count() == 2


def test_llave_invalida_no_revela_actividad(db):
    _estudiante(db, CUENTA, None)
    _actividad(db, es_privada=True, llave="clave")

    respuesta = _cliente(db).post(
        "/asistencias/unirse",
        json={"llave": "incorrecta"},
        headers=autorizacion("Becario", CUENTA),
    )

    assert respuesta.status_code == 404
    assert respuesta.json()["detail"] == "Llave de acceso inválida"


def test_unirse_rechaza_carrera_cupos_y_finalizada(db):
    medicina = _carrera(db, "Medicina")
    derecho = _carrera(db, "Derecho")
    _estudiante(db, CUENTA, derecho.id)

    por_carrera = _actividad(
        db,
        es_privada=True,
        token_acceso="carrera",
        carreras=[medicina],
    )
    r_carrera = _cliente(db).post(
        f"/asistencias/actividades/{por_carrera.id}/unirse",
        json={"token": "carrera"},
        headers=autorizacion("Becario", CUENTA),
    )
    assert r_carrera.status_code == 403

    llena = _actividad(db, es_privada=True, token_acceso="llena", cupos=1)
    _inscripcion(db, llena.id, OTRA_CUENTA)
    r_llena = _cliente(db).post(
        f"/asistencias/actividades/{llena.id}/unirse",
        json={"token": "llena"},
        headers=autorizacion("Becario", CUENTA),
    )
    assert r_llena.status_code == 400

    finalizada = _actividad(
        db, es_privada=True, token_acceso="fin", dias=-2
    )
    r_fin = _cliente(db).post(
        f"/asistencias/actividades/{finalizada.id}/unirse",
        json={"token": "fin"},
        headers=autorizacion("Becario", CUENTA),
    )
    assert r_fin.status_code == 400


def test_vista_previa_por_enlace(db):
    _estudiante(db, CUENTA, None)
    actividad = _actividad(db, es_privada=True, token_acceso="t0ken")

    respuesta = _cliente(db).get(
        "/actividades/acceso",
        params={"token": "t0ken"},
        headers=autorizacion("Becario", CUENTA),
    )

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["puede_unirse"] is True
    assert respuesta.json()["motivo"] is None

    _inscripcion(db, actividad.id, CUENTA)
    repetida = _cliente(db).get(
        "/actividades/acceso",
        params={"token": "t0ken"},
        headers=autorizacion("Becario", CUENTA),
    )
    assert repetida.json()["motivo"] == "ya_inscrito"


def test_agregar_invitados_reporta_por_estudiante(db):
    _estudiante(db, CUENTA, None)
    actividad = _actividad(db, es_privada=True, cupos=1)

    respuesta = _cliente(db).post(
        f"/asistencias/actividades/{actividad.id}/invitados",
        json={"num_cuentas": [CUENTA, OTRA_CUENTA, CUENTA]},
        headers=autorizacion("Admin General", ADMIN),
    )

    assert respuesta.status_code == 200, respuesta.text
    resultados = respuesta.json()
    assert [r["ok"] for r in resultados] == [True, False, False]
    assert db.query(Asistencia).count() == 1


def test_qr_de_acceso_y_catalogo_para_admin_horas(db):
    _carrera(db)
    actividad = _actividad(db, es_privada=True, token_acceso="t0ken")

    qr = _cliente(db).get(
        f"/actividades/{actividad.id}/qr-acceso",
        headers=autorizacion("Admin General", ADMIN),
    )
    assert qr.status_code == 200
    assert qr.headers["content-type"] == "image/png"
    assert qr.content.startswith(b"\x89PNG")

    prohibido = _cliente(db).get(
        f"/actividades/{actividad.id}/qr-acceso",
        headers=autorizacion("Becario", CUENTA),
    )
    assert prohibido.status_code == 403

    catalogo = _cliente(db).get(
        "/carreras/catalogo",
        headers=autorizacion("Admin Horas", ADMIN),
    )
    assert catalogo.status_code == 200
