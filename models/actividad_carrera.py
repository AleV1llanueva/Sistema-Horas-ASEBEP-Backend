from sqlalchemy import Column, Integer, ForeignKey
from utils.database import Base


class ActividadCarrera(Base):
    __tablename__ = "actividades_carreras"

    actividad_id = Column(
        Integer,
        ForeignKey("actividades.id", ondelete="CASCADE"),
        primary_key=True,
    )
    carrera_id = Column(
        Integer,
        ForeignKey("carreras.id", ondelete="CASCADE"),
        primary_key=True,
    )
