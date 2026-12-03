from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase


class CaseworkBase(DeclarativeBase):
    metadata = MetaData()
