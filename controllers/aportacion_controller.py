import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from models.aportacion import Aportacion
from models.estado_aportación import EstadoAportacion
from models.becario import Becario
from models.usuario import Usuario
from utils import meses_aportacion


CARPETA_DESTINO = "uploads/aportaciones"

# Carpeta base del proyecto. Las rutas guardadas en la base son relativas
# a ella (uploads/aportaciones/...), sin importar el directorio de trabajo.
DIRECTORIO_PROYECTO = Path(__file__).resolve().parents[1]

# Tipos de comprobante aceptados, mapeados a su tipo MIME y a los tipos
# que el navegador puede reportar para esa misma extensión.
TIPOS_PDF = {
    ".pdf": ("application/pdf", {"application/pdf", "application/x-pdf"}),
}

TIPOS_IMAGEN = {
    ".jpg": ("image/jpeg", {"image/jpeg", "image/jpg", "image/pjpeg"}),
    ".jpeg": ("image/jpeg", {"image/jpeg", "image/jpg", "image/pjpeg"}),
    ".png": ("image/png", {"image/png", "image/x-png"}),
    ".webp": ("image/webp", {"image/webp"}),
}

EXTENSIONES_PDF = tuple(TIPOS_PDF)
EXTENSIONES_IMAGEN = tuple(TIPOS_IMAGEN)
EXTENSIONES_COMPROBANTE = EXTENSIONES_PDF + EXTENSIONES_IMAGEN

# Tamaño máximo del comprobante: 10 MB.
MAX_TAMANO_COMPROBANTE = 10 * 1024 * 1024

TIPOS_MIME_POR_EXTENSION = {
    extension: mime
    for extension, (mime, _) in {**TIPOS_PDF, **TIPOS_IMAGEN}.items()
}


def _validar_comprobante(archivo: UploadFile, tipo_esperado: str) -> str:
    """
    Valida extensión y tipo MIME del archivo y devuelve su extensión.

    Antes esta lógica vivía en la primera línea del controlador y reventaba
    con 500 cuando el navegador no enviaba el nombre del archivo.
    """
    nombre = (archivo.filename or "").strip()
    if not nombre:
        raise HTTPException(
            status_code=400,
            detail="El archivo enviado no tiene un nombre válido",
        )

    extension = os.path.splitext(nombre)[1].lower()
    permitidas = EXTENSIONES_PDF if tipo_esperado == "pdf" else EXTENSIONES_IMAGEN

    if extension not in permitidas:
        esperado = "PDF" if tipo_esperado == "pdf" else "JPG, PNG o WEBP"
        raise HTTPException(
            status_code=400,
            detail=f"El comprobante debe ser un archivo {esperado}",
        )

    tipos = {**TIPOS_PDF, **TIPOS_IMAGEN}
    _, mimes_validos = tipos[extension]
    mime = (archivo.content_type or "").strip().lower()

    # Algunos navegadores envían el tipo vacío; en ese caso se conserva la
    # validación por extensión. Si envían un tipo, debe corresponder.
    if mime and mime not in mimes_validos:
        raise HTTPException(
            status_code=400,
            detail="El tipo del archivo enviado no corresponde a su extensión",
        )

    _validar_tamano_comprobante(archivo)

    return extension


def _validar_tamano_comprobante(archivo: UploadFile) -> None:
    """Rechaza comprobantes que superen el máximo permitido (10 MB)."""
    tamano = None

    try:
        archivo.file.seek(0, os.SEEK_END)
        tamano = archivo.file.tell()
        archivo.file.seek(0)
    except (AttributeError, OSError, ValueError):
        # Si el stream no permite medir, se continúa; el archivo se
        # guarda igual y la validación de tamaño no bloquea casos raros.
        return

    if tamano is not None and tamano > MAX_TAMANO_COMPROBANTE:
        raise HTTPException(
            status_code=400,
            detail="El comprobante no puede superar los 10 MB",
        )


