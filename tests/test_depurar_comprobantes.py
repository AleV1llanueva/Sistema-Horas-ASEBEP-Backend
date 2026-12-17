"""
Pruebas de la depuración de comprobantes tras aprobar una aportación.

Al aprobar, el archivo del comprobante se borra del disco y las rutas en la
base se limpian (quedan en NULL). La aprobación no debe fallar si el archivo
ya no existe. El script de limpieza debe respetar --dry-run.
"""

import importlib.util
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import controllers.aportacion_controller as controlador
from controllers.aportacion_controller import (
    eliminar_comprobante_aportacion,
    revisar_aportacion_controller,
)
from core.security import crear_token
from models import Aportacion, Becario, EstadoAportacion
from routes.aportacion import router as aportacion_router
from utils.database import Base, get_db

CUENTA = "20211000001"


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    sesion = Sesion()
    try:
        yield sesion
    finally:
        sesion.close()
        Base.metadata.drop_all(engine)


@pytest.fixture
def cliente(db, tmp_path, monkeypatch):
    monkeypatch.setattr(controlador, "DIRECTORIO_PROYECTO", tmp_path)

    app = FastAPI()
    app.include_router(aportacion_router)
    app.dependency_overrides[get_db] = lambda: db

    with TestClient(app, raise_server_exceptions=False) as cliente_prueba:
        yield cliente_prueba


def cabecera(rol="Becario", num_cuenta=CUENTA):
    token = crear_token(
        correo=f"{num_cuenta}@unah.hn",
        rol=rol,
        num_cuenta=num_cuenta,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def estados(db):
    pendiente = EstadoAportacion(nombre_estado="Pendiente")
    aprobado = EstadoAportacion(nombre_estado="Aprobado")
    rechazado = EstadoAportacion(nombre_estado="Rechazado")
    db.add_all([pendiente, aprobado, rechazado])
    db.commit()
    return pendiente, aprobado, rechazado


@pytest.fixture
def becario(db):
    becario = Becario(
        num_cuenta=CUENTA,
        anio_inicio=2025,
        mes_inicio=1,
        monto_acumulado=0,
    )
    db.add(becario)
    db.commit()
    return becario


def _crear_comprobante(tmp_path, nombre="comprobante.pdf", contenido=b"%PDF dato"):
    carpeta = tmp_path / controlador.CARPETA_DESTINO
    carpeta.mkdir(parents=True, exist_ok=True)
    archivo = carpeta / nombre
    archivo.write_bytes(contenido)
    return f"{controlador.CARPETA_DESTINO}/{nombre}", archivo


def _aportacion(db, estado, referencia, ruta_pdf=None, ruta_imagen=None):
    aportacion = Aportacion(
        num_cuenta=CUENTA,
        num_referencia=referencia,
        descripcion="pago",
        ruta_pdf=ruta_pdf,
        ruta_imagen=ruta_imagen,
        estado_aportacion_id=estado.id,
    )
    db.add(aportacion)
    db.commit()
    db.refresh(aportacion)
    return aportacion


def test_aprobar_elimina_archivo_y_limpia_rutas(
    db, cliente, tmp_path, estados, becario
):
    pendiente, aprobado, _ = estados
    ruta_pdf, archivo_pdf = _crear_comprobante(tmp_path, "comprobante.pdf")
    ruta_img, archivo_img = _crear_comprobante(tmp_path, "foto.jpg")
    aportacion = _aportacion(
        db, pendiente, "AP-DEP-1", ruta_pdf=ruta_pdf, ruta_imagen=ruta_img
    )

    respuesta = cliente.put(
        f"/aportaciones/{aportacion.id}",
        headers=cabecera("Admin Aportaciones"),
        json={
            "estado": "Aprobado",
            "meses_aprobados": 1,
            "comentario": "Comprobante válido",
        },
    )

    assert respuesta.status_code == 200
    assert not archivo_pdf.exists()
    assert not archivo_img.exists()

    db.expire_all()
    actualizada = db.query(Aportacion).filter(Aportacion.id == aportacion.id).first()
    assert actualizada.ruta_pdf is None
    assert actualizada.ruta_imagen is None
    assert actualizada.estado.nombre_estado == "Aprobado"


def test_aprobar_no_falla_si_el_archivo_ya_no_existe(
    db, cliente, tmp_path, estados, becario
):
    pendiente, _, _ = estados
    ruta_pdf, archivo_pdf = _crear_comprobante(tmp_path, "perdido.pdf")
    archivo_pdf.unlink()  # simula un archivo borrado manualmente
    aportacion = _aportacion(db, pendiente, "AP-DEP-FALTA", ruta_pdf=ruta_pdf)

    respuesta = cliente.put(
        f"/aportaciones/{aportacion.id}",
        headers=cabecera("Admin Aportaciones"),
        json={"estado": "Aprobado", "meses_aprobados": 1, "comentario": "ok"},
    )

    assert respuesta.status_code == 200
    db.expire_all()
    actualizada = db.query(Aportacion).filter(Aportacion.id == aportacion.id).first()
    assert actualizada.ruta_pdf is None


def test_rechazar_no_elimina_el_comprobante(db, cliente, tmp_path, estados):
    pendiente, _, rechazado = estados
    ruta_pdf, archivo_pdf = _crear_comprobante(tmp_path, "revisar.pdf")
    aportacion = _aportacion(db, pendiente, "AP-REC-1", ruta_pdf=ruta_pdf)

    respuesta = cliente.put(
        f"/aportaciones/{aportacion.id}",
        headers=cabecera("Admin Aportaciones"),
        json={"estado": "Rechazado", "meses_aprobados": 0, "comentario": "ilegible"},
    )

    assert respuesta.status_code == 200
    assert archivo_pdf.exists()
    db.expire_all()
    actualizada = db.query(Aportacion).filter(Aportacion.id == aportacion.id).first()
    assert actualizada.ruta_pdf == ruta_pdf


def test_comprobante_de_aprobada_sin_ruta_responde_404(db, cliente, estados):
    _, aprobado, _ = estados
    aportacion = _aportacion(db, aprobado, "AP-SIN-RUTA", ruta_pdf=None)

    respuesta = cliente.get(
        f"/aportaciones/{aportacion.id}/comprobante",
        headers=cabecera("Admin Aportaciones"),
    )

    assert respuesta.status_code == 404
    assert "depurado" in respuesta.json()["detail"].lower()


def test_eliminar_comprobante_no_borra_fuera_de_la_carpeta(
    db, tmp_path, monkeypatch, estados
):
    monkeypatch.setattr(controlador, "DIRECTORIO_PROYECTO", tmp_path)
    _, aprobado, _ = estados
    # Archivo fuera de uploads/aportaciones: no debe eliminarse.
    archivo_ajeno = tmp_path / "ajeno.pdf"
    archivo_ajeno.write_bytes(b"dato")
    aportacion = _aportacion(
        db, aprobado, "AP-AJENO", ruta_pdf=str(archivo_ajeno)
    )

    eliminadas = eliminar_comprobante_aportacion(aportacion)

    assert archivo_ajeno.exists()
    assert eliminadas == []
    assert aportacion.ruta_pdf is None


def _cargar_script():
    ruta = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "limpiar_comprobantes_aprobados.py"
    )
    spec = importlib.util.spec_from_file_location(
        "limpiar_comprobantes_aprobados", ruta
    )
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_dry_run_no_borra_ni_modifica_rutas(
    db, tmp_path, monkeypatch, estados
):
    monkeypatch.setattr(controlador, "DIRECTORIO_PROYECTO", tmp_path)
    _, aprobado, _ = estados
    ruta_pdf, archivo_pdf = _crear_comprobante(
        tmp_path, "aprobada.pdf", contenido=b"%PDF " + b"x" * 100
    )
    aportacion = _aportacion(db, aprobado, "AP-LIMP-1", ruta_pdf=ruta_pdf)

    modulo = _cargar_script()
    codigo = modulo.ejecutar_limpieza(db, dry_run=True)

    assert codigo == 0
    assert archivo_pdf.exists()
    db.expire_all()
    actualizada = db.query(Aportacion).filter(Aportacion.id == aportacion.id).first()
    assert actualizada.ruta_pdf == ruta_pdf


