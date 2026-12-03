from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase


class RiskRegistryBase(DeclarativeBase):
    metadata = MetaData()
