"""Payloads reales de las pasarelas.

No son inventados: se copiaron de la documentacion oficial de cada
proveedor, que es justamente lo que faltaba en los tests anteriores.

* Flow: developers.flow.cl/api -> GET /payment/getStatus, objeto PaymentStatus.
* Mercado Pago: developers -> "Webhooks", notificacion JSON, y la respuesta
  de GET /v1/payments/{id}.

El formato importa: el bug que rompia el webhook de Flow estaba en que
'status' es un ENTERO (1 pendiente, 2 pagado, 3 rechazado, 4 cancelado) y
'payer' es el email del pagador como STRING, no como objeto.
"""

# ----------------------------------------------------------------------
# Flow: PaymentStatus (muestra oficial de developers.flow.cl/api)
# ----------------------------------------------------------------------
FLOW_PAYMENT_STATUS_PAID = {
    "flowOrder": 3567899,
    "commerceOrder": "sf12377",
    "requestDate": "2017-07-21 12:32:11",
    "status": 2,
    "subject": "game console",
    "currency": "CLP",
    "amount": 12000,
    "payer": "pperez@gamil.com",
    "optional": {"RUT": "7025521-9", "ID": "899564778"},
    "pending_info": {"media": "Multicaja", "date": "2017-07-21 10:30:12"},
    "paymentData": {
        "date": "2017-07-21 12:32:11",
        "media": "webpay",
        "conversionDate": "2017-07-21",
        "conversionRate": 1.1,
        "amount": 12000,
        "currency": "CLP",
        "fee": 551,
        "balance": 11499,
        "transferDate": "2017-07-24",
    },
    "merchantId": "string",
}

# Mismo objeto, con el estado en 1 (pendiente).
FLOW_PAYMENT_STATUS_PENDING = dict(FLOW_PAYMENT_STATUS_PAID, status=1)

# Mismo objeto, con el estado en 3 (rechazado).
FLOW_PAYMENT_STATUS_REJECTED = dict(FLOW_PAYMENT_STATUS_PAID, status=3)

# Mismo objeto, con el estado en 4 (cancelado).
FLOW_PAYMENT_STATUS_CANCELLED = dict(FLOW_PAYMENT_STATUS_PAID, status=4)

# Flow: GET /subscription/get -> objeto Subscription (muestra oficial).
FLOW_SUBSCRIPTION_ACTIVE = {
    "subscriptionId": "sus_azcyjj9ycd",
    "external_subscription_id": "gs-1-abc123456789",
    "planId": "MiPlanMensual",
    "plan_name": "Plan mensual",
    "customerId": "cus_eblcbsua2g",
    "created": "2018-06-26 17:29:06",
    "subscription_start": "2018-06-26 17:29:06",
    "subscription_end": "2019-06-25 00:00:00",
    "period_start": "2018-06-26 00:00:00",
    "period_end": "2018-06-26 00:00:00",
    "next_invoice_date": "2018-06-27 00:00:00",
    "cancel_at_period_end": 0,
    "cancel_at": None,
    "periods_number": 12,
    "days_until_due": 3,
    "status": 1,
}

# ----------------------------------------------------------------------
# Mercado Pago
# ----------------------------------------------------------------------
# Notificacion (muestra oficial de la documentacion de Webhooks).
MP_NOTIFICATION_PAYMENT = {
    "id": 12345,
    "live_mode": True,
    "type": "payment",
    "date_created": "2015-03-25T10:04:58.396-04:00",
    "user_id": 44444,
    "api_version": "v1",
    "action": "payment.created",
    "data": {"id": "999999999"},
}

# Respuesta de GET /v1/payments/{id} con el pago aprobado.
MP_PAYMENT_APPROVED = {
    "id": 999999999,
    "status": "approved",
    "status_detail": "accredited",
    "payer": {"email": "cliente@example.com"},
    "external_reference": "gs-1-abc123456789",
    "metadata": {"workspace_id": "1"},
}

# El mismo pago, rechazado.
MP_PAYMENT_REJECTED = dict(MP_PAYMENT_APPROVED, status="rejected")

# El mismo pago, en proceso (aun no se sabe si se cobro).
MP_PAYMENT_IN_PROCESS = dict(MP_PAYMENT_APPROVED, status="in_process")
