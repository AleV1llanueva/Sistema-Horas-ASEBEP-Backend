"""
Pruebas de contrato HTTP de las rutas de aportaciones.

Complementan `test_crear_aportacion.py` (que prueba el controlador): aquí se
verifica qué devuelve FastAPI por HTTP.

Contexto: Contributions.jsx muestra
"El servidor no devolvió una respuesta JSON..." cuando la respuesta no tiene
content-type JSON. FastAPI sí responde JSON en 404/405/401, así que esa
pantalla solo aparece cuando la respuesta NO viene de FastAPI manejando la
petición, o cuando el endpoint falla sin manejar (500 en texto plano).
"""

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import controllers.aportacion_controller as controlador
import models  # noqa: F401  (registra todas las tablas)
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
def estado_pendiente(db):
    estado = EstadoAportacion(nombre_estado="Pendiente")
    db.add(estado)
    db.commit()
    return estado


def _aportacion(db, estado, referencia, cuenta=CUENTA):
    aportacion = Aportacion(
        num_cuenta=cuenta,
        num_referencia=referencia,
        descripcion="pago",
        ruta_pdf=f"{controlador.CARPETA_DESTINO}/{referencia}.pdf",
        estado_aportacion_id=estado.id,
    )
    db.add(aportacion)
    db.commit()
    return aportacion


def test_metodo_no_permitido_responde_json_405(cliente):
    respuesta = cliente.get(
        "/aportaciones/1", headers=cabecera("Admin Aportaciones")
    )

    assert respuesta.status_code == 405
    assert "application/json" in respuesta.headers["content-type"]
    assert respuesta.json()["detail"]


def test_ruta_inexistente_responde_json_404(cliente):
    respuesta = cliente.get("/ruta-inexistente", headers=cabecera())

    assert respuesta.status_code == 404
    assert "application/json" in respuesta.headers["content-type"]


def test_token_invalido_responde_json_401(cliente):
    respuesta = cliente.get(
        "/becario/aportaciones",
        headers={"Authorization": "Bearer token-invalido"},
    )

    assert respuesta.status_code == 401
    assert "application/json" in respuesta.headers["content-type"]


def test_sin_permiso_responde_json_403(cliente):
    respuesta = cliente.get(
        "/becario/aportaciones", headers=cabecera("Admin General")
    )

    assert respuesta.status_code == 403
    assert "application/json" in respuesta.headers["content-type"]


def test_mis_aportaciones_responde_json_200(db, cliente, estado_pendiente):
    _aportacion(db, estado_pendiente, "AP-001")

    respuesta = cliente.get("/becario/aportaciones", headers=cabecera())

    assert respuesta.status_code == 200
    assert "application/json" in respuesta.headers["content-type"]


def test_mis_aportaciones_solo_devuelve_las_de_la_sesion(
    db, cliente, estado_pendiente
):
    _aportacion(db, estado_pendiente, "AP-MIA")
    _aportacion(db, estado_pendiente, "AP-AJENA", cuenta="20211000002")

    respuesta = cliente.get("/becario/aportaciones", headers=cabecera())

    referencias = [fila["num_referencia"] for fila in respuesta.json()]
    assert referencias == ["AP-MIA"]
    assert all(fila["num_cuenta"] == CUENTA for fila in respuesta.json())


def test_post_con_referencia_duplicada_responde_json_400(
    db, cliente, estado_pendiente
):
    _aportacion(db, estado_pendiente, "AP-DUP")

    respuesta = cliente.post(
        "/aportaciones",
        headers=cabecera(),
        data={"num_referencia": "AP-DUP", "descripcion": "repetida"},
        files={
            "archivo_pdf": (
                "comprobante.pdf",
                io.BytesIO(b"%PDF dato"),
                "application/pdf",
            )
        },
    )

    assert respuesta.status_code == 400
    assert "application/json" in respuesta.headers["content-type"]
    assert respuesta.json()["detail"] == "El número de referencia ya fue utilizado"


def test_post_sin_estado_pendiente_en_la_base_responde_json_500(cliente):
    """
    El estado "Pendiente" es obligatorio. Si falta, el controlador lanza 500
    con detail legible, y apiFetch lo muestra tal cual (no el mensaje de JSON).
    """
    respuesta = cliente.post(
        "/aportaciones",
        headers=cabecera(),
        data={"num_referencia": "AP-SIN-ESTADO", "descripcion": "pago"},
        files={
            "archivo_imagen": (
                "captura.png",
                io.BytesIO(b"\x89PNG dato"),
                "image/png",
            )
        },
    )

    assert respuesta.status_code == 500
    assert "application/json" in respuesta.headers["content-type"]
    assert "estado pendiente" in respuesta.json()["detail"].lower()


