from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class OrderObject(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    type: Literal["order"]
    orderNo: str = Field(min_length=1, max_length=64)


class BookObject(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    type: Literal["book"]
    bookName: str = Field(min_length=1, max_length=255)
    albumId: int | None = Field(default=None, gt=0)


class SlotInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    orderNo: str | None = Field(default=None, min_length=1, max_length=64)
    paymentNo: str | None = Field(default=None, min_length=1, max_length=64)
    refundNo: str | None = Field(default=None, min_length=1, max_length=64)
    bookName: str | None = Field(default=None, min_length=1, max_length=255)
    contentType: Literal['audiobook', 'radio_drama', 'children_story', 'course', 'podcast', 'program'] | None = None
    keyword: str | None = Field(default=None, min_length=1, max_length=255)
    albumId: int | None = Field(default=None, gt=0)
    timeRange: Literal["today", "yesterday", "last7days", "recent"] | None = None
    refundReason: str | None = Field(default=None, min_length=1, max_length=1000)
    refundType: Literal["full", "partial"] | None = None
    refundAmount: str | None = Field(default=None, pattern=r"^\d{1,8}(?:\.\d{1,2})?$")
    orderItemId: int | None = Field(default=None, gt=0)
    ticketType: Literal["playback", "complaint", "refund", "account"] | None = None
    issueDescription: str | None = Field(default=None, min_length=1, max_length=2000)


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    messageId: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    text: str = Field(default="", max_length=4000)
    object: Annotated[OrderObject | BookObject, Field(discriminator="type")] | None = (
        None
    )
    intent: str | None = Field(default=None, min_length=1, max_length=64)
    slots: SlotInput = Field(default_factory=SlotInput)

    @model_validator(mode="after")
    def require_content(self) -> MessageRequest:
        if not (self.text or self.object or self.intent or self.slots.model_fields_set):
            raise ValueError("请发送文本、业务对象或任务槽位")
        if isinstance(self.object, OrderObject) and self.slots.orderNo not in (
            None,
            self.object.orderNo,
        ):
            raise ValueError("订单对象与槽位中的订单号冲突，请确认后重发")
        if isinstance(self.object, BookObject):
            if self.slots.bookName not in (None, self.object.bookName):
                raise ValueError("书籍对象与槽位中的书名冲突，请确认后重发")
            if self.object.albumId and self.slots.albumId not in (
                None,
                self.object.albumId,
            ):
                raise ValueError("书籍对象与槽位中的专辑 ID 冲突")
        return self
