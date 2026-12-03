from pydantic import BaseModel, ConfigDict


class ResponseSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RequestSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeletedSchema(ResponseSchema):
    deleted: bool = True


class SourceRefSchema(ResponseSchema):
    org: str
    label: str
    title: str
    url: str
    published: str
