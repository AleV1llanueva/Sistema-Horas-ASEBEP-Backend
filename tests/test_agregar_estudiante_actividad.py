"""
Pruebas del alta retroactiva de estudiantes en actividades finalizadas.

El administrador puede agregar a un becario que no se inscribió a una
actividad ya finalizada; el registro se crea como asistido y acredita
las horas asignadas a la actividad.
"""

from datetime import date, time, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import autorizacion
from models import (
    Actividad,
    Asistencia,
    Becario,
    EstadoAsistencia,
    Usuario,
)
from routes.asistencia import router as asistencia_router
from utils.database import get_db

CUENTA = "20211000001"


def _cliente(db):
    app = FastAPI()
    app.include_router(asistencia_router)
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def _estado_asistencia(db, nombre="Asistió"):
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


def _becario(db, num_cuenta=CUENTA):
    db.add(
        Usuario(
            num_cuenta=num_cuenta,
            primer_nombre="Ana",
            primer_apellido="López",
            correo_institucional=f"{num_cuenta}@unah.hn",
            active=True,
        )
    )
    db.add(
        Becario(
            num_cuenta=num_cuenta,
            periodo_inicio="2025-1",
            anio_inicio=2025,
            mes_inicio=1,
            horas_acumuladas=0,
            monto_acumulado=0,
        )
    )
    db.commit()


def _actividad(db, *, dias=1, horas_asignar=5):
    actividad = Actividad(
        titulo="Jornada ASEBEP",
        descripcion="Actividad de prueba",
        ubicacion="Ciudad Universitaria",
        fecha_actividad=date.today() - timedelta(days=dias),
        hora_inicio=time(8, 0),
        hora_final=time(10, 0),
        horas_asignar=horas_asignar,
        cupos=20,
    )
    db.add(actividad)
    db.commit()
    db.refresh(actividad)
    return actividad


def test_agrega_estudiante_y_acredita_horas(db):
    _estado_asistencia(db)
    _becario(db)
    actividad = _actividad(db, horas_asignar=5)

    respuesta = _cliente(db).post(
        f"/asistencias/actividades/{actividad.id}/estudiantes/{CUENTA}",
        headers=autorizacion("Admin Horas", "20209999999"),
    )

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["horas_registradas"] == 5

    asistencia = (
        db.query(Asistencia)
        .filter(
            Asistencia.actividad_id == actividad.id,
            Asistencia.num_cuenta == CUENTA,
        )
        .one()
    )

    assert asistencia.check_in is True
    assert asistencia.check_out is True
    assert asistencia.horas_registradas == 5


def test_rechaza_actividad_no_finalizada(db):
    _estado_asistencia(db)
    _becario(db)
    # Fecha futura: la actividad todavía no ha terminado.
    actividad = _actividad(db, dias=-1)

    respuesta = _cliente(db).post(
        f"/asistencias/actividades/{actividad.id}/estudiantes/{CUENTA}",
        headers=autorizacion("Admin Horas", "20209999999"),
    )

    assert respuesta.status_code == 400, respuesta.text
    assert "finalizadas" in respuesta.json()["detail"]


def test_rechaza_estudiante_inexistente(db):
    _estado_asistencia(db)
    actividad = _actividad(db)

    respuesta = _cliente(db).post(
        f"/asistencias/actividades/{actividad.id}/estudiantes/{CUENTA}",
        headers=autorizacion("Admin Horas", "20209999999"),
    )

    assert respuesta.status_code == 404, respuesta.text
    assert "no encontrado" in respuesta.json()["detail"].lower()


def test_rechaza_estudiante_ya_inscrito(db):
    estado = _estado_asistencia(db)
    _becario(db)
    actividad = _actividad(db)

    db.add(
        Asistencia(
            actividad_id=actividad.id,
            num_cuenta=CUENTA,
            check_in=False,
            check_out=False,
            estado_asistencia_id=estado.id,
            horas_registradas=0,
        )
    )
    db.commit()

    respuesta = _cliente(db).post(
        f"/asistencias/actividades/{actividad.id}/estudiantes/{CUENTA}",
        headers=autorizacion("Admin Horas", "20209999999"),
    )

    assert respuesta.status_code == 400, respuesta.text
    assert "ya está inscrito" in respuesta.json()["detail"]


def test_exige_rol_administrativo_de_horas(db):
    _estado_asistencia(db)
    _becario(db)
    actividad = _actividad(db)

    respuesta = _cliente(db).post(
        f"/asistencias/actividades/{actividad.id}/estudiantes/{CUENTA}",
        headers=autorizacion("Becario", CUENTA),
    )

    assert respuesta.status_code == 403, respuesta.text