def test_limpieza_real_borra_archivos_y_limpia_rutas(
    db, tmp_path, monkeypatch, estados
):
    monkeypatch.setattr(controlador, "DIRECTORIO_PROYECTO", tmp_path)
    _, aprobado, _ = estados
    ruta_pdf, archivo_pdf = _crear_comprobante(tmp_path, "aprobada.pdf")
    ruta_img, archivo_img = _crear_comprobante(tmp_path, "aprobada.jpg")
    aprobada = _aportacion(
        db, aprobado, "AP-LIMP-2", ruta_pdf=ruta_pdf, ruta_imagen=ruta_img
    )

    # Una pendiente no debe tocarse.
    pendiente = estados[0]
    ruta_pendiente, archivo_pendiente = _crear_comprobante(
        tmp_path, "pendiente.pdf"
    )
    _aportacion(db, pendiente, "AP-LIMP-3", ruta_pdf=ruta_pendiente)

    modulo = _cargar_script()
    codigo = modulo.ejecutar_limpieza(db, dry_run=False)

    assert codigo == 0
    assert not archivo_pdf.exists()
    assert not archivo_img.exists()
    assert archivo_pendiente.exists()

    db.expire_all()
    limpiada = db.query(Aportacion).filter(Aportacion.id == aprobada.id).first()
    assert limpiada.ruta_pdf is None
    assert limpiada.ruta_imagen is None
    assert db.query(Aportacion).filter(Aportacion.id == limpiada.id).first()