def _guardar_comprobante(
    archivo: UploadFile,
    extension: str,
    num_cuenta: str,
    num_referencia: str,
) -> str:
    """Guarda el archivo en la carpeta destino y devuelve su ruta relativa."""
    carpeta = os.path.join(str(DIRECTORIO_PROYECTO), CARPETA_DESTINO)

    try:
        os.makedirs(carpeta, exist_ok=True)
    except OSError as error:
        print(f"No se pudo crear la carpeta de comprobantes: {error}")
        raise HTTPException(
            status_code=500,
            detail="Error al preparar la carpeta de comprobantes en el servidor",
        )

    # El número de referencia lo envía el cliente: se sanea antes de usarlo
    # como parte de un nombre de archivo para evitar rutas arbitrarias.
    nombre_archivo = (
        f"{_sanear_segmento(num_cuenta)}_{_sanear_segmento(num_referencia)}"
        f"_{_sanear_segmento(os.path.basename(archivo.filename or ''))}"
    )
    ruta_relativa = f"{CARPETA_DESTINO}/{nombre_archivo}"
    ruta_absoluta = os.path.join(carpeta, nombre_archivo)

    if not os.path.commonpath([carpeta, os.path.abspath(ruta_absoluta)]) == carpeta:
        raise HTTPException(
            status_code=400,
            detail="El nombre del archivo no es válido",
        )

    try:
        with open(ruta_absoluta, "wb") as buffer:
            shutil.copyfileobj(archivo.file, buffer)
    except OSError as error:
        # No dejar archivos a medias si la copia se cortó.
        if os.path.isfile(ruta_absoluta):
            os.remove(ruta_absoluta)
        print(f"No se pudo guardar el comprobante: {error}")
        raise HTTPException(
            status_code=500,
            detail="Error al guardar el comprobante en el servidor",
        )

    return ruta_relativa


def _sanear_segmento(texto: str) -> str:
    """Quita separadores de ruta y caracteres problemáticos de un nombre."""
    limpio = re.sub(r"[^A-Za-z0-9._-]", "_", (texto or "").strip())
    return limpio.lstrip(".") or "archivo"


def crear_aportacion_controller(
    num_cuenta: str,
    num_referencia: str,
    archivo_pdf: UploadFile | None,
    archivo_imagen: UploadFile | None,
    descripcion: str,
    db: Session,
):
    # El número de referencia es opcional: si viene vacío se guarda NULL
    # para no romper la restricción UNIQUE con strings vacíos repetidos.
    num_referencia = (num_referencia or "").strip() or None

    if not archivo_pdf and not archivo_imagen:
        raise HTTPException(
            status_code=400,
            detail="Debe adjuntar el comprobante en PDF o en imagen",
        )

    extension_pdf = (
        _validar_comprobante(archivo_pdf, "pdf") if archivo_pdf else None
    )
    extension_imagen = (
        _validar_comprobante(archivo_imagen, "imagen") if archivo_imagen else None
    )

    if num_referencia:
        existente = (
            db.query(Aportacion)
            .filter(Aportacion.num_referencia == num_referencia)
            .first()
        )
        if existente:
            raise HTTPException(
                status_code=400,
                detail="El número de referencia ya fue utilizado",
            )

    estado_pendiente = db.query(EstadoAportacion).filter(EstadoAportacion.nombre_estado == "Pendiente").first()
    if not estado_pendiente:
        raise HTTPException(
            status_code=500,
            detail="El estado pendiente no está configurado en la base de datos"
        )

    rutas_guardadas: list[str] = []
    ruta_pdf: str | None = None
    ruta_imagen: str | None = None
    try:
        referencia_archivo = num_referencia or "sin-referencia"

        if archivo_pdf and extension_pdf:
            ruta_pdf = _guardar_comprobante(
                archivo_pdf, extension_pdf, num_cuenta, referencia_archivo
            )
            rutas_guardadas.append(ruta_pdf)

        if archivo_imagen and extension_imagen:
            ruta_imagen = _guardar_comprobante(
                archivo_imagen, extension_imagen, num_cuenta, referencia_archivo
            )
            rutas_guardadas.append(ruta_imagen)

        nueva_aportacion = Aportacion(
            num_cuenta=num_cuenta,
            num_referencia=num_referencia,
            descripcion=descripcion,
            # La columna es obligatoria: si no vino PDF, la imagen hace de
            # comprobante principal y ruta_pdf apunta a ella.
            ruta_pdf=ruta_pdf or ruta_imagen,
            ruta_imagen=ruta_imagen,
            estado_aportacion_id=estado_pendiente.id,
        )

        db.add(nueva_aportacion)
        db.commit()
    except IntegrityError:
        db.rollback()
        _eliminar_archivos(rutas_guardadas)
        raise HTTPException(
            status_code=400,
            detail="El número de referencia ya fue utilizado",
        )
    except HTTPException:
        db.rollback()
        _eliminar_archivos(rutas_guardadas)
        raise
    except SQLAlchemyError as error:
        db.rollback()
        _eliminar_archivos(rutas_guardadas)
        print(f"No se pudo registrar la aportación: {error}")
        raise HTTPException(
            status_code=500,
            detail="Error al registrar la aportación en la base de datos",
        )

    db.refresh(nueva_aportacion)
    return {
        "id": nueva_aportacion.id,
        "num_cuenta": nueva_aportacion.num_cuenta,
        "num_referencia": nueva_aportacion.num_referencia,
        "descripcion": nueva_aportacion.descripcion,
        "ruta_pdf": nueva_aportacion.ruta_pdf,
        "ruta_imagen": nueva_aportacion.ruta_imagen,
        "estado": nueva_aportacion.estado.nombre_estado if nueva_aportacion.estado else "Pendiente",
        "fecha_subida": nueva_aportacion.fecha_subida
    }


