from sqlalchemy import Column, Integer, String, DateTime, ForeignKey
from datetime import datetime
from sqlalchemy.orm import relationship
from utils.database import Base

class Aportacion(Base):
    __tablename__ = "aportaciones"

    id = Column(Integer, primary_key=True, index=True)
    num_cuenta = Column(String, nullable=False)
    # Opcional: si el estudiante no la envía se guarda NULL. La restricción
    # UNIQUE se conserva porque los múltiples NULL no colisionan entre sí.
    num_referencia = Column(String, unique=True, index=True, nullable=True)
    descripcion= Column(String, nullable=True)
    # Ambas rutas son opcionales: al aprobar una aportación el comprobante
    # se elimina del disco y las rutas se limpian (quedan en NULL).
    ruta_pdf = Column(String, nullable=True)
    ruta_imagen = Column(String, nullable=True)
    estado_aportacion_id = Column(Integer, ForeignKey("estados_aportacion.id"), nullable=False)
    fecha_subida = Column(DateTime, default=datetime.now)
    meses_aprobados = Column(Integer, nullable=False, default=0)
    comentario = Column(String, nullable=True)
    estado = relationship("EstadoAportacion")
