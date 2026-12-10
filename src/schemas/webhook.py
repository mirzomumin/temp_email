from typing import Literal

from pydantic import BaseModel

from src.domain.email.entities import DeliveryStatus


class DeliveryResult(BaseModel):
    recipient: str
    status: DeliveryStatus


class WebhookResponse(BaseModel):
    status: Literal["processed", "subscription_confirmed", "ignored"]
    accepted: bool
    deliveries: list[DeliveryResult] = []