def _eliminar_archivos(rutas: list[str]) -> None:
    """Elimina comprobantes ya escritos cuando la aportación no se guardó."""
    for ruta in rutas:
        try:
            os.remove(os.path.join(str(DIRECTORIO_PROYECTO), ruta))
        except OSError:
            pass


def _ruta_absoluta_comprobante(ruta_registrada: str) -> str | None:
    """
    Resuelve la ruta almacenada en la base a una ruta absoluta dentro de
    `uploads/aportaciones`. Devuelve `None` si la ruta no es válida o queda
    fuera de la carpeta permitida, para no borrar archivos ajenos.
    """
    ruta = (ruta_registrada or "").strip()
    if not ruta:
        return None

    carpeta = os.path.join(str(DIRECTORIO_PROYECTO), CARPETA_DESTINO)

    if os.path.isabs(ruta):
        ruta_absoluta = os.path.abspath(ruta)
    elif os.path.dirname(ruta):
        ruta_absoluta = os.path.abspath(
            os.path.join(str(DIRECTORIO_PROYECTO), ruta)
        )
    else:
        ruta_absoluta = os.path.abspath(os.path.join(carpeta, ruta))

    if os.path.commonpath([carpeta, ruta_absoluta]) != carpeta:
        return None

    return ruta_absoluta


def eliminar_comprobante_aportacion(aportacion: Aportacion) -> list[str]:
    """
    Borra del disco los comprobantes de una aportación y limpia sus rutas.

    Se usa al aprobar una aportación y desde el script de limpieza. Nunca
    lanza excepciones: si el archivo ya no existe (o no se puede resolver),
    se registra y se sigue con el resto. Devuelve las rutas eliminadas.
    """
    rutas = [
        ruta
        for ruta in (aportacion.ruta_pdf, aportacion.ruta_imagen)
        if ruta
    ]

    # `ruta_pdf` puede apuntar al mismo archivo que `ruta_imagen` cuando solo
    # se adjuntó una imagen: se procesa una sola vez al borrar.
    vistas: set[str] = set()
    eliminadas: list[str] = []

    for ruta in rutas:
        ruta_absoluta = _ruta_absoluta_comprobante(ruta)

        if not ruta_absoluta:
            print(
                f"[aportaciones] Se omite ruta de comprobante no válida "
                f"(aportación {aportacion.id}): {ruta}"
            )
            continue

        if ruta_absoluta in vistas:
            continue
        vistas.add(ruta_absoluta)

        try:
            if os.path.isfile(ruta_absoluta):
                os.remove(ruta_absoluta)
                eliminadas.append(ruta_absoluta)
        except OSError as error:
            print(
                f"[aportaciones] No se pudo eliminar el comprobante de la "
                f"aportación {aportacion.id} ({ruta_absoluta}): {error}"
            )

    aportacion.ruta_pdf = None
    aportacion.ruta_imagen = None

    return eliminadas


MONTO_POR_MES = 20