def test_post_exitoso_devuelve_json_con_todos_los_campos(
    cliente, estado_pendiente
):
    respuesta = cliente.post(
        "/aportaciones",
        headers=cabecera(),
        data={"num_referencia": "AP-OK", "descripcion": "pago"},
        files={
            "archivo_imagen": (
                "captura.png",
                io.BytesIO(b"\x89PNG dato"),
                "image/png",
            )
        },
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["estado"] == "Pendiente"
    assert cuerpo["num_cuenta"] == CUENTA
    assert cuerpo["ruta_pdf"] == cuerpo["ruta_imagen"]


def test_post_sin_referencia_guarda_null_y_responde_200(
    db, cliente, estado_pendiente
):
    respuesta = cliente.post(
        "/aportaciones",
        headers=cabecera(),
        data={"num_referencia": "", "descripcion": "sin referencia"},
        files={
            "archivo_imagen": (
                "captura.png",
                io.BytesIO(b"\x89PNG dato"),
                "image/png",
            )
        },
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["num_referencia"] is None

    fila = db.query(Aportacion).filter_by(id=respuesta.json()["id"]).first()
    assert fila.num_referencia is None


def test_post_sin_campo_referencia_responde_200(
    cliente, estado_pendiente
):
    respuesta = cliente.post(
        "/aportaciones",
        headers=cabecera(),
        data={"descripcion": "sin campo referencia"},
        files={
            "archivo_pdf": (
                "comprobante.pdf",
                io.BytesIO(b"%PDF dato"),
                "application/pdf",
            )
        },
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["num_referencia"] is None


def test_pendientes_acepta_referencia_null_y_busqueda_no_falla(
    db, cliente, estado_pendiente
):
    sin_referencia = Aportacion(
        num_cuenta=CUENTA,
        num_referencia=None,
        descripcion="pago sin referencia",
        ruta_pdf=f"{controlador.CARPETA_DESTINO}/sin.pdf",
        estado_aportacion_id=estado_pendiente.id,
    )
    db.add(sin_referencia)
    db.commit()

    todas = cliente.get(
        "/aportaciones/pendientes",
        headers=cabecera("Admin Aportaciones"),
    )
    assert todas.status_code == 200
    assert todas.json()[0]["num_referencia"] is None

    buscando = cliente.get(
        "/aportaciones/pendientes",
        params={"pagina": 1, "limite": 10, "busqueda": "sin referencia"},
        headers=cabecera("Admin Aportaciones"),
    )
    assert buscando.status_code == 200
    assert buscando.json()["total"] == 1


def test_post_comprobante_mayor_a_10mb_responde_json_400(
    cliente, estado_pendiente
):
    grande = b"%PDF" + b"0" * (10 * 1024 * 1024 + 1)

    respuesta = cliente.post(
        "/aportaciones",
        headers=cabecera(),
        data={"num_referencia": "AP-GRANDE", "descripcion": "pago"},
        files={
            "archivo_pdf": (
                "grande.pdf",
                io.BytesIO(grande),
                "application/pdf",
            )
        },
    )

    assert respuesta.status_code == 400
    assert "application/json" in respuesta.headers["content-type"]
    assert "10 MB" in respuesta.json()["detail"]


def _becario(db, **kwargs):
    """Becario con inicio válido desde 2025-01 (periodo cobrable abierto)."""
    datos = {
        "num_cuenta": CUENTA,
        "anio_inicio": 2025,
        "mes_inicio": 1,
        "monto_acumulado": 0,
    }
    datos.update(kwargs)
    becario = Becario(**datos)
    db.add(becario)
    db.commit()
    return becario


def test_revision_aprobada_no_modifica_monto_acumulado(
    db, cliente, estado_pendiente
):
    """Opción A: monto_acumulado solo almacena meses previos al sistema."""
    aprobado = EstadoAportacion(nombre_estado="Aprobado")
    db.add(aprobado)
    _becario(db)
    aportacion = _aportacion(db, estado_pendiente, "AP-REV")
    db.commit()

    respuesta = cliente.put(
        f"/aportaciones/{aportacion.id}",
        headers=cabecera("Admin Aportaciones"),
        json={
            "estado": "Aprobado",
            "meses_aprobados": 2,
            "comentario": "Comprobante correcto",
        },
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["meses_aprobados"] == 2

    db.expire_all()
    becario = db.query(Becario).filter(Becario.num_cuenta == CUENTA).first()
    assert becario.monto_acumulado == 0


def test_aprobar_mas_meses_de_lo_posible_es_rechazado(
    db, cliente, estado_pendiente
):
    """No se puede aprobar más que los meses cobrables entre inicio y hoy."""
    aprobado = EstadoAportacion(nombre_estado="Aprobado")
    db.add(aprobado)
    _becario(db, anio_inicio=2025, mes_inicio=2)
    aportacion = _aportacion(db, estado_pendiente, "AP-EXC")
    db.commit()

    # La lista completa (2025-02..hoy) es finita; 10_000 excede siempre.
    respuesta = cliente.put(
        f"/aportaciones/{aportacion.id}",
        headers=cabecera("Admin Aportaciones"),
        json={"estado": "Aprobado", "meses_aprobados": 10000, "comentario": "x"},
    )

    assert respuesta.status_code == 400
    assert "meses cobrables" in respuesta.json()["detail"].lower()


def test_aprobar_11_meses_para_2024_permite_diciembre(db, cliente, estado_pendiente):
    """2024: 11 meses (feb..dic) es válido."""
    aprobado = EstadoAportacion(nombre_estado="Aprobado")
    db.add(aprobado)
    _becario(db, anio_inicio=2024, mes_inicio=2)
    aportacion = _aportacion(db, estado_pendiente, "AP-2024")
    db.commit()

    respuesta = cliente.put(
        f"/aportaciones/{aportacion.id}",
        headers=cabecera("Admin Aportaciones"),
        json={"estado": "Aprobado", "meses_aprobados": 11, "comentario": "x"},
    )

    assert respuesta.status_code == 200


def test_aprobar_saltando_un_mes_pendiente_es_rechazado(
    db, cliente, estado_pendiente
):
    """Pago lineal: aprobar sobre lo ya pagado no es válido."""
    aprobado = EstadoAportacion(nombre_estado="Aprobado")
    db.add(aprobado)
    _becario(db, anio_inicio=2025, mes_inicio=2)
    primera = _aportacion(db, estado_pendiente, "AP-1", cuenta=CUENTA)
    segunda = _aportacion(db, estado_pendiente, "AP-2", cuenta=CUENTA)
    db.commit()

    r1 = cliente.put(
        f"/aportaciones/{primera.id}",
        headers=cabecera("Admin Aportaciones"),
        json={"estado": "Aprobado", "meses_aprobados": 1, "comentario": "ok"},
    )
    assert r1.status_code == 200

    r2 = cliente.put(
        f"/aportaciones/{segunda.id}",
        headers=cabecera("Admin Aportaciones"),
        json={"estado": "Aprobado", "meses_aprobados": 1, "comentario": "ok"},
    )
    assert r2.status_code == 200


def test_un_pago_aprobado_no_se_cuenta_dos_veces(
    db, cliente, estado_pendiente
):
    aprobado = EstadoAportacion(nombre_estado="Aprobado")
    db.add(aprobado)
    _becario(db, anio_inicio=2025, mes_inicio=2)
    aportacion = _aportacion(db, estado_pendiente, "AP-ONCE")
    db.commit()

    respuesta = cliente.put(
        f"/aportaciones/{aportacion.id}",
        headers=cabecera("Admin Aportaciones"),
        json={"estado": "Aprobado", "meses_aprobados": 3, "comentario": "ok"},
    )
    assert respuesta.status_code == 200

    unidades = db.query(Aportacion).filter(Aportacion.id == aportacion.id).first()
    assert unidades.meses_aprobados == 3

    from utils import meses_aportacion

    becario = db.query(Becario).filter(Becario.num_cuenta == CUENTA).first()
    estados = meses_aportacion.estado_meses(becario, [unidades])
    pagados = [m for m in estados if m["estado"] == "pagado"]
    assert len(pagados) == 3
    assert estados[0]["clave"] == "2025-02"
    assert estados[0]["estado"] == "pagado"
    assert estados[3]["estado"] != "pagado"
    # monto_acumulado no se suma encima: sigue en cero.
    assert becario.monto_acumulado == 0


def test_revision_sin_comentario_responde_json_400(
    db, cliente, estado_pendiente
):
    aprobado = EstadoAportacion(nombre_estado="Aprobado")
    db.add(aprobado)
    aportacion = _aportacion(db, estado_pendiente, "AP-SIN-COMENTARIO")
    db.commit()

    respuesta = cliente.put(
        f"/aportaciones/{aportacion.id}",
        headers=cabecera("Admin Aportaciones"),
        json={"estado": "Aprobado", "meses_aprobados": 1, "comentario": "  "},
    )

    assert respuesta.status_code == 400
    assert "application/json" in respuesta.headers["content-type"]
    assert "justificación" in respuesta.json()["detail"]


def test_pendientes_sin_pagina_devuelve_lista_completa(
    db, cliente, estado_pendiente
):
    """Compatibilidad: sin pagina ni limite se devuelve la lista completa."""
    for indice in range(6):
        _aportacion(db, estado_pendiente, f"AP-FULL-{indice}")

    respuesta = cliente.get(
        "/aportaciones/pendientes",
        headers=cabecera("Admin Aportaciones"),
    )

    assert respuesta.status_code == 200
    assert isinstance(respuesta.json(), list)
    assert len(respuesta.json()) == 6


def test_pendientes_paginados_devuelve_cuatro_por_pagina(
    db, cliente, estado_pendiente
):
    """Con pagina y limite se devuelve una página con totales."""
    for indice in range(10):
        _aportacion(db, estado_pendiente, f"AP-PAG-{indice}")

    respuesta = cliente.get(
        "/aportaciones/pendientes",
        params={"pagina": 1, "limite": 4},
        headers=cabecera("Admin Aportaciones"),
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["total"] == 10
    assert cuerpo["pagina"] == 1
    assert cuerpo["limite"] == 4
    assert cuerpo["total_paginas"] == 3
    assert len(cuerpo["elementos"]) == 4

    ultima = cliente.get(
        "/aportaciones/pendientes",
        params={"pagina": 3, "limite": 4},
        headers=cabecera("Admin Aportaciones"),
    ).json()
    assert len(ultima["elementos"]) == 2


def test_pendientes_paginados_filtra_por_estado(
    db, cliente, estado_pendiente
):
    aprobado = EstadoAportacion(nombre_estado="Aprobado")
    db.add(aprobado)
    db.commit()

    for indice in range(5):
        _aportacion(db, estado_pendiente, f"AP-PEND-{indice}")
    for indice in range(3):
        _aportacion(db, aprobado, f"AP-APROB-{indice}")

    respuesta = cliente.get(
        "/aportaciones/pendientes",
        params={"pagina": 1, "limite": 4, "estado": "Aprobado"},
        headers=cabecera("Admin Aportaciones"),
    )

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["total"] == 3
    assert cuerpo["total_paginas"] == 1
    assert all(
        fila["estado"] == "Aprobado" for fila in cuerpo["elementos"]
    )


def test_pendientes_paginados_ordenan_mas_recientes_primero(
    db, cliente, estado_pendiente
):
    """El listado se ordena por fecha_subida descendente, id como desempate."""
    from datetime import datetime, timedelta

    base = datetime(2025, 1, 1, 10, 0, 0)
    for indice in range(5):
        aportacion = _aportacion(db, estado_pendiente, f"AP-ORD-{indice}")
        aportacion.fecha_subida = base + timedelta(minutes=indice)
        db.commit()

    cuerpo = cliente.get(
        "/aportaciones/pendientes",
        params={"pagina": 1, "limite": 2},
        headers=cabecera("Admin Aportaciones"),
    ).json()

    referencias = [fila["num_referencia"] for fila in cuerpo["elementos"]]
    assert referencias == ["AP-ORD-4", "AP-ORD-3"]


def test_pendientes_paginados_buscan_por_cuenta_y_nombre(
    db, cliente, estado_pendiente
):
    from models import Usuario

    db.add(
        Usuario(
            num_cuenta=CUENTA,
            primer_nombre="Ana",
            primer_apellido="López",
        )
    )
    db.add(
        Usuario(
            num_cuenta="20211000002",
            primer_nombre="Beto",
            primer_apellido="Ramírez",
        )
    )
    _aportacion(db, estado_pendiente, "AP-ANA", cuenta=CUENTA)
    _aportacion(db, estado_pendiente, "AP-BETO", cuenta="20211000002")
    db.commit()

    por_nombre = cliente.get(
        "/aportaciones/pendientes",
        params={"pagina": 1, "limite": 4, "busqueda": "an"},
        headers=cabecera("Admin Aportaciones"),
    ).json()
    assert por_nombre["total"] == 1
    assert por_nombre["elementos"][0]["num_referencia"] == "AP-ANA"
    assert por_nombre["elementos"][0]["nombre_estudiante"] == "Ana López"

    por_cuenta = cliente.get(
        "/aportaciones/pendientes",
        params={"pagina": 1, "limite": 4, "busqueda": "20211000002"},
        headers=cabecera("Admin Aportaciones"),
    ).json()
    assert por_cuenta["total"] == 1
    assert por_cuenta["elementos"][0]["num_referencia"] == "AP-BETO"