def obtener_archivo_aportacion_controller(aportacion_id: int, db: Session):
    """
    Devuelve el comprobante PDF de una aportación.

    La ruta guardada en la base es relativa al proyecto
    (uploads/aportaciones/...), así que se resuelve desde la raíz del
    proyecto y se valida que quede dentro de la carpeta permitida antes
    de servirla, para evitar lecturas arbitrarias.
    """
    aportacion = (
        db.query(Aportacion).filter(Aportacion.id == aportacion_id).first()
    )
    if not aportacion:
        raise HTTPException(status_code=404, detail="Aportación no encontrada")

    ruta_registrada = (aportacion.ruta_pdf or "").strip()
    if not ruta_registrada:
        if aportacion.estado and aportacion.estado.nombre_estado == "Aprobado":
            raise HTTPException(
                status_code=404,
                detail="El comprobante de esta aportación ya fue depurado tras su aprobación",
            )
        raise HTTPException(
            status_code=404, detail="La aportación no tiene comprobante registrado"
        )

    # Las rutas guardadas incluyen sus carpetas (uploads/aportaciones/x.pdf),
    # así que se resuelven completas desde la raíz del proyecto. Si la fila
    # guardó solo el nombre del archivo, se antepone la carpeta destino.
    ruta_absoluta = _ruta_absoluta_comprobante(ruta_registrada)
    if not ruta_absoluta:
        raise HTTPException(
            status_code=400, detail="La ruta del comprobante no es válida"
        )

    if not os.path.isfile(ruta_absoluta):
        raise HTTPException(
            status_code=404, detail="El archivo del comprobante no se encontró"
        )

    return FileResponse(
        path=ruta_absoluta,
        media_type=TIPOS_MIME_POR_EXTENSION.get(
            os.path.splitext(ruta_absoluta)[1].lower(), "application/octet-stream"
        ),
        filename=os.path.basename(ruta_absoluta),
    )


def revisar_aportacion_controller(
    aportacion_id: int,
    nombre_estado: str,
    meses_aprobados: int | None,
    comentario: str | None,
    db: Session,
):
    # 1. Validar el estado destino ANTES de tocar la aportación
    estado_obj = (
        db.query(EstadoAportacion)
        .filter(EstadoAportacion.nombre_estado == nombre_estado)
        .first()
    )
    if not estado_obj:
        raise HTTPException(
            status_code=400,
            detail=f"El estado '{nombre_estado}' no es válido",
        )

    aportacion = db.query(Aportacion).filter(Aportacion.id == aportacion_id).first()
    if not aportacion:
        raise HTTPException(status_code=404, detail="Aportación no encontrada")

    # 2. Guardar el estado actual ANTES de modificarlo (para revertir montos)
    estado_anterior = aportacion.estado.nombre_estado if aportacion.estado else None
    meses_anteriores = aportacion.meses_aprobados or 0

    comentario = (comentario or "").strip()

    # 3. Reglas de negocio según el estado destino
    if nombre_estado in ("Aprobado", "Rechazado") and not comentario:
        # La justificación es obligatoria tanto al aprobar como al rechazar.
        raise HTTPException(
            status_code=400,
            detail="Debe indicar la justificación de la decisión",
        )

    if nombre_estado == "Aprobado":
        if not meses_aprobados or meses_aprobados <= 0:
            raise HTTPException(
                status_code=400,
                detail="Debe especificar una cantidad válida de meses",
            )

        usuario = (
            db.query(Becario)
            .filter(Becario.num_cuenta == aportacion.num_cuenta)
            .first()
        )
        estados = _estados_meses_becario(usuario, db)
        error = meses_aportacion.validar_aprobacion(estados, meses_aprobados)
        if error:
            raise HTTPException(status_code=400, detail=error)

        nuevo_meses = meses_aprobados
    elif nombre_estado == "Rechazado":
        nuevo_meses = 0
    else:  # Pendiente
        nuevo_meses = 0

    # 4. `monto_acumulado` guarda solo los meses previos al sistema.
    # La aprobación de un comprobante ya no lo modifica: los meses del
    # sistema se cuentan con `aportaciones.meses_aprobados`, para no
    # contar el mismo pago dos veces.

    # 5. Persistir cambios en la aportación
    aportacion.estado_aportacion_id = estado_obj.id
    aportacion.meses_aprobados = nuevo_meses
    aportacion.comentario = comentario or None

    db.commit()
    db.refresh(aportacion)

    # 6. Al aprobar, liberar el comprobante del disco. Se hace después del
    #    commit para no perder la decisión si el borrado falla: la función
    #    no lanza excepciones y solo registra los errores. Las rutas se
    #    limpian aunque el archivo ya no exista en disco.
    if nombre_estado == "Aprobado" and (
        aportacion.ruta_pdf or aportacion.ruta_imagen
    ):
        eliminar_comprobante_aportacion(aportacion)
        try:
            db.commit()
        except SQLAlchemyError as error:
            # La aprobación quedó guardada; solo falló limpiar las rutas.
            db.rollback()
            print(
                f"[aportaciones] No se pudieron limpiar las rutas del "
                f"comprobante de la aportación {aportacion_id}: {error}"
            )
        db.refresh(aportacion)

    return {
        "mensaje": f"Aportación actualizada a '{nombre_estado}' exitosamente",
        "id": aportacion.id,
        "estado": nombre_estado,
        "meses_aprobados": aportacion.meses_aprobados,
        "comentario": aportacion.comentario,
    }

def _estados_meses_becario(becario: Becario | None, db: Session) -> list[dict]:
    """Estados de los meses cobrables del becario según el helper único."""
    if not becario:
        return []

    estado_aprobado = (
        db.query(EstadoAportacion)
        .filter(EstadoAportacion.nombre_estado == "Aprobado")
        .first()
    )
    aprobadas = []
    if estado_aprobado:
        aprobadas = (
            db.query(Aportacion)
            .filter(
                Aportacion.num_cuenta == becario.num_cuenta,
                Aportacion.estado_aportacion_id == estado_aprobado.id,
            )
            .all()
        )

    return meses_aportacion.estado_meses(becario, aprobadas)


def _serializar_aportacion(
    a: Aportacion,
    db: Session,
    *,
    estados: list[dict] | None = None,
    nombre_estudiante: str | None = None,
) -> dict:
    """
    Aportación en formato de respuesta, con el estado de meses del becario.

    Permite recibir los estados ya calculados y el nombre del estudiante para
    evitar consultas repetidas cuando se serializa un lote.
    """
    if estados is None:
        becario = (
            db.query(Becario).filter(Becario.num_cuenta == a.num_cuenta).first()
        )
        # Los estados reflejan lo ya aprobado en el sistema, sin contar la
        # aportación que se está revisando (sigue Pendiente hasta guardarse).
        estados = _estados_meses_becario(becario, db)

    return {
        "id": a.id,
        "num_cuenta": a.num_cuenta,
        "num_referencia": a.num_referencia,
        "descripcion": a.descripcion,
        "ruta_pdf": a.ruta_pdf,
        "ruta_imagen": a.ruta_imagen,
        "estado": a.estado.nombre_estado if a.estado else "Desconocido",
        "meses_aprobados": a.meses_aprobados,
        "fecha_subida": a.fecha_subida,
        "comentario": a.comentario,
        "meses": estados,
        "primero_pendiente": meses_aportacion.primero_pendiente(estados),
        "cubierto_hasta": meses_aportacion.cubierto_hasta(estados),
        "cubierto_hasta_texto": meses_aportacion.describir_mes(
            meses_aportacion.cubierto_hasta(estados)
        ),
        "nombre_estudiante": nombre_estudiante,
    }


def _serializar_lote(aportaciones: list[Aportacion], db: Session) -> list[dict]:
    """
    Serializa un lote de aportaciones con pocas consultas.

    Los estados de meses se calculan una sola vez por número de cuenta y se
    reutilizan en todas las aportaciones de ese estudiante.
    """
    if not aportaciones:
        return []

    estado_aprobado_id = _id_estado("Aprobado", db)
    cuentas = {a.num_cuenta for a in aportaciones}

    becarios = (
        db.query(Becario).filter(Becario.num_cuenta.in_(cuentas)).all()
    )
    becarios_por_cuenta = {b.num_cuenta: b for b in becarios}

    aprobadas_por_cuenta: dict[str, list[Aportacion]] = {}
    if estado_aprobado_id:
        aprobadas = (
            db.query(Aportacion)
            .filter(
                Aportacion.num_cuenta.in_(cuentas),
                Aportacion.estado_aportacion_id == estado_aprobado_id,
            )
            .all()
        )
        for aprobada in aprobadas:
            aprobadas_por_cuenta.setdefault(aprobada.num_cuenta, []).append(aprobada)

    estados_por_cuenta = {
        cuenta: (
            meses_aportacion.estado_meses(
                becarios_por_cuenta.get(cuenta),
                aprobadas_por_cuenta.get(cuenta, []),
            )
            if becarios_por_cuenta.get(cuenta)
            else []
        )
        for cuenta in cuentas
    }

    usuarios = (
        db.query(Usuario).filter(Usuario.num_cuenta.in_(cuentas)).all()
    )
    nombres_por_cuenta = {
        usuario.num_cuenta: " ".join(
            parte
            for parte in (
                usuario.primer_nombre,
                usuario.segundo_nombre,
                usuario.primer_apellido,
                usuario.segundo_apellido,
            )
            if parte
        ).strip()
        or None
        for usuario in usuarios
    }

    return [
        _serializar_aportacion(
            a,
            db,
            estados=estados_por_cuenta.get(a.num_cuenta, []),
            nombre_estudiante=nombres_por_cuenta.get(a.num_cuenta),
        )
        for a in aportaciones
    ]


def _id_estado(nombre_estado: str, db: Session) -> int | None:
    estado = (
        db.query(EstadoAportacion)
        .filter(EstadoAportacion.nombre_estado == nombre_estado)
        .first()
    )
    return estado.id if estado else None


def mis_aportaciones_controller(num_cuenta: str, db:Session):
    aportaciones = (
        db.query(Aportacion)
        .filter(Aportacion.num_cuenta == num_cuenta)
        .order_by(Aportacion.fecha_subida.desc(), Aportacion.id.desc())
        .all()
    )

    return _serializar_lote(aportaciones, db)


def listar_aportaciones_pendientes_controller(
    db: Session,
    pagina: int | None = None,
    limite: int | None = None,
    estado: str | None = None,
    busqueda: str | None = None,
):
    """
    Lista las aportaciones para administración.

    Sin `pagina` ni `limite` devuelve la lista completa (contrato anterior).
    Con ambos devuelve una página junto con los totales. En ambos casos el
    orden es más reciente primero.

    `busqueda` filtra por número de cuenta, referencia o descripción.
    """
    consulta = db.query(Aportacion)

    texto_estado = (estado or "").strip()
    if texto_estado:
        estado_filtro = (
            db.query(EstadoAportacion)
            .filter(EstadoAportacion.nombre_estado == texto_estado)
            .first()
        )
        if not estado_filtro:
            if pagina is not None and limite is not None:
                return {
                    "elementos": [],
                    "total": 0,
                    "pagina": pagina,
                    "limite": limite,
                    "total_paginas": 0,
                }
            return []
        consulta = consulta.filter(
            Aportacion.estado_aportacion_id == estado_filtro.id
        )

    texto_busqueda = (busqueda or "").strip().lower()
    if texto_busqueda:
        patron = f"%{texto_busqueda}%"
        nombre_completo = func.lower(
            func.coalesce(Usuario.primer_nombre, "")
            + " "
            + func.coalesce(Usuario.segundo_nombre, "")
            + " "
            + func.coalesce(Usuario.primer_apellido, "")
            + " "
            + func.coalesce(Usuario.segundo_apellido, "")
        )
        consulta = consulta.outerjoin(
            Usuario, Aportacion.num_cuenta == Usuario.num_cuenta
        ).filter(
            or_(
                func.lower(Aportacion.num_cuenta).like(patron),
                func.lower(func.coalesce(Aportacion.num_referencia, "")).like(
                    patron
                ),
                func.lower(func.coalesce(Aportacion.descripcion, "")).like(
                    patron
                ),
                nombre_completo.like(patron),
            )
        )

    orden = (Aportacion.fecha_subida.desc(), Aportacion.id.desc())
    usar_paginacion = pagina is not None and limite is not None

    if usar_paginacion:
        total = consulta.count()
        inicio = (pagina - 1) * limite
        aportaciones = (
            consulta.order_by(*orden).offset(inicio).limit(limite).all()
        )
        total_paginas = (total + limite - 1) // limite if total else 0

        return {
            "elementos": _serializar_lote(aportaciones, db),
            "total": total,
            "pagina": pagina,
            "limite": limite,
            "total_paginas": total_paginas,
        }

    aportaciones = consulta.order_by(*orden).all()
    return _serializar_lote(aportaciones, db)
